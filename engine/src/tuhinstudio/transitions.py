"""Ready-made transitions between two scenes.

A transition is a template in the library (`<pack>/transitions/<id>/resource.yaml`):
which effect, its fixed look, defaults for what a video may change, and its
sound from the sound library. Videos only name a template and, if they want,
change the duration, direction, colour or sound:

    from tuhinstudio import transitions
    transitions.join("scene3.mp4", "scene4.mp4", "whip", "out.mp4", duration=0.4, direction="right")

The two scenes overlap for `duration` seconds (a cut has no overlap), so the
joined video is that much shorter than the two scenes together. The sound is
placed so that its hit point lands on the moment of the change.

Effects FFmpeg has built in (crossfade, push, wipe, iris, zoom in) are drawn by
FFmpeg; the others (dip, flash, whip, zoom out, glitch, blur dissolve) are drawn
here, on the overlapping frames only. Scenes are never rendered again.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

from __future__ import annotations

import json
import math
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import numpy as np

from . import audio, library, system

FAMILIES = ("clean", "energetic", "cinematic", "tech")
MIN_DURATION, MAX_DURATION = 0.1, 3.0
COLORS = {"black": (0, 0, 0), "white": (255, 255, 255)}
SETTABLE = ("duration", "direction", "color", "sound", "volume_db", "take")


class TransitionError(RuntimeError):
    """Something the caller has to fix; the message says what."""


# ---------------------------------------------------------------- effects

@dataclass(frozen=True)
class Effect:
    directions: tuple[str, ...] = ()  # allowed directions; empty = none
    color: bool = False  # takes a colour
    xfade: Callable[[str], str] | None = None  # FFmpeg's built-in effect for a direction
    draw: Callable | None = None  # our own: draw(a, b, p, opts, index) -> frame
    change_at: float = 0.5  # where in the overlap the picture changes (the sound lands here)
    overlap: bool = True  # False: a plain cut


def _ease(p: float) -> float:
    return 0.5 - 0.5 * math.cos(math.pi * min(max(p, 0.0), 1.0))


def _mix(a: np.ndarray, b: np.ndarray, w: float) -> np.ndarray:
    return (a.astype(np.float32) * (1 - w) + b.astype(np.float32) * w).astype(np.uint8)


def _color(opts: dict, shape) -> np.ndarray:
    return np.broadcast_to(np.array(opts["rgb"], np.uint8), shape)


def _dip(a, b, p, opts, i):
    """Out to the colour, a short hold, in from the colour."""
    c = _color(opts, a.shape)
    if p < 0.42:
        return _mix(a, c, _ease(p / 0.42))
    if p <= 0.58:
        return np.ascontiguousarray(c)
    return _mix(c, b, _ease((p - 0.58) / 0.42))


def _flash(a, b, p, opts, i):
    """A fast burst of colour that fades away to reveal the next scene."""
    c = _color(opts, a.shape)
    if p < 0.18:
        return _mix(a, c, (p / 0.18) ** 2)
    return _mix(b, c, (1 - (p - 0.18) / 0.82) ** 2.2)


def _orient(x: np.ndarray, direction: str, back: bool = False) -> np.ndarray:
    """Turn a frame so that `direction` becomes 'left' (and back)."""
    if direction == "left":
        return x
    if direction == "right":
        return x[:, ::-1]
    if direction == "up":
        return np.swapaxes(x, 0, 1)
    # down
    return np.swapaxes(x, 0, 1)[:, ::-1] if not back else np.swapaxes(x[:, ::-1], 0, 1)


def _whip(a, b, p, opts, i):
    """Both scenes slide fast with motion blur; the blur follows the speed."""
    d = opts["direction"]
    A, B = _orient(a, d), _orient(b, d)
    w = A.shape[1]
    strip = np.concatenate([A, B], axis=1)
    x = _ease(p) * w
    speed = math.pi / 2 * math.sin(math.pi * p) * w / max(opts["frames"], 1)  # pixels per frame
    blur = int(min(speed * opts.get("blur", 1.0), w / 3))
    lo = int(round(x))
    pad = blur // 2
    idx = np.clip(np.arange(lo - pad, lo + w + pad), 0, strip.shape[1] - 1)
    region = strip[:, idx].astype(np.float32)
    if pad:
        c = np.cumsum(region, axis=1)
        c = np.concatenate([np.zeros_like(c[:, :1]), c], axis=1)
        out = (c[:, 2 * pad + 1:2 * pad + 1 + w] - c[:, :w]) / (2 * pad + 1)
    else:
        out = region
    out = np.clip(out, 0, 255).astype(np.uint8)
    return np.ascontiguousarray(_orient(out, d, back=True))


def _resize(x: np.ndarray, w: int, h: int) -> np.ndarray:
    from PIL import Image

    return np.asarray(Image.fromarray(x).resize((max(1, w), max(1, h)), Image.BILINEAR))


def _zoom_out(a, b, p, opts, i):
    """The scene shrinks away to the centre while the next settles in behind it."""
    h, w = a.shape[:2]
    e = _ease(p)
    zb = 1.0 + opts.get("depth", 0.2) * (1 - e)  # the next scene starts a little zoomed in
    bw, bh = int(round(w * zb)), int(round(h * zb))
    big = _resize(b, bw, bh)
    y0, x0 = (bh - h) // 2, (bw - w) // 2
    out = big[y0:y0 + h, x0:x0 + w].copy()
    za = 1.0 - 0.55 * e
    aw, ah = int(round(w * za)), int(round(h * za))
    small = _resize(a, aw, ah)
    alpha = 1.0 - _ease(max(0.0, (p - 0.35) / 0.65))
    y1, x1 = (h - ah) // 2, (w - aw) // 2
    region = out[y1:y1 + ah, x1:x1 + aw]
    out[y1:y1 + ah, x1:x1 + aw] = _mix(region, small, alpha)
    return out


def _glitch(a, b, p, opts, i):
    """A digital break-up: torn bands, split colours, the scenes swap mid-way."""
    rng = np.random.default_rng(opts.get("seed", 7) * 1000 + i)
    h, w = a.shape[:2]
    k = math.sin(math.pi * p) * opts.get("strength", 1.0)
    base = (a if p < 0.5 else b).copy()
    other = b if p < 0.5 else a
    for _ in range(int(3 + 9 * k)):  # torn horizontal bands
        bh = max(2, int(h * rng.uniform(0.01, 0.08)))
        y = int(rng.integers(0, max(1, h - bh)))
        src = other if rng.random() < 0.3 * k else base
        base[y:y + bh] = np.roll(src[y:y + bh], int(rng.uniform(-0.12, 0.12) * w * k), axis=1)
    s = int(0.015 * w * k)  # red and blue pulled apart
    if s:
        base[..., 0] = np.roll(base[..., 0], s, axis=1)
        base[..., 2] = np.roll(base[..., 2], -s, axis=1)
    return base


def _blur_dissolve(a, b, p, opts, i):
    """Out of focus, cross over, back into focus."""
    from PIL import Image, ImageFilter

    h, w = a.shape[:2]
    radius = math.sin(math.pi * p) * opts.get("blur", 1.0) * 0.02 * w

    def soft(x):
        if radius < 1:
            return x
        f = 4  # blur at a quarter size: as soft, much faster
        img = Image.fromarray(x).resize((max(1, w // f), max(1, h // f)), Image.BILINEAR)
        img = img.filter(ImageFilter.GaussianBlur(radius / f)).resize((w, h), Image.BILINEAR)
        return np.asarray(img)

    return _mix(soft(a), soft(b), _ease(p))


DIRS4 = ("left", "right", "up", "down")
EFFECTS: dict[str, Effect] = {
    "cut": Effect(overlap=False, change_at=0.0),
    "crossfade": Effect(xfade=lambda d: "fade"),
    "push": Effect(DIRS4, xfade=lambda d: "slide" + d),
    "wipe": Effect(DIRS4, xfade=lambda d: "smooth" + d),
    "iris": Effect(("open", "close"), xfade=lambda d: "circle" + d),
    "zoom-in": Effect(xfade=lambda d: "zoomin"),
    "dip": Effect(color=True, draw=_dip),
    "flash": Effect(color=True, draw=_flash, change_at=0.18),
    "whip": Effect(DIRS4, draw=_whip),
    "zoom-out": Effect(draw=_zoom_out),
    "glitch": Effect(draw=_glitch),
    "blur-dissolve": Effect(draw=_blur_dissolve),
}


def parse_color(value: Any) -> tuple[int, int, int]:
    """'black', 'white' or '#rrggbb'."""
    v = str(value).strip().lower()
    if v in COLORS:
        return COLORS[v]
    m = re.fullmatch(r"#?([0-9a-f]{6})", v)
    if not m:
        raise TransitionError(f"colour {value!r}: use black, white or #rrggbb.")
    return tuple(int(m.group(1)[k:k + 2], 16) for k in (0, 2, 4))  # type: ignore[return-value]


# ---------------------------------------------------------------- templates

def check_transition(res, problems_cls, sound_ids: set[str]) -> list:
    """Problems with one transition template (`sound_ids`: the sounds that exist)."""
    P, where, d = problems_cls, str(res.folder), res.data
    out = []
    eff = EFFECTS.get(d.get("effect"))
    if eff is None:
        return [P(where, f"`effect` must be one of {', '.join(EFFECTS)}.")]
    if d.get("family") not in FAMILIES:
        out.append(P(where, f"`family` must be one of {', '.join(FAMILIES)}."))
    defaults = d.get("defaults") or {}
    if not isinstance(defaults, dict):
        return out + [P(where, "`defaults` must hold settings (duration, direction, …).")]
    for key in defaults:
        if key not in SETTABLE:
            out.append(P(where, f"`defaults.{key}` is not something a video can set ({', '.join(SETTABLE)})."))
    try:
        resolve(res, {})
    except TransitionError as exc:
        out.append(P(where, str(exc)))
    sound = d.get("sound")
    if sound is not None:
        if not isinstance(sound, dict) or not sound.get("id"):
            out.append(P(where, "`sound` must name a sound effect: {id: …} (or be left out)."))
        elif sound["id"] not in sound_ids:
            out.append(P(where, f"sound {sound['id']!r} is not in the sound library."))
    for key in ("use_for", "avoid_for"):
        if not isinstance(d.get(key), list) or not d[key]:
            out.append(P(where, f"`{key}` must list when to use it (or not).", error=False))
    return out


def find(name: str, workspace: Path | None = None, root: Path | None = None):
    for res in library.load("transition", workspace, root):
        if res.id == name:
            return res
    raise TransitionError(f"There is no transition {name!r}. Run `tuhin library list --type transition`.")


def resolve(res, given: dict[str, Any]) -> dict[str, Any]:
    """The template's settings with what the video gave; checked."""
    d = res.data
    eff = EFFECTS[d["effect"]]
    unknown = [k for k in given if k not in SETTABLE]
    if unknown:
        raise TransitionError(f"{res.id}: {', '.join(unknown)} cannot be set; a video can set {', '.join(SETTABLE)}.")
    opts: dict[str, Any] = dict(d.get("settings") or {})
    opts.update(d.get("defaults") or {})
    opts.update({k: v for k, v in given.items() if v is not None})
    opts["effect"] = d["effect"]
    if not eff.overlap:
        opts["duration"] = 0.0
    else:
        dur = opts.get("duration")
        if not isinstance(dur, (int, float)) or not MIN_DURATION <= dur <= MAX_DURATION:
            raise TransitionError(f"{res.id}: duration must be {MIN_DURATION}–{MAX_DURATION} seconds (got {dur!r}).")
    if eff.directions:
        opts.setdefault("direction", eff.directions[0])
        if opts["direction"] not in eff.directions:
            raise TransitionError(f"{res.id}: direction must be one of {', '.join(eff.directions)}.")
    elif "direction" in given:
        raise TransitionError(f"{res.id} has no direction.")
    if eff.color:
        opts["rgb"] = parse_color(opts.get("color", "black"))
    elif "color" in given:
        raise TransitionError(f"{res.id} has no colour.")
    # The sound: the template's, another one by id, or none.
    sound = d.get("sound") if isinstance(d.get("sound"), dict) else None
    choice = opts.get("sound", True)
    if choice is False or choice is None:
        sound = None
    elif isinstance(choice, str):
        sound = dict(sound or {}, id=choice)
    elif choice is not True and not isinstance(choice, dict):
        raise TransitionError(f"{res.id}: sound must be true, false or a sound effect id.")
    opts["sound"] = sound
    opts["volume_db"] = float(opts.get("volume_db", (sound or {}).get("volume_db", -6.0)))
    return opts


