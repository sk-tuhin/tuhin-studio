"""`tuhin new`: create a video project from voiceover files.

    videos/001-<title>/
      video.yaml      title, source, acts (order, id, file, fingerprint, quality)
      voiceover/      copies of the original files (originals are never changed)
      timing/  plan/  scenes/  build/
      CHANGELOG.md
      sk.lock.json    engine version used

Running it again for the same voiceover folder finds the existing video
instead of making a second one, and refreshes only acts whose audio changed.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml

from . import __version__, acts, audio
from .config import load_config
from .workspace import PROJECT_FILE

VIDEO_FILE = "video.yaml"
LOCK_FILE = "sk.lock.json"
VIDEO_SCHEMA_VERSION = 1
FOLDERS = ("voiceover", "timing", "plan", "scenes", "build")

# Folder names that say nothing about the video; no title is suggested from them.
_GENERIC_NAMES = {"voiceover", "voiceovers", "voice-over", "voice", "vo", "audio", "audios",
                  "recording", "recordings", "narration", "sound", "new-folder", "downloads", "desktop"}


class VideoError(RuntimeError):
    """Something the user has to fix; the message says what."""


def find_workspace(given: str | Path | None = None) -> Path:
    raw = given or load_config().get("workspace")
    if not raw:
        raise VideoError("No workspace yet. Run /sk-setup, or give one with --workspace.")
    ws = Path(os.path.realpath(Path(raw).expanduser()))
    if not (ws / PROJECT_FILE).is_file():
        raise VideoError(f"{ws} is not a Tuhin Studio workspace (no {PROJECT_FILE}). Run `tuhin init` there first.")
    return ws


def suggest_title(source: Path) -> str | None:
    """A title from the voiceover folder's name, unless the name is generic."""
    name = source.stem if source.is_file() else source.name
    if acts.slug(name) in _GENERIC_NAMES or not acts.slug(name):
        return None
    words = re.sub(r"[-_]+", " ", name).strip()
    return words[:1].upper() + words[1:]


def _same_path(a: str | Path, b: str | Path) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def _load(folder: Path) -> dict[str, Any]:
    return yaml.safe_load((folder / VIDEO_FILE).read_text(encoding="utf-8")) or {}


