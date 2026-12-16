"""Sound effects in the resource library: measuring, checking and listening reels.

A sound effect resource has one to five takes of the same sound
(`files`), rotated in a video so a repeated sound never sounds copied.
Every take records:

- `duration` (seconds), `loudness` (the loudest moment, LUFS, measured
  the way broadcast loudness is), `peak` (dBFS): measured, never guessed,
  so the mix can set every sound's level against the voice;
- `hit_at` (seconds): where the sound lands (the peak of a whoosh, the
  hit of an impact, the end of a riser), so it can be placed exactly on a
  cut or a word. Loops have none.

All decoding goes through FFmpeg, like the rest of the engine.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from . import audio

RATE = 48000
CATEGORIES = ("transition", "build", "impact", "interface", "text", "reveal", "tech",
              "tension", "writing", "real-world", "ambience", "comedic")
INTENSITIES = ("soft", "medium", "hard")
PACK_FORMATS = ("flac", "vorbis")  # lossless for short sounds; compressed for long loops
MAX_PEAK_DB = -0.9  # nothing louder than -1 dBFS (a little rounding allowed)
AUDIBLE_DB = -60.0  # quieter than this counts as silence
MAX_LEAD_S = 0.010  # a sound starts within 10 ms (trimmed)
TAIL_DB = -30.0  # the last 2 ms must be this quiet (faded out, no click)
LOOP_JUMP = 6.0  # a loop's seam may be at most this many times a normal sample step
DURATION_TOL = 0.01
LOUDNESS_TOL = 0.6
MAX_TAKES = 5
SAME_SOUND_DB = 3.0  # takes closer than this (average dB, where they are audible) sound the same...
SAME_LENGTH = 0.03  # ...if their lengths also differ by less than 3%
PACK_BUDGET_MB = 80.0


@dataclass
class Measure:
    duration: float
    loudness: float | None  # loudest 400 ms moment, LUFS
    peak: float  # dBFS (sample peak)
    channels: int
    sample_rate: int
    codec: str
    lead: float  # seconds of silence before the sound starts
    tail_db: float  # level of the last 5 ms
    loop_jump: float  # loops: how different the end is from the start (0 = seamless)

    def to_config(self) -> dict[str, Any]:
        return {"duration": round(float(self.duration), 3),
                "loudness": None if self.loudness is None else round(float(self.loudness), 1),
                "peak": round(float(self.peak), 1)}


def decode_native(path: Path) -> tuple[np.ndarray, int]:
    """Samples as float32 [frames, channels] at the file's own rate."""
    info = audio.probe(path)
    out = subprocess.run(
        [audio.ffmpeg(), "-nostdin", "-v", "error", "-i", str(path), "-f", "f32le",
         "-ac", str(info.channels), "-ar", str(info.sample_rate), "-"],
        capture_output=True, timeout=600,
    )
    if out.returncode != 0:
        raise audio.AudioError(f"Could not decode {path.name}: {out.stderr.decode('utf-8', 'replace').strip()}")
    data = np.frombuffer(out.stdout, np.float32).reshape(-1, info.channels).copy()
    return data, info.sample_rate


