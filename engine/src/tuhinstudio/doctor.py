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
WHISPER_MODEL = "small"

_TEST_SCENE = '''\
from manim import *


class SkDoctorCheck(Scene):
    """5-second test: LaTeX, text, motion."""

    def construct(self):
        eq = MathTex(r"E = mc^2", font_size=96)
        label = Text("Tuhin Studio", font_size=40).next_to(eq, DOWN, buff=0.6)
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


def check_latex() -> Check:
    missing = [t for t in ("latex", "dvisvgm") if not system.which(t)]
    if missing:
        return Check("latex", "LaTeX for equations", False, f"missing: {', '.join(missing)}. Run /sk-setup.")
    return Check("latex", "LaTeX for equations", True, system.first_line(["latex", "--version"]))


def check_fonts() -> Check:
    try:
        import manimpango

        count = len(manimpango.list_fonts())
    except Exception as exc:  # noqa: BLE001 - report any failure in plain words
        return Check("fonts", "Fonts for text", False, f"font system did not load: {exc}")
    if count == 0:
        return Check("fonts", "Fonts for text", False, "no fonts found")
    return Check("fonts", "Fonts for text", True, f"{count} fonts available")


def check_whisper(model: str) -> Check:
    try:
        from faster_whisper import WhisperModel

        WhisperModel(model, device="cpu", compute_type="int8")
    except Exception as exc:  # noqa: BLE001
        return Check("whisper", "Whisper speech timing", False, f"model '{model}' did not load: {exc}")
    return Check("whisper", "Whisper speech timing", True, f"model '{model}' ready (CPU, int8)")


def check_blender() -> Check:
    exe = system.find_blender()
    if not exe:
        return Check("blender", "Blender for realistic 3D", False, "not installed (optional)", required=False)
    return Check("blender", "Blender for realistic 3D", True, system.first_line([exe, "--version"]), required=False)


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


def run_doctor(quick: bool = False, skip_whisper: bool = False, final: str | None = None) -> dict[str, Any]:
    """Check, measure, recommend. `final` ('1080p', '1440p', '4k') saves the
    user's own choice of final quality; without it, a saved choice is kept."""
    system.refresh_path()
    out_dir = config_dir() / "doctor"
    out_dir.mkdir(parents=True, exist_ok=True)

    checks: list[Check] = []
    report: dict[str, Any] = {"engine_version": __version__}

    with tempfile.TemporaryDirectory(prefix="tuhin_doctor_") as tmp:
        # Full path, never a Windows short name like C:\Users\ABCDEF~1:
        # MiKTeX fails on short names without writing a log.
        work = system.long_path(Path(tmp))
        checks.append(check_ffmpeg(work))
        checks.append(check_latex())
        checks.append(check_fonts())
        if skip_whisper:
            checks.append(Check("whisper", "Whisper speech timing", True, "skipped"))
        else:
            checks.append(check_whisper(WHISPER_MODEL))
        checks.append(check_blender())

        ok, secs, video, err = render_test(work, PREVIEW, timeout=900)
        checks.append(Check("render_preview", "Test animation (preview quality)", ok,
                            f"{secs:.0f} s" if ok else err))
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

    saved = load_config()
    ram = system.ram_gb()
    gpus = system.gpu_names()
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
    renderer = system.blender_renderer_for(gpus, ram)
    rec_name = quality.recommend_final(mpm)
    recommended = {"final": rec_name, "blender_renderer": renderer}

    # The user's choices are kept; only missing ones come from the recommendation.
    render = quality.choose_render(saved.get("render"), rec_name, renderer, WHISPER_MODEL, final)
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
        f"Blender {r['blender_renderer'].capitalize()}, finals run {report['final_queue']}."
    )
    if quality.label(r["final"]) != quality.label(rec_size):
        lines.append("Your final quality differs from the recommendation; it is kept because it is your choice.")
    if report.get("test_video"):
        lines.append(f"Test video: {report['test_video']}")
    lines.append("")
    lines.append("Ready." if report["ok"] else "Not ready: fix the FAIL items (run /sk-setup), then run tuhin doctor again.")
    return "\n".join(lines)
