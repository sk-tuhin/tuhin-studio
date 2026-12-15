"""`tuhin init`: create a workspace.

A workspace holds one style profile, shared resources and videos.
Existing files are never overwritten: running init on an existing workspace
only adds what is missing.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from . import __version__, quality
from .config import load_config

PROJECT_FILE = "sk.project.yaml"
VOCABULARY_FILE = "vocabulary.txt"
VOCABULARY_HEADER = """\
# Names and terms Whisper should spell right (one per line).
# Corrected words are added here automatically.
"""
WORKSPACE_SCHEMA_VERSION = 1

FOLDERS = [
    "resources/fonts",
    "resources/sfx",
    "resources/music",
    "resources/images",
    "resources/video",
    "resources/3d",
    "resources/ai_generated/inbox",
    "references",
    "videos",
]

_SYNC_MARKERS = ("onedrive", "dropbox", "google drive", "googledrive", "my drive", "icloud drive", "iclouddrive", "mobile documents")

_GITIGNORE = """\
# Tuhin Studio workspace: code and plans go in git, renders and media do not.
videos/*/build/
videos/*/voiceover/
resources/**/*.mp4
resources/**/*.mov
resources/**/*.wav
resources/**/*.mp3
resources/**/*.png
resources/**/*.jpg
resources/**/*.jpeg
resources/**/*.blend
.env
__pycache__/
"""


def _size(d: dict) -> str:
    return f"{{width: {int(d['width'])}, height: {int(d['height'])}, fps: {int(d['fps'])}}}"


def _output_defaults() -> tuple[dict, dict]:
    """Preview and final size for a new workspace: the user's saved choices
    (set by `tuhin doctor`), or safe defaults if doctor has not run yet."""
    render = load_config().get("render") or {}
    preview = render.get("preview") or quality.PREVIEW
    final = render.get("final") or quality.FINALS[quality.FALLBACK_FINAL]
    return preview, final


def _project_yaml(name: str) -> str:
    preview, final = _output_defaults()
    return f"""\
# Tuhin Studio workspace profile
schema_version: {WORKSPACE_SCHEMA_VERSION}
name: "{name.replace('"', "'")}"
created: {date.today().isoformat()}
engine_version: "{__version__}"

# Series-wide style lock. Every video in this workspace uses it.
theme:
  background: "#0F1117"
  palette: ["#F5F5F5", "#4FC3F7", "#FFB74D", "#81C784", "#E57373"]
  # Text on screen, by role. font: an id from `tuhin library list --type font`;
  # weight: 400 regular … 900 black; size: pixels at 1080p (scaled for other sizes).
  text:
    title:   {{font: montserrat, weight: 700, size: 96}}
    heading: {{font: montserrat, weight: 600, size: 64}}
    body:    {{font: inter, weight: 400, size: 44}}
    label:   {{font: inter, weight: 500, size: 36}}
    caption: {{font: inter, weight: 600, size: 40}}
    number:  {{font: jetbrains-mono, weight: 500, size: 44}}
    code:    {{font: jetbrains-mono, weight: 400, size: 40}}
  math_font_size: 48

# Copied from your settings when this workspace was created; change here for this workspace only.
output:
  preview: {_size(preview)}
  final: {_size(final)}

packs: [core]

providers:
  stock: [pixabay, pexels]   # keys go in ~/.tuhin-studio/.env, never here
  ai: manual                 # requests are written to asset_requests.md
  tts: none                  # voiceover is recorded by you
"""


@dataclass
class InitResult:
    path: Path
    existing: bool
    created: list[str] = field(default_factory=list)
    warning: str | None = None


_SYNC_WARNING = (
    "This folder is inside a cloud-sync folder. Syncing render caches slows "
    "renders and can corrupt files. A folder outside it is recommended."
)


def sync_folder_warning(path: Path) -> str | None:
    """Warn when the path is inside a cloud-sync folder."""
    lowered = str(path).lower()
    if any(marker in lowered for marker in _SYNC_MARKERS):
        return _SYNC_WARNING
    for var in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        root = os.environ.get(var)
        if root and lowered.startswith(str(Path(root)).lower()):
            return _SYNC_WARNING
    return None


def init_workspace(path: Path, name: str | None = None) -> InitResult:
    path = Path(os.path.realpath(path.expanduser()))  # also expands Windows short names
    if path.exists() and not path.is_dir():
        raise NotADirectoryError(f"{path} exists and is not a folder.")

    project = path / PROJECT_FILE
    result = InitResult(path=path, existing=project.exists(), warning=sync_folder_warning(path))
    path.mkdir(parents=True, exist_ok=True)

    for rel in FOLDERS:
        folder = path / rel
        if not folder.exists():
            folder.mkdir(parents=True)
            result.created.append(rel + "/")

    files = {
        PROJECT_FILE: lambda: _project_yaml(name or path.name),
        "resources/registry.json": lambda: json.dumps(
            {"schema_version": WORKSPACE_SCHEMA_VERSION, "assets": []}, indent=2
        )
        + "\n",
        ".gitignore": lambda: _GITIGNORE,
        VOCABULARY_FILE: lambda: VOCABULARY_HEADER,
    }
    for rel, content in files.items():
        target = path / rel
        if not target.exists():
            target.write_text(content(), encoding="utf-8")
            result.created.append(rel)

    return result