# ---------------------------------------------------------------- joining

@dataclass
class Clip:
    path: Path
    width: int
    height: int
    fps: float
    fps_text: str
    frames: int
    duration: float
    has_audio: bool


def _ffprobe() -> str:
    return system.which("ffprobe") or str(Path(audio.ffmpeg()).with_name("ffprobe" + Path(audio.ffmpeg()).suffix))


def probe_clip(path: str | Path) -> Clip:
    path = Path(path)
    if not path.is_file():
        raise TransitionError(f"{path} does not exist.")
    out = subprocess.run([_ffprobe(), "-v", "error", "-show_entries",
                          "stream=codec_type,width,height,r_frame_rate,nb_frames,duration:format=duration",
                          "-of", "json", str(path)], capture_output=True, text=True, timeout=120)
    try:
        data = json.loads(out.stdout or "{}")
        v = next(s for s in data["streams"] if s.get("codec_type") == "video")
    except (StopIteration, KeyError, ValueError):
        raise TransitionError(f"{path.name} has no readable video.")
    num, den = (int(x) for x in v["r_frame_rate"].split("/"))
    fps = num / den
    dur = float(v.get("duration") or data["format"]["duration"])
    frames = int(v["nb_frames"]) if str(v.get("nb_frames", "")).isdigit() else 0
    if not frames:  # count without decoding
        c = subprocess.run([_ffprobe(), "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
                            "stream=nb_read_packets", "-of", "csv=p=0", str(path)],
                           capture_output=True, text=True, timeout=600)
        frames = int((c.stdout or "0").strip().split(",")[0] or 0) or int(round(dur * fps))
    return Clip(path, int(v["width"]), int(v["height"]), fps, v["r_frame_rate"], frames, frames / fps,
                any(s.get("codec_type") == "audio" for s in data["streams"]))


