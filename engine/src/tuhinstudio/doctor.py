"""`tuhin doctor`: check every component from the engine's side, render a
test animation, measure render speed and save quality defaults.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from . import __version__, quality, system
from .config import config_dir, load_config, update_config

TEST_SECONDS = 5
FINAL = quality.FINALS["4k"]  # the speed test always measures 4K
PREVIEW = quality.PREVIEW

_TEST_SCENE = '''\
from manim import *
from tuhinstudio.fontlib import make_text


class SkDoctorCheck(Scene):
    """5-second test: LaTeX (with package macros), core font, motion."""

    def construct(self):
        eq = MathTex(r"E = mc^2", font_size=96)
        label = make_text("Tuhin Studio", "inter", 700, font_size=40).next_to(eq, DOWN, buff=0.6)
        self.play(Write(eq), run_time=2)
        self.play(FadeIn(label, shift=UP * 0.3), run_time=1)
        self.play(eq.animate.scale(1.4).set_color(BLUE), run_time=1)
        self.wait(1)
'''


@dataclass
class Check:
    id: str
    label: str
    ok: bool
    detail: str = ""
    required: bool = True


def _run(cmd: list[str], timeout: int, cwd: Path | None = None) -> tuple[int, str]:
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    try:
        out = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, cwd=cwd, env=env,
        )
        return out.returncode, (out.stderr or out.stdout or "").strip()
    except subprocess.TimeoutExpired:
        return 1, f"timed out after {timeout} s"
    except OSError as exc:
        return 1, str(exc)


def _tail(text: str, lines: int = 6) -> str:
    return "\n".join(text.splitlines()[-lines:])


def check_ffmpeg(work: Path) -> Check:
    exe = system.which("ffmpeg")
    if not exe:
        return Check("ffmpeg", "FFmpeg encodes video", False, "ffmpeg not found. Run /sk-setup.")
    out = work / "ffmpeg_test.mp4"
    code, err = _run(
        [exe, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=1:size=320x240:rate=30",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out)],
        timeout=120,
    )
    if code != 0 or not out.exists() or out.stat().st_size == 0:
        return Check("ffmpeg", "FFmpeg encodes video", False, _tail(err) or "encode failed")
    version = system.first_line([exe, "-version"])
    return Check("ffmpeg", "FFmpeg encodes video", True, version)


# Uses Manim's own LaTeX preamble plus macros from its key packages, so a
# LaTeX installation that lacks packages fails here, during setup, with the
# package name, instead of in the middle of a video.
_LATEX_TEST_EXPR = r"\dv{x}{t} + \mathds{R} + \mathscr{L} + \lesssim \frac{a}{b}"


def check_latex(work: Path) -> Check:
    label = "LaTeX for equations"
    missing = [t for t in ("latex", "dvisvgm") if not system.which(t)]
    if missing:
        return Check("latex", label, False, f"missing: {', '.join(missing)}. Run /sk-setup.")
    version = system.first_line(["latex", "--version"])
    try:
        from manim.utils.tex_templates import TexTemplateLibrary

        # Same wrapping as Manim's MathTex: the expression inside an align* environment.
        code = TexTemplateLibrary.default.get_texcode_for_expression_in_env(_LATEX_TEST_EXPR, "align*")
    except Exception as exc:  # noqa: BLE001
        return Check("latex", label, False, f"could not prepare the LaTeX test: {exc}")
    tex = work / "sk_latex_test.tex"
    tex.write_text(code, encoding="utf-8")
    rc, err = _run(
        ["latex", "-interaction=nonstopmode", "-halt-on-error", f"-output-directory={work}", str(tex)],
        timeout=600, cwd=work,
    )
    log = work / "sk_latex_test.log"
    log_text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    if rc != 0 or not (work / "sk_latex_test.dvi").exists():
        import re

        files = sorted(set(re.findall(r"File `([^']+)' not found", log_text)))
        if files:
            return Check("latex", label, False,
                         f"missing LaTeX packages: {', '.join(files)}. Run /sk-setup to install them.")
        return Check("latex", label, False, _tail(log_text or err) or "LaTeX test failed")
    return Check("latex", label, True, f"{version}; Manim's packages OK")


def check_fonts() -> Check:
    from . import fontlib, library

    label = "Fonts for text"
    if library.library_root() is None:
        return Check("fonts", label, False, "the plugin's resource library was not found. Run /sk-setup.")
    resources, problems = library.check()
    errors = [p for p in problems if p.error]
    if errors:
        return Check("fonts", label, False, f"{len(errors)} library problem(s), e.g. {errors[0].where}: "
                                             f"{errors[0].message} Run `tuhin library check`.")
    fonts = [r for r in resources if r.type == "font"]
    try:
        bad = [p.name for r in fonts for p in r.files() if not fontlib.try_load(p)]
        sample = fontlib.choose("inter", 700)
    except Exception as exc:  # noqa: BLE001 - report any failure in plain words
        return Check("fonts", label, False, f"font system did not load: {exc}")
    if bad:
        return Check("fonts", label, False, f"font files the text engine cannot load: {', '.join(bad[:5])}")
    return Check("fonts", label, True, f"{len(fonts)} fonts ready (e.g. {sample.family} Bold)")


# Speech recognition test. A short sentence is spoken by the system's own
# voice (no recording ships with the engine), transcribed exactly the way
# `tuhin align` does it, and compared with the text. The time it takes picks
# the model: large-v3-turbo (best) unless this computer is too slow for it.
WHISPER_BEST = "large-v3-turbo"
WHISPER_FALLBACK = "small"
TURBO_VS_SMALL = 2.5  # turbo takes about 2.5x as long as small (measured 2026-12-13)
MAX_MINUTES_PER_10 = 30.0  # turbo only if 10 min of voiceover takes at most this
TURBO_MIN_RAM_GB = 6
MIN_WORDS_HEARD = 0.8

TEST_SPEECH = (
    "Tuhin Studio is checking speech recognition on this computer. "
    "The quick brown fox jumps over the lazy dog. "
    "Seven planets circle a quiet yellow star, and the morning light arrives eight minutes after it leaves the sun. "
    "A good video needs a clear voice, simple pictures, and careful timing. "
    "Thank you for waiting."
)


def _speak(text: str, out: Path) -> bool:
    """Write `text` as speech with the system's own voice. False if there is none."""
    if sys.platform == "win32":
        quoted = lambda s: "'" + s.replace("'", "''") + "'"
        script = (
            "Add-Type -AssemblyName System.Speech;"
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
            f"$s.SetOutputToWaveFile({quoted(str(out))});"
            f"$s.Speak({quoted(text)}); $s.Dispose()"
        )
        cmd = ["powershell", "-NoProfile", "-NonInteractive", "-Command", script]
    elif sys.platform == "darwin":
        out = out.with_suffix(".aiff")
        cmd = ["say", "-o", str(out), text]
    else:
        exe = system.which("espeak-ng") or system.which("espeak")
        if not exe:
            return False
        cmd = [exe, "-w", str(out), text]
    code, _ = _run(cmd, timeout=120)
    return code == 0 and out.exists() and out.stat().st_size > 1000


