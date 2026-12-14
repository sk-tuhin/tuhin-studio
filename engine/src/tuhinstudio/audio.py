"""Audio helpers: read any voiceover file with FFmpeg, fingerprint it and
check its quality.

All decoding goes through FFmpeg (the same one the rest of the engine uses),
never through a Python audio library, so every format FFmpeg reads works the
same on Windows, macOS and Linux.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from . import system

WHISPER_RATE = 16000

# Quality thresholds (plain-word notes are written for each one).
CLIP_LEVEL = 0.999  # a sample at or above this (of full scale) is clipped
CLIP_RUN = 3  # this many clipped samples in a row count as clipping
CLIP_MERGE_S = 0.25  # clipped spots closer than this are reported as one
SPEECH_DBFS = -45.0  # 10 ms frames louder than this count as sound
LONG_SILENCE_S = 2.0
QUIET_LUFS = -30.0
LOUD_LUFS = -10.0
LOW_RATE = 44100


class AudioError(RuntimeError):
    """The file cannot be read as audio."""


def ffmpeg() -> str:
    exe = system.which("ffmpeg")
    if not exe:
        system.refresh_path()
        exe = system.which("ffmpeg")
    if not exe:
        raise AudioError("FFmpeg was not found. Run /sk-setup.")
    return exe


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fmt_time(seconds: float) -> str:
    """0:41 or 1:02:05 (plain clock time for reports)."""
    s = int(round(seconds))
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


@dataclass
class StreamInfo:
    duration: float
    sample_rate: int
    channels: int
    codec: str


def probe(path: Path) -> StreamInfo:
    """Duration, sample rate, channels and codec of the first audio stream."""
    exe = system.which("ffprobe") or str(Path(ffmpeg()).with_name("ffprobe" + Path(ffmpeg()).suffix))
    try:
        out = subprocess.run(
            [exe, "-v", "error", "-select_streams", "a:0", "-show_entries",
             "stream=codec_name,sample_rate,channels:format=duration", "-of", "json", str(path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise AudioError(f"Could not read {Path(path).name}: {exc}") from exc
    try:
        data = json.loads(out.stdout or "{}")
        stream = data["streams"][0]
        return StreamInfo(
            duration=float(data["format"]["duration"]),
            sample_rate=int(stream["sample_rate"]),
            channels=int(stream["channels"]),
            codec=str(stream.get("codec_name", "")),
        )
    except (KeyError, IndexError, ValueError) as exc:
        detail = (out.stderr or "").strip().splitlines()
        raise AudioError(f"{Path(path).name} has no readable audio. {detail[-1] if detail else ''}".strip()) from exc


def decode(path: Path, rate: int = WHISPER_RATE) -> np.ndarray:
    """Mono float32 samples at `rate` (16 kHz is what Whisper expects)."""
    out = subprocess.run(
        [ffmpeg(), "-nostdin", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "1", "-ar", str(rate), "-"],
        capture_output=True, timeout=1800,
    )
    if out.returncode != 0:
        raise AudioError(f"Could not decode {Path(path).name}: {out.stderr.decode('utf-8', 'replace').strip()}")
    return np.frombuffer(out.stdout, np.float32).copy()


def _loudness(path: Path) -> tuple[float | None, float | None]:
    """Integrated loudness (LUFS) and true peak (dBTP), measured by FFmpeg's EBU R128 meter."""
    out = subprocess.run(
        [ffmpeg(), "-nostdin", "-nostats", "-i", str(path), "-filter_complex", "ebur128=peak=true", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800,
    )
    summary = out.stderr.rsplit("Summary:", 1)[-1]
    i = re.search(r"I:\s*(-?[\d.]+|-inf)\s*LUFS", summary)
    p = re.search(r"Peak:\s*(-?[\d.]+|-inf)\s*dBFS", summary)
    as_float = lambda m: None if not m or m.group(1) == "-inf" else float(m.group(1))
    return as_float(i), as_float(p)


def _clipping_and_edges(path: Path, info: StreamInfo) -> tuple[list[tuple[float, float]], float, float]:
    """Clipped spots, silence before the first sound and after the last one.

    Reads the file in one-second blocks at its own sample rate and channels,
    so a clipped sample on one channel is not hidden by mixing to mono.
    """
    rate, ch = info.sample_rate, max(1, info.channels)
    proc = subprocess.Popen(
        [ffmpeg(), "-nostdin", "-v", "error", "-i", str(path), "-f", "f32le", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    block = rate * ch * 4
    frame = max(1, rate // 100)  # 10 ms
    pos = 0  # samples per channel read so far
    clips: list[tuple[float, float]] = []
    run_start, run_len = None, 0
    first_sound, last_sound = None, None
    carry = np.zeros((0, ch), np.float32)
    try:
        while True:
            raw = proc.stdout.read(block)
            if not raw:
                break
            data = np.frombuffer(raw[: len(raw) // (4 * ch) * 4 * ch], np.float32).reshape(-1, ch)
            peak = np.abs(data).max(axis=1)
            # clipping: runs of CLIP_RUN or more samples at full scale
            for i in np.flatnonzero(peak >= CLIP_LEVEL):
                t = pos + int(i)
                if run_start is not None and t == run_start + run_len:
                    run_len += 1
                else:
                    if run_start is not None and run_len >= CLIP_RUN:
                        clips.append((run_start / rate, (run_start + run_len) / rate))
                    run_start, run_len = t, 1
            # sound edges on 10 ms frames
            frames = np.concatenate([carry, data])
            n = len(frames) // frame
            if n:
                rms = np.sqrt((frames[: n * frame] ** 2).reshape(n, frame, ch).mean(axis=(1, 2)))
                loud = np.flatnonzero(20 * np.log10(rms + 1e-12) > SPEECH_DBFS)
                base = pos - len(carry)
                if len(loud):
                    if first_sound is None:
                        first_sound = (base + int(loud[0]) * frame) / rate
                    last_sound = (base + (int(loud[-1]) + 1) * frame) / rate
            carry = frames[n * frame:]
            pos += len(data)
    finally:
        proc.stdout.close()
        proc.wait()
    if run_start is not None and run_len >= CLIP_RUN:
        clips.append((run_start / rate, (run_start + run_len) / rate))

    merged: list[list[float]] = []
    for a, b in clips:
        if merged and a - merged[-1][1] <= CLIP_MERGE_S:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    total = pos / rate
    lead = first_sound if first_sound is not None else total
    tail = total - last_sound if last_sound is not None else total
    return [(round(a, 2), round(b, 2)) for a, b in merged], round(lead, 2), round(tail, 2)


@dataclass
class Quality:
    duration: float
    sample_rate: int
    channels: int
    codec: str
    loudness_lufs: float | None
    true_peak_db: float | None
    clipping: list[tuple[float, float]]
    lead_silence: float
    tail_silence: float
    notes: list[str] = field(default_factory=list)  # plain words, one per finding
    ok: bool = True  # False only when the file cannot be used at all

    def to_json(self) -> dict:
        data = asdict(self)
        data["clipping"] = [list(c) for c in self.clipping]
        return data


def check_quality(path: Path) -> Quality:
    """Measure one voiceover file and describe any problem in plain words."""
    info = probe(path)
    lufs, peak = _loudness(path)
    clips, lead, tail = _clipping_and_edges(path, info)
    q = Quality(round(info.duration, 2), info.sample_rate, info.channels, info.codec,
                lufs, peak, clips, lead, tail)

    if info.duration < 1.0 or lead >= info.duration - 0.05:
        q.ok = False
        q.notes.append("No speech found: the file is silent or under 1 second.")
        return q
    if clips:
        times = ", ".join(fmt_time(a) for a, _ in clips[:5])
        more = f" and {len(clips) - 5} more" if len(clips) > 5 else ""
        q.notes.append(f"Clipping (distorted loud spots) at {times}{more}. Re-recording those lines is best.")
    if lufs is not None and lufs < QUIET_LUFS:
        q.notes.append(f"Very quiet ({lufs:.0f} LUFS). It will be raised in the final mix, which also raises noise.")
    if lufs is not None and lufs > LOUD_LUFS:
        q.notes.append(f"Very loud ({lufs:.0f} LUFS). It will be lowered in the final mix.")
    if lead > LONG_SILENCE_S:
        q.notes.append(f"{lead:.1f} s of silence before the voice starts.")
    if tail > LONG_SILENCE_S:
        q.notes.append(f"{tail:.1f} s of silence after the voice ends.")
    if info.sample_rate < LOW_RATE:
        q.notes.append(f"Recorded at {info.sample_rate / 1000:g} kHz. Fine for timing, "
                       "but it may sound dull in the final video (44.1 or 48 kHz is best).")
    return q
