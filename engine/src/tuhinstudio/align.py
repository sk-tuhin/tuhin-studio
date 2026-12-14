"""`tuhin align`: turn each act's voiceover into words, sentences and pauses
with exact timing, plus `script.md` for the whole video.

Per act:
1. Whisper (faster-whisper) transcribes the audio with word timestamps.
   Its untouched output is cached in `timing/raw/<act>.json`, keyed by the
   audio fingerprint and the model, so it runs again only when needed.
2. Timing fix. Whisper glues words together across pauses: the word after a
   pause starts inside the silence. Silero VAD (bundled with faster-whisper)
   finds where speech really is, refined to 10 ms by audio level. Each word
   belongs to the stretch of speech its end falls in; the first word of a
   stretch starts where speech starts, the last one ends where it stops.
   Words inside a phrase keep Whisper's own times (tested: mostly within
   0.1 s; see docs/design/sk-new.md).
3. Corrections from `corrections.yaml` (misheard words, fixed by Claude from
   context) are applied; the original stays as `heard`.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
import warnings
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable

import numpy as np
import yaml

from . import __version__, audio
from .config import load_config
from .workspace import VOCABULARY_FILE, VOCABULARY_HEADER

DEFAULT_MODEL = "large-v3-turbo"
RAW_SCHEMA_VERSION = 1
TIMING_SCHEMA_VERSION = 1
LOW_CONFIDENCE = 0.6
CORRECTIONS_FILE = "corrections.yaml"

# Whisper settings (tested on real narration, 2026-12-13).
WHISPER_SETTINGS = {
    "word_timestamps": True,
    "vad_filter": True,  # skip long silences (no invented text in them)
    "condition_on_previous_text": False,  # no repeated or carried-over text
    "beam_size": 5,
    "temperature": 0.0,
}

# Timing fix settings (tested 2026-12-14).
VAD = {"threshold": 0.5, "min_speech_duration_ms": 100, "min_silence_duration_ms": 150, "speech_pad_ms": 0}
FRAME_S = 0.01
EDGE_DB_ABOVE_NOISE = 12.0  # speech = 12 dB above the room noise
EDGE_SEARCH_S = 0.1  # look this far beyond a VAD edge for the exact one
END_PLACE_S = 0.05  # a word belongs to the stretch where (end - this) falls
MIN_WORD_S = 0.05

Progress = Callable[[str], None]


class AlignError(RuntimeError):
    """Something the user has to fix; the message says what."""


# ---------------------------------------------------------------- Whisper

def _quiet_hub() -> None:
    os.environ.setdefault("HF_HUB_VERBOSITY", "error")
    warnings.filterwarnings("ignore", message=".*unauthenticated requests.*")
    for name in ("httpx", "httpx2", "httpcore", "huggingface_hub", "faster_whisper"):
        logging.getLogger(name).setLevel(logging.ERROR)


def load_model(name: str):
    _quiet_hub()
    from faster_whisper import WhisperModel

    return WhisperModel(name, device="cpu", compute_type="int8")


def transcribe(model, samples: np.ndarray, language: str | None, hotwords: str | None,
               progress: Progress | None = None) -> dict[str, Any]:
    """Whisper's words (text, start, end, conf) for 16 kHz mono samples."""
    segments, info = model.transcribe(samples, language=language, hotwords=hotwords or None, **WHISPER_SETTINGS)
    total = len(samples) / audio.WHISPER_RATE
    words, last = [], -1
    for seg in segments:
        for w in seg.words or []:
            text = w.word.strip()
            if text:
                words.append({"text": text, "start": round(w.start, 3), "end": round(w.end, 3),
                              "conf": round(w.probability, 3)})
        pct = int(min(seg.end / total, 1.0) * 100) if total else 100
        if progress and pct // 10 > last:
            last = pct // 10
            progress(f"{pct}%")
    return {"language": info.language, "language_probability": round(info.language_probability, 3), "words": words}


# ---------------------------------------------------------------- repair

# Whisper sometimes (1) skips a few seconds of speech, or (2) writes a long
# passage with no punctuation at all. Both were seen on real narration and
# both are fixed by transcribing just that spot again, in short pieces cut at
# pauses (a whole long passage at once can invent text at its end).
REPAIR_VERSION = 1
SKIPPED_SPEECH_S = 0.7  # this much speech with no words in it is a skip
NO_PUNCTUATION_RUN = 20  # this many words in a row without any punctuation
PIECE_MAX_S = 12.0
CLIP_PAD_S = 0.3
_PUNCT = re.compile(r"[.,!?;:…]")
_END = re.compile(r"[.!?…][\"')\]]*$")