def make_test_audio(work: Path) -> tuple[Any, str | None]:
    """16 kHz samples of the test sentence, and the sentence (None: no system voice,
    so the samples are a stand-in sound that only proves Whisper runs)."""
    import numpy as np

    from . import audio

    wav = work / "speech_test.wav"
    if _speak(TEST_SPEECH, wav):
        path = wav if wav.exists() else wav.with_suffix(".aiff")
        try:
            return audio.decode(path), TEST_SPEECH
        except audio.AudioError:
            pass
    rng = np.random.default_rng(0)
    return (rng.standard_normal(audio.WHISPER_RATE * 25).astype(np.float32) * 0.05), None


def _words(text: str) -> list[str]:
    import re

    return re.findall(r"[a-z0-9]+", text.lower())


def whisper_trial(model_name: str, samples: Any, expected: str | None) -> dict[str, Any]:
    """Load one model and transcribe the test sound like `tuhin align` does."""
    from . import align

    result: dict[str, Any] = {"model": model_name, "ok": False}
    try:
        model = align.load_model(model_name)  # downloads it on first use
        start = time.perf_counter()
        if expected is None:
            # Stand-in sound: the silence filter would skip it, so run the model on it directly.
            segments, _ = model.transcribe(samples, language="en", vad_filter=False, beam_size=5)
            heard = " ".join(s.text for s in segments)
        else:
            heard = " ".join(w["text"] for w in align.transcribe(model, samples, "en", None)["words"])
        seconds = time.perf_counter() - start
    except Exception as exc:  # noqa: BLE001
        result["error"] = f"{type(exc).__name__}: {exc}"
        return result
    audio_seconds = len(samples) / 16000
    result.update({
        "seconds": round(seconds, 1),
        "minutes_per_10": round(seconds / audio_seconds * 10, 1),
        "heard": heard.strip(),
    })
    if expected is None:
        result["ok"] = True
        result["approximate"] = True
    else:
        want, got = _words(expected), set(_words(heard))
        result["words_heard"] = round(sum(w in got for w in want) / len(want), 2)
        result["ok"] = result["words_heard"] >= MIN_WORDS_HEARD
        if not result["ok"]:
            result["error"] = f"heard only {result['words_heard']:.0%} of the test sentence: {heard.strip()[:120]!r}"
    return result


