"""`tuhin status`: what is done for a video, what is missing, and what to do next.

Stages, in order:
  voiceover  copies in voiceover/ match video.yaml (and the original files,
             when they are still there, have not been re-recorded)
  script     timing/<act>.json made from the current audio (`tuhin align`)
  review     Claude has checked the script for misheard words: an entry per
             act in corrections.yaml made for the current audio (may be empty)
  plan, assets, preview, final, video   later stages (not built yet)

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

from . import audio
from .video import VIDEO_FILE

LATER_STAGES = ("plan", "assets", "preview", "final", "video")


@dataclass
class ActStatus:
    id: str
    duration: float
    voiceover: str  # ok, missing, copy_changed, re_recorded
    script: str  # ok, missing, outdated
    review: str  # done, not_done, outdated
    words: int = 0
    sentences: int = 0
    unsure_words: int = 0


@dataclass
class Status:
    video: Path
    title: str
    acts: list[ActStatus]
    stages: dict[str, str]  # stage -> done, partly, not_done, later
    next_step: str  # what to run next
    next_why: str  # plain words
    notes: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {"video": str(self.video), "title": self.title, "acts": [asdict(a) for a in self.acts],
                "stages": self.stages, "next": {"step": self.next_step, "why": self.next_why},
                "notes": self.notes}


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError:
        return {}
    return data if isinstance(data, dict) else {}


def _stage(states: list[bool]) -> str:
    if states and all(states):
        return "done"
    return "partly" if any(states) else "not_done"


def video_status(video: Path, check_source: bool = True) -> Status:
    data = _load_yaml(video / VIDEO_FILE)
    corrections = _load_yaml(video / "corrections.yaml")
    source = Path(data["source"]) if data.get("source") else None
    notes: list[str] = []
    acts: list[ActStatus] = []

    for act in data.get("acts") or []:
        act_id, sha = act["id"], act.get("sha256")
        copy = video / act["file"]
        if not copy.is_file():
            vo = "missing"
        elif audio.sha256(copy) != sha:
            vo = "copy_changed"
        else:
            vo = "ok"
        if vo == "ok" and check_source and source is not None:
            original = source / act["source_name"] if source.is_dir() else source
            if original.is_file() and audio.sha256(original) != sha:
                vo = "re_recorded"

        st = ActStatus(act_id, float(act.get("duration") or 0), vo, "missing", "not_done")
        timing_path = video / "timing" / f"{act_id}.json"
        if timing_path.is_file():
            try:
                timing = json.loads(timing_path.read_text(encoding="utf-8"))
            except ValueError:
                timing = {}
            if (timing.get("audio") or {}).get("sha256") == sha:
                st.script = "ok"
                st.words = len(timing.get("words") or [])
                st.sentences = len(timing.get("sentences") or [])
                st.unsure_words = sum(1 for w in timing.get("words") or [] if w.get("conf", 1) < 0.6)
            else:
                st.script = "outdated"
        entry = corrections.get(act_id)
        if isinstance(entry, dict):
            st.review = "done" if entry.get("sha256") == sha else "outdated"
        acts.append(st)

    if not acts:
        return Status(video, data.get("title", video.name), [], {"voiceover": "not_done"},
                      "/sk-new", "This video has no voiceover yet.")

    stages = {
        "voiceover": _stage([a.voiceover == "ok" for a in acts]),
        "script": _stage([a.script == "ok" for a in acts]),
        "review": _stage([a.review == "done" for a in acts]),
        **{s: "later" for s in LATER_STAGES},
    }

    def names(pred) -> str:
        return ", ".join(a.id for a in acts if pred(a))

    if any(a.voiceover == "re_recorded" for a in acts):
        step, why = "/sk-new", f"New recording found for {names(lambda a: a.voiceover == 're_recorded')}; bring it in."
    elif any(a.voiceover in ("missing", "copy_changed") for a in acts):
        step, why = "/sk-new", (f"The voiceover copy of {names(lambda a: a.voiceover != 'ok')} is missing or "
                                "was changed; bring the voiceover in again.")
    elif stages["script"] != "done":
        step, why = "tuhin align", f"Script and timing are needed for {names(lambda a: a.script != 'ok')}."
    elif stages["review"] != "done":
        step, why = "review", f"Check the script for misheard words: {names(lambda a: a.review != 'done')}."
    else:
        step, why = "/sk-plan", "Voiceover, script and timing are ready; next is the visual plan."
    if any(a.review == "outdated" for a in acts):
        notes.append(f"Word fixes for {names(lambda a: a.review == 'outdated')} were made for older audio "
                     "and are not applied.")
    if source is not None and check_source and not source.exists():
        notes.append(f"The original voiceover folder ({source}) is gone; the copies in this video are used.")
    return Status(video, data.get("title", video.name), acts, stages, step, why, notes)


_STAGE_WORDS = {"done": "done", "partly": "partly done", "not_done": "not done", "later": "later"}
_STAGE_NAMES = {"voiceover": "Voiceover", "script": "Script and timing", "review": "Word check",
                "plan": "Visual plan", "assets": "Images, music, sound", "preview": "Preview",
                "final": "Final render", "video": "Finished video"}
_ACT_WORDS = {"ok": "ok", "missing": "missing", "copy_changed": "copy changed", "re_recorded": "re-recorded",
              "outdated": "out of date", "done": "checked", "not_done": "not checked"}


def format_status(s: Status) -> str:
    total = sum(a.duration for a in s.acts)
    lines = [f"{s.title}  ({s.video.name}, {len(s.acts)} act{'s' if len(s.acts) != 1 else ''}, "
             f"{audio.fmt_time(total)})", ""]
    for stage, state in s.stages.items():
        if state == "later":
            continue
        lines.append(f"  {_STAGE_NAMES[stage]:<20} {_STAGE_WORDS[state]}")
    lines.append("")
    for a in s.acts:
        script = f"{a.sentences} sentences" if a.script == "ok" else _ACT_WORDS[a.script]
        lines.append(f"  {a.id:<12} {audio.fmt_time(a.duration):>6}  voiceover {_ACT_WORDS[a.voiceover]}, "
                     f"script {script}, words {_ACT_WORDS[a.review]}")
    for n in s.notes:
        lines.append(f"Note: {n}")
    lines += ["", f"Next: {s.next_step}. {s.next_why}"]
    return "\n".join(lines)
