"""Sound effects made from recipes: whooshes, risers, impacts, interface
sounds, shimmers, tech sounds, drones and more.

Every sound is computed, not recorded, so it belongs to Tuhin Studio and can
ship with the plugin. A recipe plus a seed always gives the same sound; the
seed makes the takes of one sound differ slightly, like real takes.

Building blocks:
- shaped noise: noise whose spectrum is set for every moment (a whoosh is a
  band of noise that moves up and down while it swells and fades);
- oscillators whose pitch can glide;
- a small reverb for tails, saturation for weight, stereo panning.

Each recipe returns `Sound(samples [n, 2], hit_at)`; `finish()` trims,
fades, normalizes to -1 dBFS and writes the file.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np

from . import audio

SR = 48000
N_FFT = 2048
HOP = 512
TARGET_PEAK_DB = -1.0


@dataclass
class Sound:
    x: np.ndarray  # [n, 2] float
    hit_at: float | None  # seconds; None for loops
    loop: bool = False


# ---------------------------------------------------------------- building blocks

def t_axis(dur: float) -> np.ndarray:
    return np.arange(int(dur * SR)) / SR


def env_adsr(n: int, attack: float, release: float, curve: float = 2.0) -> np.ndarray:
    """Rise over `attack` seconds, then fall to zero over `release` seconds."""
    a, r = max(1, int(attack * SR)), max(1, int(release * SR))
    e = np.zeros(n)
    a = min(a, n)
    e[:a] = np.linspace(0, 1, a) ** curve
    r = min(r, n - a)
    if r > 0:
        e[a:a + r] = np.linspace(1, 0, r) ** curve
    return e


def env_exp(n: int, decay: float, attack: float = 0.002) -> np.ndarray:
    """Fast attack, exponential decay (`decay` = seconds to fall by 60 dB)."""
    t = np.arange(n) / SR
    e = np.exp(-6.9 * t / max(decay, 1e-3))
    a = max(1, int(attack * SR))
    e[:a] *= np.linspace(0, 1, a)
    return e


def osc(freq, dur: float, shape: str = "sine", rng=None, phase: float = 0.0) -> np.ndarray:
    """An oscillator; `freq` is a number or an array (a glide). Saw and square
    are built from harmonics below the Nyquist limit, so they never alias."""
    n = int(dur * SR)
    f = np.broadcast_to(np.asarray(freq, float), (n,)) if np.ndim(freq) == 0 else np.asarray(freq, float)[:n]
    ph = 2 * np.pi * np.cumsum(f) / SR + phase
    if shape == "sine":
        return np.sin(ph)
    if shape == "tri":
        return 2 / np.pi * np.arcsin(np.sin(ph))
    out = np.zeros(n)
    top = SR / 2 / max(float(f.max()), 1.0)
    step = 2 if shape == "square" else 1
    for k in range(1, int(top) + 1, step):
        fade = np.clip((SR / 2 - k * f) / (0.1 * SR / 2), 0, 1)  # roll off near Nyquist
        out += fade * np.sin(k * ph) / k
    return out * (2 / np.pi)


def shaped_noise(dur: float, gain: Callable[[np.ndarray, np.ndarray], np.ndarray], rng,
                 channels: int = 2) -> np.ndarray:
    """Noise whose spectrum follows gain(times[frames,1], freqs[1,bins])."""
    n = int(dur * SR)
    frames = n // HOP + 2
    times = (np.arange(frames) * HOP / SR)[:, None]
    freqs = np.fft.rfftfreq(N_FFT, 1 / SR)[None, :]
    mag = np.maximum(gain(times, freqs), 0)
    win = np.hanning(N_FFT)
    out = np.zeros((n + N_FFT, channels))
    for c in range(channels):
        phase = rng.uniform(0, 2 * np.pi, mag.shape)
        blocks = np.fft.irfft(mag * np.exp(1j * phase), n=N_FFT, axis=1) * win
        for i in range(frames):
            s = i * HOP
            if s >= n:
                break
            out[s:s + N_FFT, c] += blocks[i]
    out = out[N_FFT // 2:N_FFT // 2 + n]
    return out / (np.abs(out).max() + 1e-9)


def band(freqs, center, width_oct):
    """A smooth band around `center` Hz, `width_oct` octaves wide (log-gaussian)."""
    f = np.maximum(freqs, 1.0)
    return np.exp(-0.5 * (np.log2(f / np.maximum(center, 1.0)) / width_oct) ** 2)


def lowpass_gain(freqs, cutoff, slope_oct: float = 1.0):
    f = np.maximum(freqs, 1.0)
    return 1 / (1 + (f / np.maximum(cutoff, 1.0)) ** (2 / slope_oct))


def highpass_gain(freqs, cutoff, slope_oct: float = 1.0):
    f = np.maximum(freqs, 1.0)
    return 1 / (1 + (np.maximum(cutoff, 1.0) / f) ** (2 / slope_oct))


def fft_filter(x: np.ndarray, gain_fn: Callable[[np.ndarray], np.ndarray]) -> np.ndarray:
    """A fixed filter applied to a whole signal (mono or [n, c])."""
    X = np.fft.rfft(x, axis=0)
    g = gain_fn(np.fft.rfftfreq(x.shape[0], 1 / SR))
    return np.fft.irfft(X * (g[:, None] if X.ndim == 2 else g), n=x.shape[0], axis=0)


def stereo(mono: np.ndarray, pan=0.0) -> np.ndarray:
    """Equal-power pan; `pan` -1 (left) … 1 (right), a number or an array."""
    p = (np.asarray(pan, float) + 1) * np.pi / 4
    return np.stack([mono * np.cos(p), mono * np.sin(p)], axis=1)


def widen(x: np.ndarray, rng, amount: float = 0.3, ms: float = 12.0) -> np.ndarray:
    """A little width: a slightly delayed copy, opposite in each channel."""
    d = int(ms / 1000 * SR)
    m = x.mean(axis=1)
    side = np.concatenate([np.zeros(d), m[:-d]]) * amount if d < len(m) else np.zeros_like(m)
    return np.stack([x[:, 0] + side, x[:, 1] - side], axis=1)


def reverb(x: np.ndarray, rng, decay: float = 1.5, mix: float = 0.3, tone: float = 6000.0) -> np.ndarray:
    """Convolution with a decaying noise tail (different per channel = wide)."""
    n_ir = int(decay * SR)
    ir_env = np.exp(-6.9 * np.arange(n_ir) / n_ir)
    out_len = len(x) + n_ir
    y = np.zeros((out_len, 2))
    for c in range(2):
        ir = rng.standard_normal(n_ir) * ir_env
        ir = fft_filter(ir, lambda f: lowpass_gain(f, tone))
        ir /= np.sqrt(np.sum(ir ** 2)) + 1e-9
        size = 1 << int(np.ceil(np.log2(out_len)))
        wet = np.fft.irfft(np.fft.rfft(x[:, c], size) * np.fft.rfft(ir, size), size)[:out_len]
        y[:, c] = wet
    dry = np.zeros((out_len, 2))
    dry[:len(x)] = x
    peak_dry = np.abs(x).max() + 1e-9
    y *= peak_dry / (np.abs(y).max() + 1e-9)
    return dry * (1 - mix) + y * mix


def saturate(x: np.ndarray, drive: float = 2.0) -> np.ndarray:
    return np.tanh(x * drive) / np.tanh(drive)


def place(total: np.ndarray, part: np.ndarray, at: float) -> None:
    s = int(at * SR)
    e = min(len(total), s + len(part))
    if s < len(total):
        total[s:e] += part[:e - s]


def jitter(rng, value: float, amount: float = 0.06) -> float:
    return value * (1 + rng.uniform(-amount, amount))


def mtof(note: float) -> float:
    return 440.0 * 2 ** ((note - 69) / 12)


# ---------------------------------------------------------------- recipes

def whoosh(rng, dur=0.9, low=300.0, high=2500.0, width=1.0, peak=0.5, pan=0.7, sub=0.0, air=0.25):
    """Air passing by: a band of noise that rises in pitch and level to the
    pass (`peak`, a fraction of the length), then falls away; panned across."""
    dur = jitter(rng, dur)
    hit = dur * jitter(rng, peak, 0.05)

    def gain(t, f):
        u = np.clip(t / dur, 0, 1)
        pos = np.where(t < hit, (t / hit) ** 1.6, np.exp(-3.5 * (t - hit) / max(dur - hit, 1e-3)))
        center = low * (high / low) ** pos
        level = np.where(t < hit, (t / hit) ** 2.2, np.exp(-4.0 * (t - hit) / max(dur - hit, 1e-3)))
        return level * (band(f, center, width) + air * band(f, center * 3, 1.2) * pos) * (u < 1)

    x = shaped_noise(dur, gain, rng)
    tt = t_axis(dur)
    p = np.clip((tt - hit) / (dur * 0.5), -1, 1) * pan * rng.choice([-1, 1])
    x = x * np.stack([np.cos((p + 1) * np.pi / 4), np.sin((p + 1) * np.pi / 4)], axis=1) * np.sqrt(2)
    if sub:
        f = np.where(tt < hit, 55 + 30 * tt / hit, 85 * np.exp(-(tt - hit) * 3))
        e = np.where(tt < hit, (tt / hit) ** 3, np.exp(-5 * (tt - hit)))
        x += stereo(osc(f, dur) * e * sub)
    return Sound(x, hit)


def reverse_whoosh(rng, dur=1.2, low=200.0, high=4000.0):
    """A swell that sucks in and stops dead on the cut."""
    dur = jitter(rng, dur)

    def gain(t, f):
        u = np.clip(t / dur, 0, 1)
        center = low * (high / low) ** (u ** 1.5)
        return (u ** 3) * band(f, center, 1.3)

    x = shaped_noise(dur, gain, rng)
    x[-int(0.004 * SR):] *= np.linspace(1, 0, int(0.004 * SR))[:, None]
    return Sound(widen(x, rng), dur - 0.004)


def sweep(rng, dur=1.5, start=200.0, end=8000.0, width=0.6):
    """Filtered noise sweeping up (or down when end < start)."""
    dur = jitter(rng, dur)

    def gain(t, f):
        u = np.clip(t / dur, 0, 1)
        center = start * (end / start) ** u
        level = np.sin(np.pi * u) ** 0.7
        return level * band(f, center, width)

    x = shaped_noise(dur, gain, rng)
    return Sound(widen(x, rng), dur * (0.92 if end > start else 0.08))


def riser(rng, dur=4.0, base=48.0, span=24.0, noise=0.6, pulse=True):
    """Tension: a pitch climbing `span` semitones, noise opening up and a
    pulse speeding up, all ending on the hit (`dur`)."""
    dur = jitter(rng, dur, 0.02)
    tt = t_axis(dur)
    u = tt / dur
    pitch = mtof(base + span * u ** 1.3)
    tone = sum(osc(pitch * r, dur, "saw") * g for r, g in ((1, 0.6), (1.005, 0.4), (2.0, 0.25)))
    tone = stft_sweep_lowpass(tone, lambda t: 300 + 9000 * (t / dur) ** 2)

    def gain(t, f):
        uu = np.clip(t / dur, 0, 1)
        return (uu ** 2) * highpass_gain(f, 400 + 6000 * uu) * lowpass_gain(f, 2000 + 14000 * uu)

    nz = shaped_noise(dur, gain, rng)
    level = u ** 2.0
    mono = tone * level * 0.6
    if pulse:
        rate = 2 + 14 * u ** 2
        mono *= 0.65 + 0.35 * np.sin(2 * np.pi * np.cumsum(rate) / SR) ** 2
    x = stereo(mono) * np.sqrt(2) * 0.7 + nz * level[:, None] * noise
    x = widen(x, rng, 0.35)
    tail = int(0.01 * SR)
    x[-tail:] *= np.linspace(1, 0, tail)[:, None]
    return Sound(x, dur - 0.01)


def stft_sweep_lowpass(x: np.ndarray, cutoff_at: Callable[[float], float]) -> np.ndarray:
    """A low-pass filter whose cutoff moves over time (analysis–resynthesis)."""
    n = len(x)
    win = np.hanning(N_FFT)
    pad = np.concatenate([np.zeros(N_FFT // 2), x, np.zeros(N_FFT)])
    out = np.zeros(len(pad))
    norm = np.zeros(len(pad))
    freqs = np.fft.rfftfreq(N_FFT, 1 / SR)
    for s in range(0, n + N_FFT // 2, HOP):
        frame = pad[s:s + N_FFT]
        if len(frame) < N_FFT:
            break
        g = lowpass_gain(freqs, cutoff_at(s / SR), 0.5)
        y = np.fft.irfft(np.fft.rfft(frame * win) * g, N_FFT) * win
        out[s:s + N_FFT] += y
        norm[s:s + N_FFT] += win ** 2
    out = out / np.maximum(norm, 1e-3)
    return out[N_FFT // 2:N_FFT // 2 + n]


def downlifter(rng, dur=2.0, start=72.0, span=-30.0):
    """The release after a drop: pitch and brightness falling away."""
    dur = jitter(rng, dur)
    tt = t_axis(dur)
    u = tt / dur
    pitch = mtof(start + span * u ** 0.7)
    tone = osc(pitch, dur, "saw") * 0.5 + osc(pitch * 0.5, dur) * 0.5
    tone = stft_sweep_lowpass(tone, lambda t: 9000 * (1 - t / dur) ** 2 + 150)

    def gain(t, f):
        uu = np.clip(t / dur, 0, 1)
        return (1 - uu) ** 2 * band(f, 6000 * (1 - uu) + 300, 1.2)

    nz = shaped_noise(dur, gain, rng)
    e = env_exp(len(tt), dur * 1.1, 0.004)
    x = stereo(tone * e) * 0.8 + nz * 0.5 * e[:, None]
    return Sound(widen(x, rng, 0.4), 0.0)


def sub_drop(rng, dur=1.6, start=90.0, end=30.0):
    """The deep falling boom under a reveal (an 808-style drop)."""
    dur = jitter(rng, dur)
    tt = t_axis(dur)
    f = end + (start - end) * np.exp(-tt * jitter(rng, 4.0))
    e = env_exp(len(tt), dur, 0.003)
    mono = saturate(osc(f, dur) * e, 1.8)
    click = osc(1800, 0.01) * env_exp(int(0.01 * SR), 0.01, 0.0005) * 0.3
    place_mono = np.zeros(len(tt))
    place_mono[:len(click)] += click
    return Sound(stereo(mono + place_mono) * np.sqrt(2) * 0.7, 0.0)


def reverse_cymbal(rng, dur=2.0):
    """A bright swell (a cymbal played backwards) ending on the hit."""
    dur = jitter(rng, dur)

    def gain(t, f):
        u = np.clip(t / dur, 0, 1)
        return (u ** 4) * highpass_gain(f, 3000, 0.7) * (1 + 0.5 * band(f, 9000, 0.6))

    x = shaped_noise(dur, gain, rng)
    tail = int(0.006 * SR)
    x[-tail:] *= np.linspace(1, 0, tail)[:, None]
    return Sound(widen(x, rng, 0.2), dur - 0.006)


def impact(rng, weight=1.0, dur=2.5, body=55.0, noise=0.7, tail=1.8, brightness=3000.0):
    """A hit: a pitched thump falling in pitch, a burst of noise for the
    crack, saturation for weight, and a reverb tail."""
    dur = jitter(rng, dur)
    tt = t_axis(dur)
    f = body + body * 2.5 * np.exp(-tt * 30)
    thump = saturate(osc(f, dur) * env_exp(len(tt), 0.6 * weight + 0.2, 0.001), 1.5 + weight)

    def gain(t, ff):
        return np.exp(-t * 18 / weight) * lowpass_gain(ff, brightness) * highpass_gain(ff, 80)

    crack = shaped_noise(dur, gain, rng)
    x = stereo(thump) * np.sqrt(2) * 0.8 + crack * noise
    x = reverb(x, rng, decay=tail, mix=0.25 + 0.1 * weight, tone=2500 + brightness * 0.3)
    x = x[:int(dur * SR) + int(tail * SR * 0.6)]
    return Sound(x, 0.0)


def braam(rng, dur=3.0, root=36.0):
    """The deep brassy cinematic blast: a low cluster of saw waves whose
    filter opens and closes, with growl."""
    dur = jitter(rng, dur)
    tt = t_axis(dur)
    voices = [root, root + 0.08, root - 0.1, root + 12, root + 7.02, root + 19]
    mono = sum(osc(mtof(v) * (1 + 0.003 * np.sin(2 * np.pi * 0.3 * tt + i)), dur, "saw") / (1 + 0.4 * i)
               for i, v in enumerate(voices))
    mono = stft_sweep_lowpass(mono, lambda t: 150 + 2500 * np.exp(-((t - 0.25) ** 2) / 0.08))
    mono = saturate(mono * env_adsr(len(tt), 0.08, dur - 0.08, 1.2), 2.5)
    x = reverb(widen(stereo(mono), rng, 0.4), rng, decay=2.0, mix=0.3, tone=3000)
    return Sound(x, 0.08)


def blip(freq, dur=0.07, glide=0.0, shape="sine", decay=None, attack=0.001):
    """A short tone, optionally gliding by `glide` octaves."""
    tt = t_axis(dur)
    f = freq * 2 ** (glide * tt / dur)
    return osc(f, dur, shape) * env_exp(len(tt), decay or dur, attack)


def pop(rng, freq=600.0, dur=0.09):
    """A bubbly pop: a tone that jumps up in pitch very quickly."""
    f0 = jitter(rng, freq, 0.12)
    tt = t_axis(dur)
    f = f0 * (1 + 1.8 * (1 - np.exp(-tt * 90)))
    mono = osc(f, dur) * env_exp(len(tt), dur, 0.0015)
    return Sound(stereo(mono), 0.002)


def click(rng, bright=4000.0, dur=0.035, tone=None):
    """A crisp click: a tiny burst of filtered noise (and an optional body tone)."""
    def gain(t, f):
        return np.exp(-t * 220) * band(f, jitter(rng, bright, 0.15), 0.9)

    x = shaped_noise(dur, gain, rng)
    if tone:
        x += stereo(blip(tone, dur, decay=dur * 0.7)) * 0.4
    return Sound(x * np.array([1, 1]), 0.0)


def chord_blips(rng, notes=(72, 76, 79), spacing=0.09, note_dur=0.25, shape="sine", bell=False):
    """Notes one after another (success, error, notification)."""
    total = spacing * (len(notes) - 1) + note_dur + 0.4
    out = np.zeros(int(total * SR))
    for i, n in enumerate(notes):
        f = mtof(n)
        tone = blip(f, note_dur, shape=shape, decay=note_dur)
        if bell:
            tone += blip(f * 2.76, note_dur, decay=note_dur * 0.4) * 0.25 + blip(f * 5.4, note_dur, decay=note_dur * 0.2) * 0.1
        place(out, tone, i * spacing)
    x = reverb(stereo(out), rng, decay=0.6, mix=0.18, tone=7000)
    return Sound(x, 0.0)


def bell(rng, note=84.0, dur=2.5, inharm=(1, 2.0, 2.76, 4.07, 5.4), decay=2.0):
    """A bell or chime: inharmonic partials, the high ones dying first."""
    tt = t_axis(dur)
    f0 = mtof(note + rng.uniform(-0.15, 0.15))
    mono = sum(osc(f0 * r, dur, phase=rng.uniform(0, 6.28)) * env_exp(len(tt), decay / (1 + 0.6 * i), 0.002) / (1 + 0.5 * i)
               for i, r in enumerate(inharm))
    x = reverb(widen(stereo(mono), rng, 0.25), rng, decay=1.8, mix=0.3, tone=8000)
    return Sound(x, 0.0)


def shimmer(rng, dur=1.6, low=78.0, high=108.0, count=40, rising=False):
    """Sparkle: many tiny high bell tones scattered in time."""
    n = int(dur * SR)
    out = np.zeros((n + SR, 2))
    for _ in range(count):
        u = rng.uniform(0, 1) ** (0.6 if rising else 1.4)
        start = u * dur * 0.85
        note = rng.uniform(low, high) + (12 * u if rising else 0)
        tone = blip(mtof(min(note, 120)), 0.35, decay=0.3, attack=0.003)
        tone += blip(mtof(min(note, 120)) * 2.76, 0.35, decay=0.12) * 0.2
        place(out, stereo(tone * rng.uniform(0.3, 1.0), rng.uniform(-0.9, 0.9)), start)
    env = np.ones(len(out))
    if rising:
        env[:n] = np.linspace(0.3, 1, n)
    x = reverb(out * env[:, None], rng, decay=1.4, mix=0.35, tone=10000)
    return Sound(x, dur * (0.85 if rising else 0.05))


def glitch(rng, dur=0.45, pieces=9):
    """Digital stutter: short chopped bursts of buzz, noise and blips."""
    n = int(dur * SR)
    out = np.zeros((n, 2))
    t = 0.0
    while t < dur * 0.92:
        length = rng.uniform(0.012, 0.06)
        kind = rng.integers(0, 3)
        if kind == 0:
            seg = osc(rng.uniform(80, 900), length, "square") * 0.6
        elif kind == 1:
            seg = rng.standard_normal(int(length * SR)) * 0.5
            seg = np.round(seg * 4) / 4  # bit-crushed
        else:
            seg = blip(rng.uniform(1000, 5000), length, shape="square") * 0.5
        seg = seg[:int(length * SR)] * np.hanning(len(seg[:int(length * SR)])) ** 0.2
        place(out, stereo(seg, rng.uniform(-0.8, 0.8)), t)
        t += length + rng.uniform(0, 0.02)
    return Sound(out, 0.0)


def data_burst(rng, dur=1.4, rate=22.0, low=900.0, high=3600.0):
    """Computer working: fast random beeps."""
    n = int(dur * SR)
    out = np.zeros((n, 2))
    t = 0.0
    while t < dur - 0.05:
        f = rng.choice(np.linspace(low, high, 8))
        place(out, stereo(blip(f, 0.03, shape="square", decay=0.03) * 0.4, rng.uniform(-0.5, 0.5)), t)
        t += 1 / jitter(rng, rate, 0.4)
    out *= env_adsr(n, 0.05, dur - 0.05, 0.6)[:, None]
    return Sound(out, 0.0)


def power(rng, dur=1.2, up=True):
    """Power up (rising whine) or down (falling, slowing)."""
    dur = jitter(rng, dur)
    tt = t_axis(dur)
    u = tt / dur
    f = (60 + 1400 * u ** 1.5) if up else (1400 * (1 - u) ** 1.7 + 40)
    mono = osc(f, dur, "saw") * 0.5 + osc(f * 2.01, dur) * 0.3
    mono = stft_sweep_lowpass(mono, (lambda t: 400 + 7000 * t / dur) if up else (lambda t: 7000 * (1 - t / dur) + 300))
    e = env_adsr(len(tt), dur * (0.9 if up else 0.05), dur * (0.1 if up else 0.95), 1.0)
    x = widen(stereo(mono * e), rng, 0.3)
    return Sound(x, dur * 0.9 if up else 0.0)


def zap(rng, dur=0.5):
    """Electricity: crackling noise with a buzzing hum."""
    tt = t_axis(dur)

    def gain(t, f):
        flick = (rng.random(t.shape) > 0.35).astype(float)
        return flick * np.exp(-t * 4) * band(f, 3500, 1.4)

    nz = shaped_noise(dur, gain, rng)
    hum = osc(120, dur, "saw") * 0.3 * env_exp(len(tt), dur)
    x = nz + stereo(hum)
    return Sound(saturate(x, 1.6), 0.0)


def scanner(rng, dur=1.6, speed=3.0):
    """A scanning beam: a tone sweeping up and down with a soft buzz."""
    tt = t_axis(dur)
    f = 900 + 700 * np.sin(2 * np.pi * speed / 2 * tt - np.pi / 2)
    mono = osc(f, dur, "tri") * 0.5 * (0.7 + 0.3 * np.sin(2 * np.pi * 40 * tt))
    mono *= env_adsr(len(tt), 0.05, dur - 0.05, 0.5)
    return Sound(widen(stereo(mono, np.sin(2 * np.pi * speed / 2 * tt) * 0.6), rng), 0.05)


def hologram(rng, dur=1.8, root=72.0):
    """A shimmering digital pad, like a projected image appearing."""
    tt = t_axis(dur)
    mono = sum(osc(mtof(root + iv) * (1 + 0.004 * np.sin(2 * np.pi * (3 + i) * tt)), dur, "tri") / (1 + i)
               for i, iv in enumerate((0, 7, 12, 19)))
    mono *= 0.75 + 0.25 * np.sin(2 * np.pi * 9 * tt)
    mono *= env_adsr(len(tt), 0.35, dur - 0.35, 1.2)
    x = reverb(widen(stereo(mono), rng, 0.4), rng, decay=1.2, mix=0.3)
    return Sound(x, 0.35)


def drone(rng, dur=30.0, root=33.0, tense=False):
    """A dark, slowly moving drone that loops seamlessly: every component
    repeats a whole number of times in the loop length."""
    n = int(dur * SR)
    tt = np.arange(n) / SR
    ivs = (0, 0.1, 12, 19.02) if not tense else (0, 1, 6, 12.1, 13)
    out = np.zeros((n, 2))
    for i, iv in enumerate(ivs):
        f = round(mtof(root + iv) * dur) / dur  # whole cycles in the loop
        lfo_rate = (i + 1) / dur * 2  # whole cycles too
        amp = 0.6 + 0.4 * np.sin(2 * np.pi * lfo_rate * tt + rng.uniform(0, 6.28))
        tone = sum(np.sin(2 * np.pi * f * k * tt + rng.uniform(0, 6.28)) / k ** 1.5 for k in range(1, 7))
        out += stereo(tone * amp / (1 + 0.5 * i), np.sin(2 * np.pi / dur * tt + i))
    spec = np.fft.rfft(rng.standard_normal((n, 2)), axis=0)  # circular noise = seamless
    f_axis = np.fft.rfftfreq(n, 1 / SR)[:, None]
    air = np.fft.irfft(spec * band(f_axis, 400 if not tense else 900, 1.0), n=n, axis=0)
    out = out / (np.abs(out).max() + 1e-9) + air / (np.abs(air).max() + 1e-9) * 0.25
    out = fft_filter(out, lambda f: lowpass_gain(f, 1800 if not tense else 3000))
    return Sound(out, None, loop=True)


def heartbeat(rng, bpm=62.0, beats=4):
    """Lub-dub heartbeat, loopable."""
    period = 60 / bpm
    n = int(period * beats * SR)
    out = np.zeros(n)
    for b in range(beats):
        for at, gain_, f in ((0.0, 1.0, 55.0), (0.28, 0.7, 48.0)):
            tt = t_axis(0.25)
            thump = osc(f + 40 * np.exp(-tt * 25), 0.25) * env_exp(len(tt), 0.22, 0.004) * gain_
            place(out, thump, b * period + at + 0.003)
    out = fft_filter(out, lambda f: lowpass_gain(f, 180))
    return Sound(stereo(out), None, loop=True)


def clock_tick(rng, bpm=60.0, ticks=4):
    """Clock ticking (tick, tock), loopable."""
    period = 60 / bpm
    n = int(period * ticks * SR)
    out = np.zeros((n, 2))
    for i in range(ticks):
        f = 3200 if i % 2 == 0 else 2600
        snd = click(rng, f, 0.03, tone=f / 2).x
        place(out, snd, i * period + 0.002)
    return Sound(out, None, loop=True)


def boing(rng, dur=0.7, freq=180.0):
    """A cartoon spring."""
    tt = t_axis(dur)
    f = freq * (1 + 0.6 * np.sin(2 * np.pi * 14 * tt) * np.exp(-tt * 4)) * (1 + 0.8 * tt)
    mono = osc(f, dur, "tri") * env_exp(len(tt), dur, 0.002)
    return Sound(stereo(mono), 0.0)


def slide_whistle(rng, dur=0.9, up=True):
    tt = t_axis(dur)
    u = tt / dur
    f = (500 + 1300 * u ** 1.2) if up else (1800 - 1300 * u ** 1.2)
    mono = osc(f * (1 + 0.01 * np.sin(2 * np.pi * 6 * tt)), dur) * env_adsr(len(tt), 0.05, dur - 0.05, 0.4)
    mono += osc(f * 2, dur) * 0.08 * env_adsr(len(tt), 0.05, dur - 0.05, 0.4)
    return Sound(stereo(mono), dur * (0.95 if up else 0.05))


def text_blip(rng, freq=1400.0):
    """The tiny sound of one letter appearing in motion graphics."""
    f = jitter(rng, freq, 0.08)
    return Sound(stereo(blip(f, 0.035, shape="tri", decay=0.03, attack=0.0008)), 0.0)


def counter_roll(rng, dur=1.2, rate=24.0):
    """Numbers rolling: fast ticks that slow down at the end."""
    n = int(dur * SR)
    out = np.zeros((n, 2))
    t = 0.0
    while t < dur - 0.06:
        u = t / dur
        place(out, click(rng, 3000 + 1500 * (1 - u), 0.02, tone=1200).x * 0.6, t)
        t += 1 / (rate * (1 - 0.7 * u ** 2))
    return Sound(out, dur - 0.06)


# ---------------------------------------------------------------- finishing

# Each take after the first is the same sound performed again: a little
# faster or slower (pitch and length move together, like a real repeat) and
# a little brighter or darker. Take 1 is the sound as designed.
VARIATIONS = ((1.0, 0.0), (1.07, 3.0), (0.93, -3.0), (1.13, -2.0), (0.88, 2.0),
              (1.18, 1.0), (0.84, -1.0), (1.10, -4.0), (0.90, 4.0))  # spares, when a take still sounds the same


def resample(x: np.ndarray, speed: float) -> np.ndarray:
    """Play [n, c] samples `speed` times as fast (band-limited)."""
    pad = int(0.02 * SR)
    xp = np.pad(x, ((pad, pad), (0, 0)))
    m = max(2, int(round(len(xp) / speed)))
    X = np.fft.rfft(xp, axis=0)
    Y = np.zeros((m // 2 + 1, x.shape[1]), complex)
    k = min(len(X), len(Y))
    Y[:k] = X[:k]
    y = np.fft.irfft(Y, n=m, axis=0) * (m / len(xp))
    start = int(round(pad / speed))
    return y[start:start + max(1, int(round(len(x) / speed)))]


def tilt(x: np.ndarray, db: float) -> np.ndarray:
    """Brighter (+dB) or darker (-dB): a gentle shelf rising from 1 to 8 kHz."""
    return fft_filter(x, lambda f: 10 ** (db / 20 * np.clip(np.log2(np.maximum(f, 1.0) / 1000) / 3, 0, 1)))


def vary(snd: Sound, take: int) -> tuple[Sound, dict]:
    """The sound with variation number `take` (1 = unchanged). Loops are never varied."""
    speed, bright = VARIATIONS[(take - 1) % len(VARIATIONS)]
    if take == 1 or snd.loop:
        return snd, {}
    x = np.asarray(snd.x, float)
    x = x[:, None] if x.ndim == 1 else x
    y = tilt(resample(x, speed), bright)
    y = y[:, 0] if np.asarray(snd.x).ndim == 1 else y
    hit = None if snd.hit_at is None else snd.hit_at / speed
    return Sound(y, hit, snd.loop), {"speed": speed, "brightness_db": bright}


def finish(snd: Sound, out: Path, codec: str = "flac", mono: bool = False, fade_power: float = 2.0) -> dict:
    """Trim the start, fade the end (not loops), normalize to -1 dBFS, write
    48 kHz FLAC (or Ogg Vorbis for long loops). Returns duration and hit_at.
    The sound itself is left as it is."""
    x = np.array(snd.x, float)  # a copy: fading below must not change snd
    if x.ndim == 1:
        x = stereo(x) * np.sqrt(2)
    hit = snd.hit_at
    if not snd.loop:
        level = np.abs(x).max(axis=1)
        floor = level.max() * 10 ** (-55 / 20)
        audible = np.nonzero(level > floor)[0]
        start = max(0, (audible[0] if audible.size else 0) - int(0.001 * SR))
        end = (audible[-1] + 1) if audible.size else len(x)
        x = x[start:end]
        if hit is not None:
            hit = max(0.0, hit - start / SR)
        fade = min(len(x) // 4, int(0.012 * SR))
        if fade > 0:
            x[-fade:] *= np.linspace(1, 0, fade)[:, None] ** fade_power
    if mono:
        x = x.mean(axis=1, keepdims=True)
    x *= 10 ** (TARGET_PEAK_DB / 20) / (np.abs(x).max() + 1e-12)
    if hit is not None:
        hit = min(hit, len(x) / SR)
    out.parent.mkdir(parents=True, exist_ok=True)
    raw = out.with_suffix(".f32")
    x.astype(np.float32).tofile(raw)
    args = ["-c:a", "flac", "-sample_fmt", "s16", "-compression_level", "12"] if codec == "flac" \
        else ["-c:a", "libvorbis", "-q:a", "6"]
    try:
        res = subprocess.run(
            [audio.ffmpeg(), "-nostdin", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", str(x.shape[1]),
             "-i", str(raw), *args, str(out)], capture_output=True, timeout=600)
    finally:
        raw.unlink(missing_ok=True)
    if res.returncode != 0:
        raise audio.AudioError(f"Could not write {out.name}: {res.stderr.decode('utf-8', 'replace').strip()}")
    return {"duration": round(len(x) / SR, 3), "hit_at": None if hit is None else round(float(hit), 3)}


RECIPES: dict[str, Callable] = {
    "whoosh": whoosh, "reverse_whoosh": reverse_whoosh, "sweep": sweep, "riser": riser,
    "downlifter": downlifter, "sub_drop": sub_drop, "reverse_cymbal": reverse_cymbal, "impact": impact,
    "braam": braam, "pop": pop, "click": click, "chord_blips": chord_blips, "bell": bell, "shimmer": shimmer,
    "glitch": glitch, "data_burst": data_burst, "power": power, "zap": zap, "scanner": scanner,
    "hologram": hologram, "drone": drone, "heartbeat": heartbeat, "clock_tick": clock_tick, "boing": boing,
    "slide_whistle": slide_whistle, "text_blip": text_blip, "counter_roll": counter_roll,
}


def make(recipe: str, seed: int, **params) -> Sound:
    return RECIPES[recipe](np.random.default_rng(seed), **params)