def check_whisper(work: Path, ram_gb: int) -> tuple[Check, str | None, dict[str, Any]]:
    """Test speech recognition and choose the model. Returns the check, the
    model to use (None if Whisper does not work) and the measurements."""
    label = "Speech recognition (voiceover to script)"
    samples, expected = make_test_audio(work)
    small = whisper_trial(WHISPER_FALLBACK, samples, expected)
    info: dict[str, Any] = {"test": "system voice" if expected else "stand-in sound", WHISPER_FALLBACK: small}
    if not small["ok"]:
        return Check("whisper", label, False, f"Whisper does not work: {small.get('error')}"), None, info

    estimate = small["minutes_per_10"] * TURBO_VS_SMALL
    chosen, why = WHISPER_FALLBACK, ""
    if ram_gb and ram_gb < TURBO_MIN_RAM_GB:
        why = f"{ram_gb} GB memory is too little for the best model"
    elif estimate > MAX_MINUTES_PER_10:
        why = f"the best model would take about {estimate:.0f} min per 10 min of voiceover"
    else:
        turbo = whisper_trial(WHISPER_BEST, samples, expected)
        info[WHISPER_BEST] = turbo
        if not turbo["ok"]:
            why = f"the best model failed its test ({turbo.get('error')})"
        elif turbo["minutes_per_10"] > MAX_MINUTES_PER_10:
            why = f"the best model takes about {turbo['minutes_per_10']:.0f} min per 10 min of voiceover"
        else:
            chosen = WHISPER_BEST
    used = info.get(chosen, small)
    speed = f"about {max(1, round(used['minutes_per_10']))} min per 10 min of voiceover"
    heard = "test sentence heard correctly" if expected else "runs (no system voice to test words; speed is approximate)"
    detail = f"{chosen}: {heard}; {speed}"
    if why:
        detail += f". Using the lighter model because {why}"
    return Check("whisper", label, True, detail), chosen, info


BLENDER_MIN = (4, 2)

# Renders one small frame of Blender's default scene, headless.
_BLENDER_TEST = '''\
import sys
import bpy

kind, out = sys.argv[sys.argv.index("--") + 1:][:2]
scene = bpy.context.scene
engines = bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items.keys()
if kind == "eevee":
    scene.render.engine = next(e for e in engines if "EEVEE" in e)
    try:
        scene.eevee.taa_render_samples = 4
    except AttributeError:
        pass
else:
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 4
scene.render.resolution_x, scene.render.resolution_y = 320, 180
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.filepath = out
bpy.ops.render.render(write_still=True)
'''


def _blender_try(exe: str, work: Path, kind: str) -> bool:
    script = work / "sk_blender_test.py"
    script.write_text(_BLENDER_TEST, encoding="utf-8")
    out = work / f"blender_{kind}.png"
    code, _ = _run(
        [exe, "-b", "--factory-startup", "--python-exit-code", "1", "--python", str(script), "--", kind, str(out)],
        timeout=600, cwd=work,
    )
    return code == 0 and out.exists()