def _norm(text: str) -> str:
    return re.sub(r"[^\w']", "", text.lower())


def _speech_in(a: float, b: float, stretches: list[tuple[float, float]]) -> float:
    return sum(max(0.0, min(b, s1) - max(a, s0)) for s0, s1 in stretches)


def _pieces(a: float, b: float, stretches: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Cut [a, b] into pieces of at most PIECE_MAX_S, at pauses between stretches."""
    inside = [(max(a, s0), min(b, s1)) for s0, s1 in stretches if s1 > a and s0 < b]
    if not inside:
        return [(a, b)]
    pieces, cur = [], [inside[0]]
    for s in inside[1:]:
        if s[1] - cur[0][0] > PIECE_MAX_S:
            pieces.append((cur[0][0], cur[-1][1]))
            cur = [s]
        else:
            cur.append(s)
    pieces.append((cur[0][0], cur[-1][1]))
    return pieces


def _clip_words(model, samples: np.ndarray, a: float, b: float, language: str | None) -> list[dict[str, Any]]:
    """Transcribe samples[a:b] on its own; times on the act's timeline."""
    rate = audio.WHISPER_RATE
    a, b = max(0.0, a), min(len(samples) / rate, b)
    pad = np.zeros(int(CLIP_PAD_S * rate), np.float32)
    out = transcribe(model, np.concatenate([pad, samples[int(a * rate): int(b * rate)], pad]), language, None)
    words = []
    for w in out["words"]:
        start = min(max(a, w["start"] - CLIP_PAD_S + a), b)
        end = min(max(start, w["end"] - CLIP_PAD_S + a), b)
        words.append(dict(w, start=round(start, 3), end=round(end, 3)))
    return words


def find_skips(words: list[dict[str, Any]], stretches: list[tuple[float, float]], duration: float
               ) -> list[tuple[int, float, float]]:
    """(insert index, start, end) of speech that has no words."""
    edges = [(0, 0.0, words[0]["start"] if words else duration)]
    edges += [(i + 1, w1["end"], w2["start"]) for i, (w1, w2) in enumerate(zip(words, words[1:]))]
    if words:
        edges.append((len(words), words[-1]["end"], duration))
    return [(i, a, b) for i, a, b in edges if b - a >= SKIPPED_SPEECH_S and _speech_in(a, b, stretches) >= SKIPPED_SPEECH_S]


def find_unpunctuated(words: list[dict[str, Any]]) -> list[tuple[int, int]]:
    """(first, last) word index of each sentence holding a long run without punctuation."""
    regions, run = [], 0
    for i, w in enumerate(words + [{"text": "."}]):
        if _PUNCT.search(w["text"]):
            if run >= NO_PUNCTUATION_RUN:
                first = i - run
                while first > 0 and not _END.search(words[first - 1]["text"]):
                    first -= 1
                last = min(i, len(words) - 1)
                while last < len(words) - 1 and not _END.search(words[last]["text"]):
                    last += 1
                if not regions or first > regions[-1][1]:
                    regions.append((first, last))
            run = 0
        else:
            run += 1
    return regions


def repair(model, samples: np.ndarray, words: list[dict[str, Any]], stretches: list[tuple[float, float]],
           language: str | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Fix skipped speech and unpunctuated passages. Returns (words, repairs made)."""
    duration = len(samples) / audio.WHISPER_RATE
    words = [dict(w) for w in words]
    repairs: list[dict[str, Any]] = []

    for i, a, b in reversed(find_skips(words, stretches, duration)):
        found = []
        for p0, p1 in _pieces(a, b, stretches):
            found += [w for w in _clip_words(model, samples, p0 - 0.2, p1 + 0.2, language)
                      if a + 0.02 < (w["start"] + w["end"]) / 2 < b - 0.02]
        if found and i > 0 and _norm(found[0]["text"]) == _norm(words[i - 1]["text"]):
            found = found[1:]
        if found and i < len(words) and _norm(found[-1]["text"]) == _norm(words[i]["text"]):
            found = found[:-1]
        if found:
            words[i:i] = found
            repairs.append({"kind": "skipped_speech", "start": round(a, 2), "end": round(b, 2),
                            "before": "", "after": " ".join(w["text"] for w in found)})

    for first, last in reversed(find_unpunctuated(words)):
        lo, hi = words[first]["start"], words[last]["end"]
        a, b = lo, hi
        for s0, s1 in stretches:  # widen to whole stretches so no word is cut in half
            if s0 <= a <= s1:
                a = s0
            if s0 <= b <= s1:
                b = s1
        new = []
        for p0, p1 in _pieces(a, b, stretches):
            # keep only words of this passage, not neighbours heard again in the widened edges
            new += [w for w in _clip_words(model, samples, p0, p1, language)
                    if lo - 0.1 <= (w["start"] + w["end"]) / 2 <= hi + 0.1]
        if sum(bool(_END.search(w["text"])) for w in new) > sum(bool(_END.search(w["text"])) for w in words[first:last + 1]):
            before = " ".join(w["text"] for w in words[first:last + 1])
            words[first:last + 1] = new
            repairs.append({"kind": "no_punctuation", "start": round(lo, 2), "end": round(hi, 2),
                            "before": before, "after": " ".join(w["text"] for w in new)})
    repairs.sort(key=lambda r: r["start"])
    return words, repairs


# ---------------------------------------------------------------- timing fix

def _level_db(samples: np.ndarray) -> np.ndarray:
    hop = int(audio.WHISPER_RATE * FRAME_S)
    n = len(samples) // hop
    frames = samples[: n * hop].reshape(n, hop)
    return 20 * np.log10(np.sqrt((frames ** 2).mean(axis=1)) + 1e-9)


def speech_stretches(samples: np.ndarray) -> list[tuple[float, float]]:
    """Where speech really is: Silero VAD (32 ms steps), edges refined to 10 ms."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    rate = audio.WHISPER_RATE
    segs = [(s["start"] / rate, s["end"] / rate) for s in get_speech_timestamps(samples, VadOptions(**VAD))]
    if not segs:
        return []
    db = _level_db(samples)
    if not len(db):
        return segs
    thr = np.percentile(db, 10) + EDGE_DB_ABOVE_NOISE
    reach = int(EDGE_SEARCH_S / FRAME_S)
    last = len(db) - 1

    def start_edge(t: float) -> float:
        j = max(0, int(round(t / FRAME_S)) - reach)
        while j < last and db[j] < thr:
            j += 1
        return j * FRAME_S

    def end_edge(t: float) -> float:
        j = min(last, int(round(t / FRAME_S)) + reach)
        while j > 0 and db[j] < thr:
            j -= 1
        return (j + 1) * FRAME_S

    out = []
    for a, b in segs:
        s, e = start_edge(a), end_edge(b)
        if e - s < MIN_WORD_S:  # refinement found nothing loud: keep VAD's own edges
            s, e = a, b
        if out and s < out[-1][1]:  # refined edges must not overlap the previous stretch
            s = out[-1][1]
        out.append((round(s, 3), round(e, 3)))
    return out


def place_words(words: list[dict[str, Any]], stretches: list[tuple[float, float]]) -> list[dict[str, Any]]:
    """Fix word times at pauses. Returns new word dicts with a `stretch` index."""
    if not stretches:
        return [dict(w, stretch=0) for w in words]
    out = []
    for w in words:
        t = w["end"] - END_PLACE_S
        k = min(range(len(stretches)), key=lambda i: 0 if stretches[i][0] <= t <= stretches[i][1]
                else min(abs(t - stretches[i][0]), abs(t - stretches[i][1])))
        out.append(dict(w, stretch=k))
    # keep stretch order monotonic (a word never jumps back before the previous one)
    for i in range(1, len(out)):
        if out[i]["stretch"] < out[i - 1]["stretch"]:
            out[i]["stretch"] = out[i - 1]["stretch"]

    for k in sorted({w["stretch"] for w in out}):
        group = [w for w in out if w["stretch"] == k]
        a, b = stretches[k]
        group[0]["start"] = a
        group[-1]["end"] = b
        for w in group:
            w["start"] = min(max(w["start"], a), b - MIN_WORD_S)
            w["end"] = max(min(w["end"], b), w["start"] + MIN_WORD_S)
        for prev, cur in zip(group, group[1:]):
            if cur["start"] < prev["start"] + MIN_WORD_S:
                cur["start"] = min(prev["start"] + MIN_WORD_S, b - MIN_WORD_S)
            if prev["end"] > cur["start"]:
                prev["end"] = max(cur["start"], prev["start"] + MIN_WORD_S)
    for w in out:
        w["start"], w["end"] = round(w["start"], 3), round(w["end"], 3)
    return out


# ---------------------------------------------------------------- corrections

def load_corrections(video: Path) -> dict[str, Any]:
    path = video / CORRECTIONS_FILE
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise AlignError(f"{path} must contain a mapping of act ids.")
    return data


LOCATE_WINDOW = 15  # how far from the given word number `heard` is searched for
LOCATE_MAX_WORDS = 8


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def locate(words: list[dict[str, Any]], anchor: int, heard: str) -> list[int] | None:
    """Word numbers whose text is `heard`, nearest to `anchor`.

    Word numbers are counted by eye from the review sheet, so they can be a few
    off; `heard` (copied from the sheet) is what decides. Spaces are ignored, so
    "U.S." matches Whisper's pieces "U" ".S.".
    """
    target = _squash(heard)
    if not target:
        return None
    for d in range(LOCATE_WINDOW + 1):
        for start in ([anchor] if d == 0 else [anchor - d, anchor + d]):
            if not 0 <= start < len(words):
                continue
            text = ""
            for end in range(start, min(start + LOCATE_MAX_WORDS, len(words))):
                text += _squash(words[end]["text"])
                if text == target:
                    return list(range(start, end + 1))
                if len(text) >= len(target):
                    break
    return None


def apply_corrections(words: list[dict[str, Any]], entry: dict[str, Any] | None, sha: str
                      ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool, list[dict[str, Any]]]:
    """Apply one act's corrections to raw words (by raw word number).

    Each item: `word: 41` (or `words: [41, 42]`), `heard`, `text` (empty text
    removes the words). With `heard`, the words are found near that number
    (see `locate`); several words are merged into one. Returns
    (words, applied, stale, unmatched): stale when the corrections were made
    for different audio (nothing applied); unmatched lists items whose
    `heard` was not found or that overlap another item.
    """
    if not entry:
        return [dict(w) for w in words], [], False, []
    if entry.get("sha256") and entry["sha256"] != sha:
        return [dict(w) for w in words], [], True, []
    fixes: dict[int, dict[str, Any]] = {}
    skip: set[int] = set()
    applied: list[dict[str, Any]] = []
    unmatched: list[dict[str, Any]] = []
    for item in entry.get("words") or []:
        if not isinstance(item, dict):
            continue
        given = item.get("words") or [item.get("word")]
        try:
            idx = sorted(int(i) for i in given if i is not None)
        except (TypeError, ValueError):
            idx = []
        heard_given = str(item.get("heard") or "").strip()
        if heard_given and idx:
            idx = locate(words, idx[0], heard_given) or []
        if (not idx or idx[-1] >= len(words) or idx != list(range(idx[0], idx[-1] + 1))
                or any(i in fixes or i in skip for i in idx)):
            unmatched.append(dict(item))
            continue
        heard = join_words([words[i]["text"] for i in idx])
        fixes[idx[0]] = {"text": str(item.get("text") or "").strip(), "last": idx[-1], "heard": heard}
        skip.update(idx[1:])
        applied.append({"words": idx, "heard": heard, "text": fixes[idx[0]]["text"]})
    out = []
    for i, w in enumerate(words):
        if i in skip:
            continue
        if i in fixes:
            f = fixes[i]
            if not f["text"]:
                continue
            new = dict(w, text=f["text"], end=words[f["last"]]["end"], heard=f["heard"])
            new["conf"] = round(min(words[j]["conf"] for j in range(i, f["last"] + 1)), 3)
            out.append(new)
        else:
            out.append(dict(w))
    return out, applied, False, unmatched


def _letters(text: str) -> str:
    return re.sub(r"[\W_]", "", text).lower()


def learned_terms(applied: list[dict[str, Any]]) -> list[str]:
    """Corrected words worth teaching Whisper: names and terms (a capital or a
    digit), not punctuation or case fixes, not removed words."""
    out = []
    for a in applied:
        term = a["text"].strip(" \t.,!?;:…\"'()[]")
        if (term and _letters(term) != _letters(a["heard"])
                and any(c.isupper() or c.isdigit() for c in term)):
            out.append(term)
    return out


def read_vocabulary(workspace: Path | None) -> list[str]:
    if not workspace:
        return []
    path = workspace / VOCABULARY_FILE
    if not path.is_file():
        return []
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


def add_to_vocabulary(workspace: Path | None, terms: list[str]) -> list[str]:
    """Add corrected words to the workspace list so the next video gets them right."""
    if not workspace or not terms:
        return []
    known = {t.lower() for t in read_vocabulary(workspace)}
    new = []
    for t in terms:
        t = t.strip()
        if t and re.search(r"[^\W\d_]", t) and t.lower() not in known:
            known.add(t.lower())
            new.append(t)
    if new:
        path = workspace / VOCABULARY_FILE
        existing = path.read_text(encoding="utf-8") if path.is_file() else VOCABULARY_HEADER
        if existing and not existing.endswith("\n"):
            existing += "\n"
        path.write_text(existing + "\n".join(new) + "\n", encoding="utf-8")
    return new


# ---------------------------------------------------------------- outputs

_NO_SPACE_BEFORE = re.compile(r"^(-\w|[.,!?;:%…')\]])")  # Whisper pieces like "-in", ".S.", "%"


def join_words(texts: list[str]) -> str:
    """Words to text: "built" "-in" → "built-in", "U" ".S." → "U.S."."""
    out = ""
    for t in texts:
        if not out:
            out = t
        elif _NO_SPACE_BEFORE.match(t) or out.endswith("("):
            out += t
        else:
            out += " " + t
    return out


def ends_sentence(word: str, next_word: str | None) -> bool:
    """A sentence ends at . ! ? only where the next word starts a new one (capital,
    number or nothing), so "U.S. dollars" stays one sentence."""
    if not _END.search(word):
        return False
    if next_word is None:
        return True
    first = next_word.lstrip("\"'(¿¡")[:1]
    return not first or first.isupper() or first.isdigit() or first in "$€£"


def build_timing(act_id: str, words: list[dict[str, Any]]) -> dict[str, Any]:
    """Words with ids, sentences and pauses for one act."""
    out_words = []
    for i, w in enumerate(words):
        item = {"id": f"{act_id}.w{i}", "text": w["text"], "start": w["start"], "end": w["end"], "conf": w["conf"]}
        if "heard" in w:
            item["heard"] = w["heard"]
        out_words.append(item)

    sentences, current = [], []
    for i, w in enumerate(out_words):
        current.append(w)
        if ends_sentence(w["text"], out_words[i + 1]["text"] if i + 1 < len(out_words) else None):
            sentences.append(current)
            current = []
    if current:
        sentences.append(current)
    out_sentences = [{
        "id": f"{act_id}.s{i}",
        "text": join_words([w["text"] for w in s]),
        "start": s[0]["start"],
        "end": s[-1]["end"],
        "words": [s[0]["id"], s[-1]["id"]],
    } for i, s in enumerate(sentences)]

    pauses = []
    for prev, cur, a, b in zip(words, words[1:], out_words, out_words[1:]):
        if cur.get("stretch") != prev.get("stretch") and b["start"] > a["end"]:
            pauses.append({"after": a["id"], "start": a["end"], "end": b["start"],
                           "length": round(b["start"] - a["end"], 3)})
    return {"words": out_words, "sentences": out_sentences, "pauses": pauses}


def clock(seconds: float, tenths: bool = True) -> str:
    """0:23.4 (script.md) or 0:23."""
    # Round first, so 59.96 s shows as 1:00.0, not 0:60.0.
    seconds = round(max(0.0, seconds), 1) if tenths else float(int(max(0.0, seconds)))
    m, s = divmod(seconds, 60)
    return f"{int(m)}:{s:04.1f}" if tenths else f"{int(m)}:{int(s):02d}"


def write_srt(path: Path, sentences: list[dict[str, Any]], words: list[dict[str, Any]],
              max_chars: int = 84, max_seconds: float = 7.0) -> None:
    """Captions: one per sentence, split at word boundaries when long."""
    import srt
    from datetime import timedelta

    by_id = {w["id"]: i for i, w in enumerate(words)}
    subs = []
    for s in sentences:
        chunk: list[dict[str, Any]] = []
        for w in words[by_id[s["words"][0]]: by_id[s["words"][1]] + 1]:
            text = join_words([x["text"] for x in chunk + [w]])
            if chunk and (len(text) > max_chars or w["end"] - chunk[0]["start"] > max_seconds):
                subs.append((chunk[0]["start"], chunk[-1]["end"], join_words([x["text"] for x in chunk])))
                chunk = []
            chunk.append(w)
        if chunk:
            subs.append((chunk[0]["start"], chunk[-1]["end"], join_words([x["text"] for x in chunk])))
    items = [srt.Subtitle(i + 1, timedelta(seconds=a), timedelta(seconds=b), text)
             for i, (a, b, text) in enumerate(subs)]
    path.write_text(srt.compose(items), encoding="utf-8")


def write_script(video: Path, title: str, acts_timing: list[tuple[str, float, dict[str, Any]]]) -> None:
    total = sum(d for _, d, _ in acts_timing)
    lines = [
        f"# {title}",
        "",
        f"Total {clock(total, False)} · {len(acts_timing)} act{'s' if len(acts_timing) != 1 else ''}",
        "",
        "<!-- Made by `tuhin align` from the voiceover; do not edit by hand (fix words in corrections.yaml). -->",
        "<!-- [id · time]: time from the start of that act's audio. -->",
    ]
    for act_id, duration, timing in acts_timing:
        lines += ["", f"## {act_id} · {clock(duration, False)}", ""]
        for s in timing["sentences"]:
            lines.append(f"[{s['id']} · {clock(s['start'])}] {s['text']}")
    (video / "script.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _atomic_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)


# ---------------------------------------------------------------- the command

@dataclass
class ActResult:
    id: str
    duration: float
    words: int
    sentences: int
    pauses: int
    whisper_ran: bool
    seconds: float
    low_confidence: list[dict[str, Any]] = field(default_factory=list)
    corrections: list[dict[str, Any]] = field(default_factory=list)
    corrections_stale: bool = False
    repairs: list[dict[str, Any]] = field(default_factory=list)  # spots Whisper got wrong, fixed automatically
    corrections_unmatched: list[dict[str, Any]] = field(default_factory=list)  # `heard` not found: not applied


@dataclass
class AlignResult:
    video: Path
    title: str
    model: str
    language: str | None
    acts: list[ActResult]
    vocabulary_added: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        from dataclasses import asdict

        return {"video": str(self.video), "title": self.title, "model": self.model, "language": self.language,
                "script": str(self.video / "script.md"), "acts": [asdict(a) for a in self.acts],
                "vocabulary_added": self.vocabulary_added}


def configured_model() -> str:
    return (load_config().get("render") or {}).get("whisper_model") or DEFAULT_MODEL


def align_video(video: Path, workspace: Path | None = None, model_name: str | None = None,
                force: bool = False, progress: Progress | None = None) -> AlignResult:
    from .video import VIDEO_FILE, LOCK_FILE, _write_yaml

    say = progress or (lambda _m: None)
    data = yaml.safe_load((video / VIDEO_FILE).read_text(encoding="utf-8")) or {}
    acts = data.get("acts") or []
    if not acts:
        raise AlignError(f"{video / VIDEO_FILE} has no acts. Run `tuhin new` first.")
    model_name = model_name or configured_model()
    hotwords = " ".join(read_vocabulary(workspace)) or None
    corrections = load_corrections(video)
    language = data.get("language")

    model = None
    results: list[ActResult] = []
    timings: list[tuple[str, float, dict[str, Any]]] = []
    corrected_terms: list[str] = []
    for act in acts:
        t0 = time.perf_counter()
        act_id, file = act["id"], video / act["file"]
        if not file.is_file():
            raise AlignError(f"The voiceover for '{act_id}' is missing ({file}). Run `tuhin new` again.")
        sha = audio.sha256(file)
        if sha != act.get("sha256"):
            raise AlignError(f"The voiceover copy for '{act_id}' was changed. Run `tuhin new` again to refresh it.")
        samples = audio.decode(file)
        duration = round(len(samples) / audio.WHISPER_RATE, 3)

        raw_path = video / "timing" / "raw" / f"{act_id}.json"
        raw = None
        if raw_path.is_file() and not force:
            try:
                cached = json.loads(raw_path.read_text(encoding="utf-8"))
                if cached.get("sha256") == sha and cached.get("model") == model_name:
                    raw = cached
            except ValueError:
                raw = None
        whisper_ran = raw is None
        if raw is None:
            if model is None:
                say(f"Loading Whisper ({model_name})…")
                model = load_model(model_name)
            say(f"{act_id}: transcribing {clock(duration, False)} of audio…")
            out = transcribe(model, samples, language, hotwords, lambda p: say(f"{act_id}: {p}"))
            raw = {"schema_version": RAW_SCHEMA_VERSION, "act": act_id, "sha256": sha, "model": model_name,
                   "settings": WHISPER_SETTINGS, "hotwords": hotwords, "engine": __version__,
                   "created": datetime.now().isoformat(timespec="seconds"), **out}
            _atomic_json(raw_path, raw)
        language = language or raw.get("language")
        stretches = speech_stretches(samples)

        # Repair (also for a transcript saved before the repair existed; Whisper is
        # then run only on the few spots that need it, not on the whole act).
        if raw.get("repair_version") != REPAIR_VERSION:
            needs = find_skips(raw["words"], stretches, duration) or find_unpunctuated(raw["words"])
            repairs: list[dict[str, Any]] = []
            words_fixed = raw["words"]
            if needs:
                if model is None:
                    say(f"Loading Whisper ({model_name})…")
                    model = load_model(model_name)
                say(f"{act_id}: re-checking unclear spots…")
                words_fixed, repairs = repair(model, samples, raw["words"], stretches, raw.get("language"))
            raw = dict(raw, words=words_fixed, repairs=repairs, repair_version=REPAIR_VERSION)
            _atomic_json(raw_path, raw)
            repaired_now = bool(repairs)
        else:
            repaired_now = False

        # Corrections point at word numbers; if a repair just renumbered the words,
        # older corrections no longer fit and are flagged instead of misapplied.
        entry = corrections.get(act_id)
        if repaired_now and entry:
            entry = dict(entry, sha256="(made before repair)")
        words, applied, stale, unmatched = apply_corrections(raw["words"], entry, sha)
        corrected_terms += learned_terms(applied)
        placed = place_words(words, stretches)
        timing = build_timing(act_id, placed)
        doc = {
            "schema_version": TIMING_SCHEMA_VERSION,
            "act": act_id,
            "audio": {"file": act["file"], "sha256": sha, "duration": duration},
            "whisper": {"model": model_name, "language": raw.get("language")},
            **timing,
        }
        _atomic_json(video / "timing" / f"{act_id}.json", doc)
        write_srt(video / "timing" / f"{act_id}.srt", timing["sentences"], timing["words"])
        timings.append((act_id, duration, timing))
        results.append(ActResult(
            act_id, duration, len(timing["words"]), len(timing["sentences"]), len(timing["pauses"]),
            whisper_ran, round(time.perf_counter() - t0, 1),
            [{"id": w["id"], "text": w["text"], "conf": w["conf"]} for w in timing["words"] if w["conf"] < LOW_CONFIDENCE],
            applied, stale, raw.get("repairs") or [], unmatched,
        ))
        say(f"{act_id}: done")

    write_script(video, data.get("title", video.name), timings)
    added = add_to_vocabulary(workspace, corrected_terms)

    data["language"] = language
    if data.get("status") in (None, "new"):
        data["status"] = "aligned"
    _write_yaml(video / VIDEO_FILE, data)
    if any(r.whisper_ran or r.corrections for r in results):
        ran = [r.id for r in results if r.whisper_ran]
        fixed = sum(len(r.corrections) for r in results)
        parts = []
        if ran:
            parts.append(f"transcribed {', '.join(ran)} with {model_name}")
        if fixed:
            parts.append(f"{fixed} correction{'s' if fixed != 1 else ''} applied")
        with open(video / "CHANGELOG.md", "a", encoding="utf-8") as f:
            f.write(f"\n## {date.today().isoformat()}\n- Script and timing: {'; '.join(parts)}.\n")
    lock = video / LOCK_FILE
    try:
        info = json.loads(lock.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        info = {"schema_version": 1}
    info.update({"engine": __version__, "whisper_model": model_name,
                 "updated": datetime.now().isoformat(timespec="seconds")})
    lock.write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    return AlignResult(video, data.get("title", video.name), model_name, language, results, added)


# ---------------------------------------------------------------- review sheet

SHEET_LINE_WORDS = 12  # short lines, so a word's number is easy to count


def review_sheet(video: Path, only: str | None = None) -> dict[str, Any]:
    """What Claude reads to check the script for misheard words.

    Built from the saved transcripts (before corrections), because
    corrections.yaml refers to these word numbers. Each line starts with the
    number of its first word; unsure words are listed with their numbers.
    """
    from .video import VIDEO_FILE

    data = yaml.safe_load((video / VIDEO_FILE).read_text(encoding="utf-8")) or {}
    corrections = load_corrections(video)
    acts_out = []
    for act in data.get("acts") or []:
        act_id = act["id"]
        if only and act_id != only:
            continue
        raw_path = video / "timing" / "raw" / f"{act_id}.json"
        if not raw_path.is_file():
            raise AlignError(f"'{act_id}' has no transcript yet. Run `tuhin align` first.")
        raw = json.loads(raw_path.read_text(encoding="utf-8"))
        if raw.get("sha256") != act.get("sha256") or raw.get("repair_version") != REPAIR_VERSION:
            raise AlignError(f"The transcript of '{act_id}' is out of date. Run `tuhin align` first.")
        words = raw["words"]
        lines, current = [], []
        for i, w in enumerate(words):
            current.append(i)
            nxt = words[i + 1]["text"] if i + 1 < len(words) else None
            if ends_sentence(w["text"], nxt) or len(current) == SHEET_LINE_WORDS or nxt is None:
                lines.append({"first": current[0], "start": words[current[0]]["start"],
                              "text": join_words([words[j]["text"] for j in current]),
                              "sentence_start": not lines or ends_sentence(
                                  words[current[0] - 1]["text"], words[current[0]]["text"])})
                current = []
        acts_out.append({
            "id": act_id,
            "sha256": act["sha256"],
            "words": len(words),
            "lines": lines,
            "unsure": [{"word": i, "text": w["text"], "conf": w["conf"], "start": w["start"]}
                       for i, w in enumerate(words) if w["conf"] < LOW_CONFIDENCE],
            "reviewed": bool(corrections.get(act_id)) and (corrections[act_id] or {}).get("sha256") == act["sha256"],
        })
    if only and not acts_out:
        raise AlignError(f"This video has no act '{only}'.")
    return {"video": str(video), "title": data.get("title", video.name), "language": data.get("language"),
            "corrections_file": str(video / CORRECTIONS_FILE), "acts": acts_out}


def format_review_sheet(sheet: dict[str, Any]) -> str:
    out = [f"# Word check: {sheet['title']} (language: {sheet['language']})",
           "Each line starts with the number of its first word; count from there.",
           f"Fixes go in {sheet['corrections_file']}."]
    for act in sheet["acts"]:
        out += ["", f"## {act['id']}  sha256: {act['sha256']}  ({act['words']} words"
                    + (", already checked)" if act["reviewed"] else ")")]
        for ln in act["lines"]:
            time_mark = clock(ln["start"]) if ln["sentence_start"] else ""
            out.append(f"{ln['first']:>5} {time_mark:>7}  {ln['text']}")
        if act["unsure"]:
            out.append("Unsure: " + ", ".join(f"{u['word']} {u['text']} ({u['conf']:.2f})" for u in act["unsure"]))
    return "\n".join(out)


def estimate_minutes(video: Path, model_name: str | None = None) -> float:
    """Rough minutes `tuhin align` needs on this computer (0 when the saved
    transcripts can be re-used), from the speed measured by `tuhin doctor`."""
    from .video import VIDEO_FILE

    model_name = model_name or configured_model()
    data = yaml.safe_load((video / VIDEO_FILE).read_text(encoding="utf-8")) or {}
    seconds = 0.0
    for act in data.get("acts") or []:
        raw_path = video / "timing" / "raw" / f"{act['id']}.json"
        try:
            raw = json.loads(raw_path.read_text(encoding="utf-8"))
            if raw.get("sha256") == act.get("sha256") and raw.get("model") == model_name:
                continue
        except (OSError, ValueError):
            pass
        seconds += float(act.get("duration") or 0)
    if not seconds:
        return 0.0
    speed = ((load_config().get("hardware") or {}).get("whisper_minutes_per_10") or {}).get(model_name)
    per_10 = float(speed) if speed else (8.0 if model_name == DEFAULT_MODEL else 3.0)
    return round(1 + per_10 * seconds / 600 * 1.15, 1)  # model loading + repairs


def stderr_progress(message: str) -> None:
    print(message, file=sys.stderr, flush=True)