def momentary_max(path: Path) -> float | None:
    """The loudest momentary loudness (400 ms window, EBU R128), LUFS.
    For a short effect this says how loud it hits, which integrated
    loudness (made for whole programmes) does not."""
    out = subprocess.run(
        [audio.ffmpeg(), "-nostdin", "-nostats", "-v", "verbose", "-i", str(path), "-af",
         "apad=pad_dur=0.5,ebur128=framelog=verbose", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
    )
    values = [float(m) for m in re.findall(r"\bM:\s*(-?\d+(?:\.\d+)?)", out.stderr)]
    values = [v for v in values if v > -120]
    return max(values) if values else None


def _db(x: float) -> float:
    return 20 * np.log10(max(float(x), 1e-9))


def measure(path: Path) -> Measure:
    info = audio.probe(path)
    data, rate = decode_native(path)
    mono_abs = np.abs(data).max(axis=1) if data.size else np.zeros(1)
    peak = _db(mono_abs.max()) if data.size else -180.0
    audible = np.nonzero(mono_abs > 10 ** (AUDIBLE_DB / 20))[0]
    lead = audible[0] / rate if audible.size else len(mono_abs) / rate
    tail = mono_abs[-max(1, int(0.002 * rate)):]
    tail_db = _db(tail.max())
    # Loop seam: the step from the last sample back to the first, compared
    # with the usual step between neighbouring samples there (1 = seamless).
    if len(data) > 400:
        near = np.concatenate([np.abs(np.diff(data[-200:], axis=0)), np.abs(np.diff(data[:200], axis=0))])
        typical = float(np.median(near)) + 1e-6
        loop_jump = float(np.abs(data[0] - data[-1]).max()) / typical
    else:
        loop_jump = 99.0
    return Measure(info.duration, momentary_max(path), peak, info.channels, info.sample_rate,
                   info.codec, lead, tail_db, loop_jump)


def takes(res) -> list[dict]:
    return [f for f in res.data.get("files") or [] if isinstance(f, dict) and f.get("file")]


def check_sfx(res, problems_cls) -> list:
    """Problems with one sound effect resource (see module docstring)."""
    P = problems_cls
    where = str(res.folder)
    d = res.data
    shipped = res.source != "workspace"
    out = []
    if d.get("category") not in CATEGORIES:
        out.append(P(where, f"`category` must be one of {', '.join(CATEGORIES)}."))
    if d.get("intensity") is not None and d["intensity"] not in INTENSITIES:
        out.append(P(where, f"`intensity` must be one of {', '.join(INTENSITIES)}."))
    loop = bool(d.get("loop"))
    items = takes(res)
    if not items:
        return out + [P(where, "`files` must list the takes, each with `file`" + ("" if loop else " and `hit_at`") + ".")]
    if len(items) > MAX_TAKES:
        out.append(P(where, f"more than {MAX_TAKES} takes; keep the best {MAX_TAKES}."))
    if shipped and not loop and len(items) < 3 and d.get("category") not in ("ambience",):
        out.append(P(where, f"only {len(items)} take(s); 3 or more keep a repeated sound from sounding copied.", error=False))
    prints: list[tuple[str, tuple]] = []
    for item in items:
        name = item["file"]
        path = res.folder / name
        if not path.is_file():
            out.append(P(where, f"sound file {name} is missing."))
            continue
        try:
            m = measure(path)
        except audio.AudioError as exc:
            out.append(P(where, f"{name} is not a usable sound file ({exc})."))
            continue
        if shipped:
            if m.codec not in PACK_FORMATS:
                out.append(P(where, f"{name}: packs use FLAC (short sounds) or Ogg Vorbis (long loops), not {m.codec}."))
            if m.sample_rate != RATE:
                out.append(P(where, f"{name}: sample rate is {m.sample_rate} Hz; packs use {RATE} Hz."))
        if m.channels not in (1, 2):
            out.append(P(where, f"{name}: {m.channels} channels; use mono or stereo."))
        if m.peak > MAX_PEAK_DB:
            out.append(P(where, f"{name}: peaks at {m.peak:.1f} dBFS; keep it at -1 dBFS or below (no clipping)."))
        if m.lead > MAX_LEAD_S:
            out.append(P(where, f"{name}: starts after {m.lead * 1000:.0f} ms of silence; trim it."))
        if loop:
            if m.loop_jump > LOOP_JUMP:
                out.append(P(where, f"{name}: the end does not join the start smoothly; a loop would click."))
        elif m.tail_db > TAIL_DB:
            out.append(P(where, f"{name}: ends abruptly ({m.tail_db:.0f} dB in the last 2 ms); fade it out."))
        for key, real, tol in (("duration", m.duration, DURATION_TOL), ("loudness", m.loudness, LOUDNESS_TOL),
                               ("peak", m.peak, LOUDNESS_TOL)):
            given = item.get(key)
            if not isinstance(given, (int, float)):
                out.append(P(where, f"{name}: `{key}` is missing (measured: {real})."))
            elif real is not None and abs(given - real) > tol:
                out.append(P(where, f"{name}: `{key}` says {given}, the file measures {round(real, 3)}."))
        hit = item.get("hit_at")
        if not loop and isinstance(hit, (int, float)) and len(items) > 1:
            prints.append((name, fingerprint(path, hit)))
        if not loop:
            if not isinstance(hit, (int, float)):
                out.append(P(where, f"{name}: `hit_at` (where the sound lands, seconds) is missing."))
            elif not 0 <= hit <= m.duration:
                out.append(P(where, f"{name}: `hit_at` {hit} is outside the sound (0–{m.duration:.2f} s)."))
    for (na, fa), (nb, fb) in ((p, q) for i, p in enumerate(prints) for q in prints[i + 1:]):
        if same_take(fa, fb):
            out.append(P(where, f"{nb} sounds the same as {na} and lasts as long; a take must be a different "
                                f"performance of the sound. Remove it or vary it."))
    return out


_BANDS = np.geomspace(100, 16000, 25)


def fingerprint(path: Path, hit_at: float | None = None) -> tuple[np.ndarray, float]:
    """What a take sounds like: its level in 24 bands every 10 ms (dB, 0 at
    its loudest), from 50 ms before the hit point, for at most 2 s; and its
    length. Two takes are compared with take_difference."""
    x, sr = decode_native(path)
    x = x.astype(float).mean(axis=1)
    duration = len(x) / sr
    x = x[max(0, int(((hit_at or 0.0) - 0.05) * sr)):][: int(2.0 * sr)]
    n, hop = 2048, sr // 100
    x = np.pad(x, (n // 2, n))
    frames = np.lib.stride_tricks.sliding_window_view(x, n)[::hop] * np.hanning(n)
    power = np.abs(np.fft.rfft(frames, axis=1)) ** 2
    f = np.fft.rfftfreq(n, 1 / sr)
    bands = np.stack([power[:, (f >= lo) & (f < hi)].sum(axis=1) for lo, hi in zip(_BANDS[:-1], _BANDS[1:])], 1)
    db = 10 * np.log10(bands + 1e-12)
    return db - db.max(), duration


def take_difference(a: tuple[np.ndarray, float], b: tuple[np.ndarray, float]) -> float:
    """Average level difference (dB) between two takes over the parts that
    can be heard (within 40 dB of the loudest moment of either)."""
    (sa, _), (sb, _) = a, b
    n = max(len(sa), len(sb))
    sa = np.pad(sa, ((0, n - len(sa)), (0, 0)), constant_values=-120)
    sb = np.pad(sb, ((0, n - len(sb)), (0, 0)), constant_values=-120)
    heard = np.maximum(sa, sb) > -40
    if not heard.any():
        return 0.0
    return float(np.mean(np.abs(np.maximum(sa, -40) - np.maximum(sb, -40))[heard]))


def same_take(a: tuple[np.ndarray, float], b: tuple[np.ndarray, float]) -> bool:
    """True when two takes sound the same and last as long: a duplicate."""
    la, lb = a[1], b[1]
    return take_difference(a, b) < SAME_SOUND_DB and abs(la - lb) / max(la, lb, 1e-9) < SAME_LENGTH


def pack_size_mb(folder: Path) -> float:
    return sum(p.stat().st_size for p in folder.rglob("*") if p.is_file()) / 1e6


# ---------------------------------------------------------------- listening reel

TAKE_GAP_S = 0.3  # between takes of one sound: close together, as they repeat in a video
SOUND_GAP_S = 1.2  # between sounds
LABEL_GAP_S = 0.35


def reel(sounds: list, out: Path, speak=None) -> tuple[Path, list[dict]]:
    """One audio file with every take of every sound, in order, and a cue
    sheet (time → sound). With `speak(text, wav_path) -> bool`, each sound
    is announced by the system voice first, so it can be judged by ear
    without reading along."""
    import tempfile

    parts: list[np.ndarray] = []
    cues: list[dict] = []
    t = 0.0

    def add(x: np.ndarray):
        nonlocal t
        parts.append(x)
        t += len(x) / RATE

    def silence(s: float) -> np.ndarray:
        return np.zeros((int(s * RATE), 2), np.float32)

    def load(path: Path) -> np.ndarray:
        out_ = subprocess.run(
            [audio.ffmpeg(), "-nostdin", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "2",
             "-ar", str(RATE), "-"], capture_output=True, timeout=600)
        if out_.returncode != 0:
            raise audio.AudioError(f"Could not decode {path.name}.")
        return np.frombuffer(out_.stdout, np.float32).reshape(-1, 2).copy()

    with tempfile.TemporaryDirectory() as tmp:
        for res in sounds:
            if speak:
                wav = Path(tmp) / f"{res.id}.wav"
                spoken = [p for p in (wav, wav.with_suffix(".aiff")) if p.is_file()] if speak(res.name, wav) else []
                if spoken:  # (macOS writes .aiff)
                    add(load(spoken[0]) * 0.5)
                    add(silence(LABEL_GAP_S))
            for i, item in enumerate(takes(res), 1):
                path = res.folder / item["file"]
                if not path.is_file():
                    continue
                cues.append({"time": round(t, 2), "id": res.id, "name": res.name, "take": i, "file": item["file"]})
                x = load(path)
                if res.data.get("loop"):
                    x = x[: int(min(len(x) / RATE, 8.0) * RATE)]  # 8 s of a loop is enough to judge
                    fade = np.linspace(1, 0, int(0.3 * RATE))[:, None]
                    x[-len(fade):] *= fade
                add(x)
                add(silence(TAKE_GAP_S))
            add(silence(SOUND_GAP_S - TAKE_GAP_S))
        data = np.concatenate(parts) if parts else silence(1)
        raw = Path(tmp) / "reel.f32"
        data.astype(np.float32).tofile(raw)
        out.parent.mkdir(parents=True, exist_ok=True)
        res_ = subprocess.run(
            [audio.ffmpeg(), "-nostdin", "-v", "error", "-y", "-f", "f32le", "-ar", str(RATE), "-ac", "2",
             "-i", str(raw), "-c:a", "libmp3lame", "-q:a", "2", str(out)], capture_output=True, timeout=600)
        if res_.returncode != 0:
            raise audio.AudioError(f"Could not write the reel: {res_.stderr.decode('utf-8', 'replace').strip()}")
    return out, cues