def check_blender(work: Path) -> tuple[Check, bool | None]:
    """Blender is optional. Returns the check and whether Eevee (the fast
    renderer) works on this computer; None when Blender is not usable."""
    label = "Blender for realistic 3D"
    exe = system.find_blender()
    if not exe:
        return Check("blender", label, False, "not installed (optional)", required=False), None
    line = system.first_line([exe, "--version"])
    parts = [int(p) for p in __import__("re").findall(r"\d+", line)[:2]] or [0, 0]
    if tuple(parts) < BLENDER_MIN:
        return Check("blender", label, False,
                     f"{line} is too old; version {BLENDER_MIN[0]}.{BLENDER_MIN[1]} or newer is needed. "
                     "Run /sk-setup to upgrade.", required=False), None
    if _blender_try(exe, work, "eevee"):
        return Check("blender", label, True, f"{line}; 3D test render OK (Eevee)", required=False), True
    if _blender_try(exe, work, "cycles"):
        return Check("blender", label, True,
                     f"{line}; the fast renderer (Eevee) does not work on this computer, "
                     "so 3D uses Cycles on the processor (slower)", required=False), False
    return Check("blender", label, False, f"{line}; 3D test render failed", required=False), None


def render_test(work: Path, size: dict[str, int], timeout: int) -> tuple[bool, float, Path | None, str]:
    scene = work / "sk_doctor_scene.py"
    scene.write_text(_TEST_SCENE, encoding="utf-8")
    media = work / f"media_{size['height']}"
    cmd = [
        sys.executable, "-m", "manim", "render",
        "--disable_caching", "--progress_bar", "none", "-v", "WARNING",
        "--media_dir", str(media),
        "--resolution", f"{size['width']},{size['height']}",
        "--fps", str(size["fps"]),
        str(scene), "SkDoctorCheck",
    ]
    # One automatic retry: right after an install, Windows can briefly fail to
    # load new library files (e.g. while antivirus scans them).
    err = ""
    seconds = 0.0
    for _attempt in range(2):
        start = time.perf_counter()
        code, err = _run(cmd, timeout=timeout, cwd=work)
        seconds = time.perf_counter() - start
        videos = list(media.rglob("SkDoctorCheck.mp4"))
        if code == 0 and videos:
            return True, seconds, videos[0], ""
    return False, seconds, None, _tail(err) or "render failed"