def _write_yaml(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text("# Tuhin Studio video. The act order here is final; edit it only to reorder.\n"
                   + yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    os.replace(tmp, path)


def find_video(workspace: Path, source: Path) -> Path | None:
    """The existing video made from this voiceover folder (or file), if any."""
    videos = workspace / "videos"
    if not videos.is_dir():
        return None
    for folder in sorted(videos.iterdir()):
        f = folder / VIDEO_FILE
        if f.is_file():
            try:
                src = _load(folder).get("source")
            except yaml.YAMLError:
                continue
            if src and _same_path(src, source):
                return folder
    return None


def list_videos(workspace: Path) -> list[Path]:
    videos = workspace / "videos"
    if not videos.is_dir():
        return []
    return sorted(f for f in videos.iterdir() if (f / VIDEO_FILE).is_file())


def resolve_video(given: str | None, workspace: Path | None) -> Path:
    """A video folder from a path, a folder name, or its number (`1`, `001`).
    With nothing given, the workspace's only video."""
    if given:
        p = Path(given).expanduser()
        if (p / VIDEO_FILE).is_file():
            return Path(os.path.realpath(p))
    if workspace is None:
        raise VideoError(f"{given} is not a video folder (no {VIDEO_FILE}).")
    videos = list_videos(workspace)
    if not given:
        if len(videos) == 1:
            return videos[0]
        if not videos:
            raise VideoError("No videos in this workspace yet. Run /sk-new.")
        raise VideoError("Several videos; name one: " + ", ".join(v.name for v in videos))
    key = given.strip().lower()
    matches = [v for v in videos if v.name.lower() == key]
    if not matches and key.isdigit():
        matches = [v for v in videos if v.name.split("-", 1)[0].isdigit() and int(v.name.split("-", 1)[0]) == int(key)]
    if not matches:
        matches = [v for v in videos if key in v.name.lower()]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise VideoError(f"No video matches '{given}'. Videos: " + (", ".join(v.name for v in videos) or "none"))
    raise VideoError(f"'{given}' matches several videos: " + ", ".join(v.name for v in matches))


def _next_number(workspace: Path) -> int:
    highest = 0
    videos = workspace / "videos"
    if videos.is_dir():
        for folder in videos.iterdir():
            m = re.match(r"^(\d{3,})-", folder.name)
            if m and folder.is_dir():
                highest = max(highest, int(m.group(1)))
    return highest + 1


@dataclass
class NewResult:
    folder: Path
    title: str
    existing: bool
    scan: acts.ActScan
    acts: list[dict[str, Any]] = field(default_factory=list)  # as saved in video.yaml
    changed: list[str] = field(default_factory=list)  # act ids whose audio was (re)copied
    notes: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {
            "folder": str(self.folder),
            "title": self.title,
            "existing": self.existing,
            "acts": self.acts,
            "changed": self.changed,
            "total_duration": round(sum(a["duration"] for a in self.acts), 2),
            "problems": [p for p in self.scan.to_json()["problems"]],
            "ignored": self.scan.ignored,
            "notes": self.notes,
        }


def _act_entry(act: acts.Act, digest: str, q: audio.Quality) -> dict[str, Any]:
    entry = {
        "id": act.id,
        "file": f"voiceover/{act.source.name}",
        "source_name": act.source.name,
        "sha256": digest,
        "duration": q.duration,
        "sample_rate": q.sample_rate,
        "channels": q.channels,
        "quality": {
            "loudness_lufs": q.loudness_lufs,
            "true_peak_db": q.true_peak_db,
            "clipping": [list(c) for c in q.clipping],
            "lead_silence": q.lead_silence,
            "tail_silence": q.tail_silence,
            "notes": q.notes,
        },
    }
    return entry


def _copy_checked(src: Path, dst: Path, digest: str) -> None:
    tmp = dst.with_name(dst.name + ".part")
    shutil.copyfile(src, tmp)
    if audio.sha256(tmp) != digest:
        tmp.unlink(missing_ok=True)
        raise VideoError(f"Copying {src.name} failed (the copy does not match the original). Try again.")
    os.replace(tmp, dst)


def _measure(scan: acts.ActScan) -> list[tuple[acts.Act, str, audio.Quality]]:
    measured = []
    unusable = []
    for act in scan.acts:
        q = audio.check_quality(act.source)
        if not q.ok:
            unusable.append(f"{act.source.name}: {q.notes[0]}")
        measured.append((act, audio.sha256(act.source), q))
    if unusable:
        raise VideoError("Cannot use these files:\n  " + "\n  ".join(unusable))
    return measured


def _changelog_line(text: str) -> str:
    return f"\n## {date.today().isoformat()}\n- {text}\n"


def create_video(title: str | None, source: Path, workspace: Path, order: list[str] | None = None) -> NewResult:
    """Create the video (or refresh the existing one for this voiceover).

    Raises VideoError for anything the user must fix. A scan whose order is
    undecided is returned unchanged (nothing is written): check `result.scan.ok`.
    """
    source = Path(os.path.realpath(Path(source).expanduser()))
    existing = find_video(workspace, source)
    if existing:
        return _refresh(existing, source, order)

    scan = acts.scan(source, order)
    if not scan.ok:
        return NewResult(Path(), title or "", False, scan)
    if not title or not title.strip():
        raise VideoError("A video title is needed.")
    title = title.strip()

    measured = _measure(scan)
    number = _next_number(workspace)
    folder = workspace / "videos" / f"{number:03d}-{acts.slug(title) or 'video'}"
    (workspace / "videos").mkdir(exist_ok=True)

    # Build in a hidden temporary folder, then rename: a failure never leaves half a video.
    tmp = Path(tempfile.mkdtemp(prefix=".new-", dir=workspace / "videos"))
    try:
        for sub in FOLDERS:
            (tmp / sub).mkdir()
        entries = []
        for act, digest, q in measured:
            _copy_checked(act.source, tmp / "voiceover" / act.source.name, digest)
            entries.append(_act_entry(act, digest, q))
        now = datetime.now().isoformat(timespec="seconds")
        data = {
            "schema_version": VIDEO_SCHEMA_VERSION,
            "title": title,
            "created": date.today().isoformat(),
            "source": str(source),
            "order_rule": scan.rule,
            "language": None,  # set by `tuhin align`
            "status": "new",
            "acts": entries,
        }
        _write_yaml(tmp / VIDEO_FILE, data)
        names = ", ".join(e["id"] for e in entries)
        (tmp / "CHANGELOG.md").write_text(
            f"# {title}: changes\n" + _changelog_line(
                f"Created from voiceover in `{source}`: {len(entries)} act{'s' if len(entries) != 1 else ''} ({names})."),
            encoding="utf-8")
        (tmp / LOCK_FILE).write_text(json.dumps(
            {"schema_version": 1, "engine": __version__, "created": now, "updated": now}, indent=2) + "\n",
            encoding="utf-8")
        os.replace(tmp, folder)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return NewResult(folder, title, False, scan, entries, [e["id"] for e in entries])


def _refresh(folder: Path, source: Path, order: list[str] | None) -> NewResult:
    """Same voiceover again: keep the saved order, re-copy only changed audio."""
    data = _load(folder)
    saved = data.get("acts") or []
    title = data.get("title", folder.name)
    notes: list[str] = []

    if order:
        scan = acts.scan(source, order)
        if not scan.ok:
            return NewResult(folder, title, True, scan, saved)
    else:
        # The saved order is the source of truth; the folder must still hold the same files.
        files, ignored = (acts._list_folder(source) if source.is_dir() else ([source], []))
        names = {f.name.lower(): f for f in files}
        missing = [a["source_name"] for a in saved if a["source_name"].lower() not in names]
        added = sorted(n.name for n in files if n.name.lower() not in {a["source_name"].lower() for a in saved})
        problems = []
        if missing:
            problems.append(acts.Problem("files_missing", "These acts' files are no longer in the voiceover folder.", missing))
        if added:
            problems.append(acts.Problem("files_added", "New files in the voiceover folder. Confirm the new order.", added))
        if problems:
            return NewResult(folder, title, True, acts.ActScan(source, [], [f.name for f in files], ignored,
                                                                "undecided", problems), saved)
        scan = acts.ActScan(source, [acts.Act(a["id"], names[a["source_name"].lower()]) for a in saved],
                            [f.name for f in files], ignored, "saved")

    by_id = {a["id"]: a for a in saved}
    to_measure = []
    for act in scan.acts:
        digest = audio.sha256(act.source)
        old = by_id.get(act.id)
        if old and old.get("sha256") == digest and old.get("source_name") == act.source.name:
            continue
        to_measure.append(act)

    changed_scan = acts.ActScan(source, to_measure, scan.found, scan.ignored, scan.rule)
    measured = {a.id: (a, d, q) for a, d, q in _measure(changed_scan)} if to_measure else {}

    entries = []
    for act in scan.acts:
        if act.id in measured:
            a, digest, q = measured[act.id]
            _copy_checked(a.source, folder / "voiceover" / a.source.name, digest)
            entries.append(_act_entry(a, digest, q))
        else:
            entries.append(by_id[act.id])

    order_changed = [e["id"] for e in entries] != [a["id"] for a in saved]
    if not measured and not order_changed:
        notes.append("Nothing changed since the video was created.")
        return NewResult(folder, title, True, scan, entries, [], notes)

    # Copies of acts that are no longer used are removed from voiceover/.
    used = {e["file"] for e in entries}
    for a in saved:
        if a["file"] not in used:
            (folder / a["file"]).unlink(missing_ok=True)

    data["acts"] = entries
    if order:
        data["order_rule"] = scan.rule
    _write_yaml(folder / VIDEO_FILE, data)
    parts = []
    if measured:
        parts.append(f"new audio for {', '.join(measured)}")
    if order_changed:
        parts.append(f"act order is now {', '.join(e['id'] for e in entries)}")
    with open(folder / "CHANGELOG.md", "a", encoding="utf-8") as f:
        f.write(_changelog_line("Voiceover updated: " + "; ".join(parts) + "."))
    lock = folder / LOCK_FILE
    try:
        info = json.loads(lock.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        info = {"schema_version": 1}
    info.update({"engine": __version__, "updated": datetime.now().isoformat(timespec="seconds")})
    lock.write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    return NewResult(folder, title, True, scan, entries, list(measured), notes)
