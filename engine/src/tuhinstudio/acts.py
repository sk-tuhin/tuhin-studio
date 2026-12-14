"""Find the acts in a voiceover folder and decide their order.

Recommended file names: a number for the order, a name for the meaning,
e.g. `01-hook.wav  02-act1.wav  03-closing.wav`.

- Order comes only from the leading number, compared as a number
  (2 before 10). Never from file dates or listing order.
- The name after the number becomes the act id (`hook`, `act1`, `lesson-1`).
- Without numbers, classic names (`hook`, `act<N>`, `closing`) are ordered
  hook, acts by number, closing. Anything else needs the user to decide.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

AUDIO_EXTENSIONS = (".wav", ".mp3", ".m4a", ".flac")

# Files the system creates on its own; never listed as "ignored".
_SYSTEM_FILES = {"desktop.ini", "thumbs.db", ".ds_store"}

_NUMBERED = re.compile(r"^\s*(\d+)\s*[-_.\s]*\s*(.*?)\s*$")
_CLASSIC_ACT = re.compile(r"^act[-_\s]*(\d+)$")


@dataclass
class Act:
    id: str
    source: Path
    number: int | None = None

    def to_json(self) -> dict:
        return {"id": self.id, "file": self.source.name, "number": self.number}


@dataclass
class Problem:
    kind: str  # duplicate_number, duplicate_id, gap, mixed_names, unknown_order, no_audio, not_found, order_*
    message: str  # plain words, shown to the user
    files: list[str] = field(default_factory=list)
    blocking: bool = True  # True: the order cannot be decided without the user


@dataclass
class ActScan:
    source: Path
    acts: list[Act]  # in order; empty when the order is undecided
    found: list[str]  # every audio file found, in name order
    ignored: list[str]  # non-audio files
    rule: str  # numbers, classic, single, given, undecided
    problems: list[Problem] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.acts) and not any(p.blocking for p in self.problems)

    def to_json(self) -> dict:
        return {
            "source": str(self.source),
            "ok": self.ok,
            "rule": self.rule,
            "acts": [a.to_json() for a in self.acts],
            "found": self.found,
            "ignored": self.ignored,
            "problems": [asdict(p) for p in self.problems],
        }


def slug(text: str, max_len: int = 40) -> str:
    """Lowercase ASCII letters, digits and single dashes; '' when nothing is left."""
    text = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return text[:max_len].rstrip("-")


def _split(stem: str) -> tuple[int | None, str]:
    m = _NUMBERED.match(stem)
    if m:
        return int(m.group(1)), m.group(2)
    return None, stem


def _act_id(stem: str, number: int | None) -> str:
    _, name = _split(stem)
    return slug(name) or (f"act{number}" if number is not None else "main")


def _single(f: Path) -> Act:
    """The only act of a one-file voiceover: named after the file, or `main`."""
    number, name = _split(f.stem)
    return Act(slug(name) or "main", f, number)


def _list_folder(folder: Path) -> tuple[list[Path], list[str]]:
    audio, ignored = [], []
    # By name without extension, so "03-act2" comes before "03-act2-take2".
    for p in sorted(folder.iterdir(), key=lambda p: (p.stem.lower(), p.name.lower())):
        if not p.is_file() or p.name.lower() in _SYSTEM_FILES or p.name.startswith("."):
            continue
        if p.suffix.lower() in AUDIO_EXTENSIONS:
            audio.append(p)
        else:
            ignored.append(p.name)
    return audio, ignored


def _classic_rank(act_id: str) -> tuple[int, int] | None:
    if act_id in ("hook", "intro"):
        return (0, 0)
    if act_id in ("closing", "outro"):
        return (2, 0)
    m = _CLASSIC_ACT.match(act_id)
    if m:
        return (1, int(m.group(1)))
    return None


def _check_ids(acts: list[Act], problems: list[Problem]) -> None:
    seen: dict[str, list[str]] = {}
    for a in acts:
        seen.setdefault(a.id, []).append(a.source.name)
    for act_id, files in seen.items():
        if len(files) > 1:
            problems.append(Problem(
                "duplicate_id",
                f"{len(files)} files would get the same act name '{act_id}'. Rename one of them.",
                files,
            ))


def scan(source: Path, order: list[str] | None = None) -> ActScan:
    """Find the acts in `source` (a folder, or a single audio file).

    `order`: file names in the order the user chose. It overrides the
    numbers and may leave files out (e.g. an older take of the same act).
    """
    source = Path(source)
    if not source.exists():
        return ActScan(source, [], [], [], "undecided",
                       [Problem("not_found", f"{source} does not exist.")])

    if source.is_file():
        if source.suffix.lower() not in AUDIO_EXTENSIONS:
            return ActScan(source, [], [], [source.name], "undecided", [Problem(
                "no_audio", f"{source.name} is not an audio file ({', '.join(AUDIO_EXTENSIONS)}).")])
        return ActScan(source, [_single(source)], [source.name], [], "single")

    files, ignored = _list_folder(source)
    found = [f.name for f in files]
    if not files:
        return ActScan(source, [], [], ignored, "undecided", [Problem(
            "no_audio", f"No audio files ({', '.join(AUDIO_EXTENSIONS)}) in {source}.")])

    if order:
        return _scan_given(source, files, found, ignored, order)

    if len(files) == 1:
        return ActScan(source, [_single(files[0])], found, ignored, "single")

    parsed = [(f, *_split(f.stem)) for f in files]
    numbered = [p for p in parsed if p[1] is not None]
    problems: list[Problem] = []

    if len(numbered) == len(parsed):
        by_number: dict[int, list[Path]] = {}
        for f, n, _ in parsed:
            by_number.setdefault(n, []).append(f)
        for n, group in sorted(by_number.items()):
            if len(group) > 1:
                problems.append(Problem(
                    "duplicate_number",
                    f"{len(group)} files start with number {n}. Which one should be used?",
                    [g.name for g in group],
                ))
        acts = [Act(_act_id(f.stem, n), f, n) for f, n, _ in sorted(parsed, key=lambda p: (p[1], p[0].name.lower()))]
        _check_ids(acts, problems)
        numbers = sorted(by_number)
        missing = sorted(set(range(numbers[0], numbers[-1] + 1)) - set(numbers))
        if missing:
            problems.append(Problem(
                "gap", f"Number {', '.join(map(str, missing))} is missing; the order is still clear.",
                blocking=False,
            ))
        if any(p.blocking for p in problems):
            return ActScan(source, [], found, ignored, "undecided", problems)
        return ActScan(source, acts, found, ignored, "numbers", problems)

    if numbered:
        return ActScan(source, [], found, ignored, "undecided", [Problem(
            "mixed_names",
            "Some files start with a number and some do not, so the order is unclear.",
            [p[0].name for p in parsed if p[1] is None],
        )])

    acts = [Act(_act_id(f.stem, None), f) for f in files]
    ranks = [_classic_rank(a.id) for a in acts]
    if all(r is not None for r in ranks):
        acts = [a for _, a in sorted(zip(ranks, acts), key=lambda x: x[0])]
        _check_ids(acts, problems)
        if any(p.blocking for p in problems):
            return ActScan(source, [], found, ignored, "undecided", problems)
        return ActScan(source, acts, found, ignored, "classic", problems)

    return ActScan(source, [], found, ignored, "undecided", [Problem(
        "unknown_order",
        "The file names do not show the order. Tip: start each name with a number, "
        "like 01-hook.wav, 02-act1.wav.",
        found,
    )])


def _scan_given(source: Path, files: list[Path], found: list[str], ignored: list[str],
                order: list[str]) -> ActScan:
    by_name = {f.name.lower(): f for f in files}
    problems: list[Problem] = []
    unknown = [n for n in order if n.lower() not in by_name]
    if unknown:
        problems.append(Problem("order_unknown_file", "These files are not in the voiceover folder.", unknown))
    lowered = [n.lower() for n in order]
    repeated = sorted({n for n in order if lowered.count(n.lower()) > 1})
    if repeated:
        problems.append(Problem("order_repeated_file", "These files are listed more than once.", repeated))
    if problems:
        return ActScan(source, [], found, ignored, "undecided", problems)

    acts = []
    for name in order:
        f = by_name[name.lower()]
        number, _ = _split(f.stem)
        acts.append(Act(_act_id(f.stem, number), f, number))
    _check_ids(acts, problems)
    if any(p.blocking for p in problems):
        return ActScan(source, [], found, ignored, "undecided", problems)
    left_out = [f.name for f in files if f.name.lower() not in set(lowered)]
    if left_out:
        problems.append(Problem("order_left_out", "Not used (left out of the order).", left_out, blocking=False))
    return ActScan(source, acts, found, ignored, "given", problems)