def run_doctor(quick: bool = False, skip_whisper: bool = False, final: str | None = None,
               whisper: str | None = None) -> dict[str, Any]:
    """Check, measure, recommend. `final` ('1080p', '1440p', '4k') saves the
    user's own choice of final quality; without it, a saved choice is kept.
    `whisper` saves the user's own choice of speech model (kept from then on)."""
    system.refresh_path()
    ram = system.ram_gb()
    whisper_choice: str | None = None
    whisper_info: dict[str, Any] = {}
    out_dir = config_dir() / "doctor"
    out_dir.mkdir(parents=True, exist_ok=True)

    checks: list[Check] = []
    report: dict[str, Any] = {"engine_version": __version__}

    with tempfile.TemporaryDirectory(prefix="tuhin_doctor_") as tmp:
        # Full path, never a Windows short name like C:\Users\ABCDEF~1:
        # MiKTeX fails on short names without writing a log.
        work = system.long_path(Path(tmp))
        checks.append(check_ffmpeg(work))
        checks.append(check_latex(work))
        checks.append(check_fonts())
        whisper_at = len(checks)  # shown here in the report, but run after the speed test (see below)
        blender_check, eevee_ok = check_blender(work)
        checks.append(blender_check)

        ok, secs, video, err = render_test(work, PREVIEW, timeout=900)
        # The first render also fills one-time caches (LaTeX, fonts), so its
        # time is not a speed measurement; only the 4K render is.
        checks.append(Check("render_preview", "Test animation (preview quality)", ok,
                            f"{secs:.0f} s, including one-time warm-up" if ok else err))
        if ok and video:
            shutil.copy2(video, out_dir / "test_preview.mp4")
            report["test_video"] = str(out_dir / "test_preview.mp4")

        speed: dict[str, Any] = {}
        if ok and not quick:
            ok4k, secs4k, video4k, err4k = render_test(work, FINAL, timeout=3600)
            checks.append(Check("render_4k", "Test animation (4K final quality)", ok4k,
                                f"{secs4k:.0f} s" if ok4k else err4k))
            if ok4k and video4k:
                shutil.copy2(video4k, out_dir / "test_4k.mp4")
                frames = TEST_SECONDS * FINAL["fps"]
                sec_per_frame = secs4k / frames
                speed = {
                    "sec_per_frame_4k": round(sec_per_frame, 2),
                    "minutes_per_video_minute_4k": round(sec_per_frame * FINAL["fps"], 1),
                }

        # The speech test works the processor hard; run before the 4K speed test it
        # heated the processor and made the render measure ~40% slower (seen 2026-12-14).
        if skip_whisper:
            checks.insert(whisper_at, Check("whisper", "Speech recognition (voiceover to script)", True, "skipped"))
        else:
            whisper_check, whisper_choice, whisper_info = check_whisper(work, ram)
            checks.insert(whisper_at, whisper_check)

    saved = load_config()
    gpus = system.gpu_names()
    if whisper_info:
        speed["whisper_minutes_per_10"] = {
            m: whisper_info[m]["minutes_per_10"] for m in (WHISPER_FALLBACK, WHISPER_BEST)
            if m in whisper_info and "minutes_per_10" in whisper_info[m]
        }
    hardware = {
        "os": sys.platform,
        "cpu": system.cpu_name(),
        "cores": os.cpu_count(),
        "ram_gb": ram,
        "gpu": "; ".join(gpus),
        "measured_at": datetime.now().isoformat(timespec="seconds"),
        **speed,
    }
    # With --quick there is no new speed measurement: reuse the last one.
    mpm = speed.get("minutes_per_video_minute_4k",
                    (saved.get("hardware") or {}).get("minutes_per_video_minute_4k"))
    # Eevee needs a working graphics driver; if the 3D test showed it does not
    # work here, Cycles is the only option, whatever was chosen before.
    renderer = "cycles" if eevee_ok is False else system.blender_renderer_for(gpus, ram)
    rec_name = quality.recommend_final(mpm)
    recommended = {"final": rec_name, "blender_renderer": renderer}
    if whisper_choice:
        recommended["whisper_model"] = whisper_choice

    # The user's choices are kept; only missing ones come from the recommendation.
    render = quality.choose_render(saved.get("render"), rec_name, renderer, whisper_choice, final, whisper)
    if eevee_ok is False:
        render["blender_renderer"] = "cycles"
    final_minutes = quality.estimate_minutes(mpm, render["final"])

    all_ok = all(c.ok for c in checks if c.required)
    changes: dict[str, Any] = {"render": render}
    if all_ok:
        changes.update({"hardware": hardware, "recommended": recommended})
    update_config(changes, replace=("render",))

    report.update({
        "ok": all_ok,
        "checks": [asdict(c) for c in checks],
        "hardware": hardware,
        "minutes_per_video_minute_4k": mpm,
        "recommended": recommended,
        "render": render,
        "final_minutes_per_video_minute": final_minutes,
        "final_queue": quality.queue_for(final_minutes),
        "profile_saved": all_ok,
    })
    return report


def format_report(report: dict[str, Any]) -> str:
    lines = [f"Tuhin Studio doctor (engine {report['engine_version']})", ""]
    for c in report["checks"]:
        mark = "OK  " if c["ok"] else ("--  " if not c["required"] else "FAIL")
        lines.append(f"  [{mark}] {c['label']}: {c['detail']}")
    lines.append("")
    r = report["render"]
    rec = report["recommended"]
    mpm = report["minutes_per_video_minute_4k"]
    if mpm is not None:
        lines.append(
            f"Speed: 4K takes about {mpm} minutes per minute of video on this computer "
            "(simple scenes; detailed scenes take longer)."
        )
    rec_size = quality.FINALS[rec["final"]]
    lines.append(f"Recommended final quality for this computer: {quality.label(rec_size)} {rec_size['fps']} fps.")
    est = report["final_minutes_per_video_minute"]
    est_text = f" (about {est} min per minute of video)" if est is not None else ""
    lines.append(
        f"Your settings: previews {quality.label(r['preview'])} {r['preview']['fps']} fps, "
        f"finals {quality.label(r['final'])} {r['final']['fps']} fps{est_text}, "
        f"Blender {r['blender_renderer'].capitalize()}, finals run {report['final_queue']}"
        + (f", speech model {r['whisper_model']}." if r.get("whisper_model") else ".")
    )
    if quality.label(r["final"]) != quality.label(rec_size):
        lines.append("Your final quality differs from the recommendation; it is kept because it is your choice.")
    if report.get("test_video"):
        lines.append(f"Test video: {report['test_video']}")
    lines.append("")
    lines.append("Ready." if report["ok"] else "Not ready: fix the FAIL items (run /sk-setup), then run tuhin doctor again.")
    return "\n".join(lines)