def _fit(clip: Clip, ref: Clip) -> str:
    """Filters that give a clip the reference's size and frame rate."""
    f = []
    if (clip.width, clip.height) != (ref.width, ref.height):
        f.append(f"scale={ref.width}:{ref.height}:force_original_aspect_ratio=decrease,"
                 f"pad={ref.width}:{ref.height}:(ow-iw)/2:(oh-ih)/2,setsar=1")
    if abs(clip.fps - ref.fps) > 1e-6:
        f.append(f"fps={ref.fps_text}")
    return ",".join(f)


def _frames(clip: Clip, ref: Clip, start: float, count: int):
    """`count` frames of a clip from `start` s, as RGB arrays at the reference's size."""
    vf = _fit(clip, ref)
    cmd = [audio.ffmpeg(), "-nostdin", "-v", "error", "-ss", f"{max(0.0, start):.6f}", "-i", str(clip.path),
           *(["-vf", vf] if vf else []), "-frames:v", str(count), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    size = ref.width * ref.height * 3
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    last = None
    try:
        for _ in range(count):
            buf = proc.stdout.read(size)
            if len(buf) < size:  # short clip: hold the last frame
                if last is None:
                    raise TransitionError(f"{clip.path.name}: could not read frames.")
                yield last
                continue
            last = np.frombuffer(buf, np.uint8).reshape(ref.height, ref.width, 3)
            yield last
    finally:
        proc.stdout.close()
        proc.wait()


def _sound(opts: dict, workspace, root) -> tuple[Path, float] | None:
    s = opts.get("sound")
    if not s:
        return None
    res = next((r for r in library.load("sfx", workspace, root) if r.id == s["id"]), None)
    if res is None:
        raise TransitionError(f"The sound {s['id']!r} is not in the sound library.")
    takes = res.data.get("files") or []
    if not takes:
        raise TransitionError(f"The sound {s['id']!r} has no files.")
    take = takes[(int(opts.get("take") or 1) - 1) % len(takes)]
    return res.folder / take["file"], float(take.get("hit_at") or 0.0)


def _encode_args(out: Path) -> list[str]:
    return ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(out)]


def join(a: str | Path, b: str | Path, name: str, out: str | Path, workspace: Path | None = None,
         root: Path | None = None, **settings) -> dict[str, Any]:
    """Join scene `a` to scene `b` with the transition template `name`.

    `settings` may change: duration (s), direction, color, sound (False to
    leave it out, or another sound effect's id), volume_db, take. The result
    has the size and frame rate of `a`. Returns what was done."""
    res = find(name, workspace, root)
    opts = resolve(res, settings)
    eff = EFFECTS[opts["effect"]]
    A, B = probe_clip(a), probe_clip(b)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    n = int(round(opts["duration"] * A.fps)) if eff.overlap else 0
    if eff.overlap and n < 2:
        raise TransitionError(f"{name}: {opts['duration']} s is shorter than two frames at {A.fps:g} fps.")
    if n >= A.frames or n >= int(B.duration * A.fps):
        raise TransitionError(f"{name}: the scenes must be longer than the transition ({n / A.fps:.2f} s).")
    opts["frames"] = n
    start = (A.frames - n) / A.fps  # where the overlap starts in the output
    overlap = n / A.fps
    change = start + eff.change_at * overlap  # the moment the picture changes
    total = A.duration + B.duration - overlap

    with tempfile.TemporaryDirectory() as tmp:
        inputs = ["-i", str(A.path), "-i", str(B.path)]
        fit_b = _fit(B, A)
        g = [f"[0:v]settb=AVTB,format=yuv420p[va]", f"[1:v]{fit_b + ',' if fit_b else ''}settb=AVTB,format=yuv420p[vb]"]
        if not eff.overlap:
            g.append("[va][vb]concat=n=2:v=1:a=0[v]")
        elif eff.xfade:
            g.append(f"[va][vb]xfade=transition={eff.xfade(opts.get('direction', ''))}:"
                     f"duration={overlap:.6f}:offset={start:.6f}[v]")
        else:
            middle = Path(tmp) / "middle.mkv"
            enc = subprocess.Popen(
                [audio.ffmpeg(), "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                 "-s", f"{A.width}x{A.height}", "-r", A.fps_text, "-i", "-",
                 "-c:v", "libx264", "-preset", "veryfast", "-qp", "0", "-pix_fmt", "yuv444p", str(middle)],
                stdin=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                frames_a = _frames(A, A, start - 0.25 / A.fps, n)
                frames_b = _frames(B, A, 0.0, n)
                for i, (fa, fb) in enumerate(zip(frames_a, frames_b)):
                    p = (i + 0.5) / n
                    enc.stdin.write(np.ascontiguousarray(eff.draw(fa, fb, p, opts, i), np.uint8).tobytes())
                enc.stdin.close()
                err = enc.stderr.read().decode("utf-8", "replace")
            finally:
                enc.wait()
            if enc.returncode != 0:
                raise TransitionError(f"Could not draw the transition: {err.strip()}")
            inputs += ["-i", str(middle)]
            g = [f"[0:v]trim=end_frame={A.frames - n},setpts=PTS-STARTPTS,format=yuv420p[h]",
                 f"[1:v]{fit_b + ',' if fit_b else ''}trim=start_frame={n},setpts=PTS-STARTPTS,format=yuv420p[t]",
                 "[2:v]setpts=PTS-STARTPTS,format=yuv420p[m]",
                 "[h]settb=AVTB[h2];[m]settb=AVTB[m2];[t]settb=AVTB[t2];[h2][m2][t2]concat=n=3:v=1:a=0[v]"]
        # Sound: the scenes' own sound crossfaded, and the transition's sound on the change.
        audio_label = None
        if A.has_audio or B.has_audio:
            for k, c in ((0, A), (1, B)):
                if c.has_audio:
                    g.append(f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS,"
                             f"apad,atrim=0:{c.duration:.6f}[s{k}]")
                else:
                    g.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{c.duration:.6f}[s{k}]")
            if overlap > 0:
                g.append(f"[s0][s1]acrossfade=d={overlap:.6f}:c1=tri:c2=tri[scn]")
            else:
                g.append("[s0][s1]concat=n=2:v=0:a=1[scn]")
            audio_label = "[scn]"
        snd = _sound(opts, workspace, root)
        if snd:
            path, hit = snd
            k = len(inputs) // 2
            inputs += ["-i", str(path)]
            begin = change - hit
            cut = f"atrim=start={-begin:.6f}," if begin < 0 else ""
            delay = f"adelay={int(round(max(begin, 0) * 1000))}:all=1," if begin > 0 else ""
            g.append(f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo,{cut}asetpts=PTS-STARTPTS,{delay}"
                     f"volume={opts['volume_db']:.2f}dB,apad,atrim=0:{total:.6f}[fx]")
            if audio_label:
                g.append(f"{audio_label}[fx]amix=inputs=2:normalize=0:duration=first[aout]")
                audio_label = "[aout]"
            else:
                audio_label = "[fx]"
        cmd = [audio.ffmpeg(), "-nostdin", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(g),
               "-map", "[v]", *(["-map", audio_label] if audio_label else []), "-r", A.fps_text,
               *_encode_args(out)]
        run = subprocess.run(cmd, capture_output=True, timeout=7200)
        if run.returncode != 0:
            raise TransitionError(f"Could not join the scenes: {run.stderr.decode('utf-8', 'replace').strip()[-600:]}")
    return {"output": str(out), "transition": res.id, "effect": opts["effect"], "duration": round(overlap, 3),
            "direction": opts.get("direction"), "change_at": round(change, 3), "length": round(total, 3),
            "sound": (opts["sound"] or {}).get("id")}


# ---------------------------------------------------------------- preview

def _font(size: int, workspace=None, root=None):
    from PIL import ImageFont

    for res in library.load("font", workspace, root):
        if res.id == "inter":
            files = sorted(res.data.get("files") or [], key=lambda f: abs(int(f.get("weight", 400)) - 700))
            if files:
                return ImageFont.truetype(str(res.folder / files[0]["file"]), size)
    return ImageFont.load_default(size=size)


def sample_scene(path: Path, title: str, letter: str, color: tuple[int, int, int], width: int = 1280,
                 height: int = 720, fps: int = 30, seconds: float = 2.0, workspace=None, root=None) -> Path:
    """A test scene: a coloured card with a big letter, a caption and a moving
    ball (so motion and blur can be judged), with a silent sound track."""
    from PIL import Image, ImageDraw

    y = np.linspace(0, 1, height)[:, None, None]
    base = (np.array(color, float) * (1.15 - 0.45 * y)).clip(0, 255).astype(np.uint8)
    base = np.broadcast_to(base, (height, width, 3)).copy()
    big, small = _font(int(height * 0.42), workspace, root), _font(int(height * 0.075), workspace, root)
    n = int(round(seconds * fps))
    path.parent.mkdir(parents=True, exist_ok=True)
    enc = subprocess.Popen(
        [audio.ffmpeg(), "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", f"{width}x{height}", "-r", str(fps), "-i", "-", "-f", "lavfi", "-t", f"{n / fps:.6f}",
         "-i", "anullsrc=r=48000:cl=stereo", "-shortest", *_encode_args(path)],
        stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for i in range(n):
            img = Image.fromarray(base)
            d = ImageDraw.Draw(img)
            d.text((width * 0.5, height * 0.45), letter, font=big, fill=(255, 255, 255), anchor="mm")
            d.text((width * 0.5, height * 0.82), title, font=small, fill=(255, 255, 255), anchor="mm")
            r = height * 0.06
            cx = width * (0.15 + 0.7 * i / max(n - 1, 1))
            d.ellipse((cx - r, height * 0.16 - r, cx + r, height * 0.16 + r), fill=(255, 220, 60))
            enc.stdin.write(np.asarray(img).tobytes())
        enc.stdin.close()
        err = enc.stderr.read().decode("utf-8", "replace")
    finally:
        enc.wait()
    if enc.returncode != 0:
        raise TransitionError(f"Could not make a test scene: {err.strip()}")
    return path


def preview(items: list, out: Path, workspace=None, root=None) -> tuple[Path, list[dict]]:
    """One video showing every transition between two test scenes, with its
    sound, and a cue list (time -> transition)."""
    cues, parts = [], []
    t = 0.0
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for k, res in enumerate(items):
            opts = resolve(res, {})
            caption = res.name + (f"  ·  {opts['direction']}" if opts.get("direction") else "") + \
                f"  ·  {opts['duration']:g} s" * bool(opts["duration"])
            a = sample_scene(tmp / f"a{k}.mp4", caption, "A", (40, 90, 200), workspace=workspace, root=root)
            b = sample_scene(tmp / f"b{k}.mp4", caption, "B", (220, 110, 40), workspace=workspace, root=root)
            info = join(a, b, res.id, tmp / f"j{k}.mp4", workspace, root)
            cues.append({"time": round(t + info["change_at"], 2), "id": res.id, "name": res.name,
                         "family": res.data.get("family"), "sound": info["sound"], "duration": info["duration"]})
            parts.append(tmp / f"j{k}.mp4")
            t += info["length"]
        listing = tmp / "list.txt"
        listing.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
        out.parent.mkdir(parents=True, exist_ok=True)
        run = subprocess.run([audio.ffmpeg(), "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "0",
                              "-i", str(listing), "-c", "copy", "-movflags", "+faststart", str(out)],
                             capture_output=True, timeout=3600)
        if run.returncode != 0:
            raise TransitionError(f"Could not make the preview: {run.stderr.decode('utf-8', 'replace').strip()}")
    return out, cues
