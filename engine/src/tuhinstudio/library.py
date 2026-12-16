"""The resource library: fonts, sound effects and transitions; music and icons next.

Every resource is a folder with a `resource.yaml` (id, name, description,
license, the file or files) next to its files:

    <library>/<pack>/fonts/montserrat/resource.yaml
    <library>/<pack>/fonts/montserrat/Montserrat-Bold.ttf
    <workspace>/resources/fonts/my-font/resource.yaml

Packs live in the plugin's `library/` folder (the free `core` pack ships with
the plugin). A workspace can add its own resources in `resources/`, in the
same format; a workspace resource with the same id replaces the pack's.

The visual planner reads `tuhin library list --json`; `tuhin library check`
proves every resource is complete and its files are what the config says.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .config import load_config, update_config

RESOURCE_FILE = "resource.yaml"
PACK_FILE = "pack.yaml"
SCHEMA_VERSION = 1

# type -> folder name, in a pack and in a workspace's resources/
TYPES = {"font": "fonts", "music": "music", "sfx": "sfx", "icon": "icons", "transition": "transitions"}

FONT_CATEGORIES = ("sans-serif", "serif", "monospace", "display", "handwriting")
FONT_STYLES = ("normal", "italic")
# Licenses that allow bundling the files with the plugin.
OPEN_LICENSES = ("OFL-1.1", "Apache-2.0", "CC0-1.0", "CC-BY-4.0", "MIT", "public-domain")
_ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
# Every font must draw these (English text on screen).
LATIN_TEXT = "".join(chr(c) for c in range(0x21, 0x7F)) + "’‘“”–—…•€£°×"


class LibraryError(RuntimeError):
    """Something the user has to fix; the message says what."""


@dataclass
class Resource:
    id: str
    type: str
    name: str
    description: str
    source: str  # pack id, or "workspace"
    folder: Path
    data: dict[str, Any]

    def files(self) -> list[Path]:
        if isinstance(self.data.get("files"), list):  # fonts (one per weight), sounds (one per take)
            return [self.folder / f["file"] for f in self.data["files"] if isinstance(f, dict) and f.get("file")]
        return [self.folder / self.data["file"]] if self.data.get("file") else []

    def to_json(self) -> dict[str, Any]:
        out = {k: v for k, v in self.data.items() if k != "schema_version"}
        out["source"] = self.source
        out["folder"] = str(self.folder)
        if isinstance(self.data.get("files"), list):
            out["files"] = [dict(f, path=str(self.folder / f["file"])) for f in self.data["files"]
                            if isinstance(f, dict) and f.get("file")]
        elif self.data.get("file"):
            out["path"] = str(self.folder / self.data["file"])
        return out


@dataclass
class Problem:
    where: str  # resource folder (or pack)
    message: str
    error: bool = True  # False: a note, nothing is broken

    def to_json(self) -> dict[str, Any]:
        return {"where": self.where, "message": self.message, "error": self.error}


# ---------------------------------------------------------------- where the library is

def _dev_library() -> Path:
    # Running from the repository (tests, development): engine/src/tuhinstudio → repo.
    return Path(__file__).resolve().parents[3] / "plugins" / "tuhin-studio" / "library"


def library_root() -> Path | None:
    """The plugin's library folder: $TUHIN_LIBRARY, else the one saved by
    `tuhin library use` (the plugin's skills run it), else the repository's."""
    for raw in (os.environ.get("TUHIN_LIBRARY"), (load_config().get("library") or {}).get("path")):
        if raw and Path(raw).expanduser().is_dir():
            return Path(os.path.realpath(Path(raw).expanduser()))
    dev = _dev_library()
    return dev if dev.is_dir() else None


def use_library(path: str | Path) -> Path:
    """Remember where the plugin's library is (its folder moves when the plugin updates)."""
    p = Path(os.path.realpath(Path(path).expanduser()))
    if not p.is_dir():
        raise LibraryError(f"{p} is not a folder.")
    if not any((d / PACK_FILE).is_file() for d in p.iterdir() if d.is_dir()):
        raise LibraryError(f"{p} has no resource packs (no {PACK_FILE} in its folders).")
    if (load_config().get("library") or {}).get("path") != str(p):
        update_config({"library": {"path": str(p)}})
    return p


def _workspace_packs(workspace: Path | None) -> list[str] | None:
    if not workspace:
        return None
    try:
        data = yaml.safe_load((workspace / "sk.project.yaml").read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return None
    packs = data.get("packs")
    return [str(p) for p in packs] if isinstance(packs, list) else None


def packs(root: Path | None) -> list[tuple[str, Path, dict[str, Any]]]:
    if not root or not root.is_dir():
        return []
    out = []
    for d in sorted(root.iterdir()):
        if (d / PACK_FILE).is_file():
            try:
                info = yaml.safe_load((d / PACK_FILE).read_text(encoding="utf-8")) or {}
            except yaml.YAMLError:
                info = {}
            out.append((str(info.get("id") or d.name), d, info))
    return out


# ---------------------------------------------------------------- loading

def _read(folder: Path, source: str, type_: str) -> tuple[Resource | None, list[Problem]]:
    where = str(folder)
    try:
        data = yaml.safe_load((folder / RESOURCE_FILE).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        return None, [Problem(where, f"{RESOURCE_FILE} cannot be read: {exc}")]
    if not isinstance(data, dict):
        return None, [Problem(where, f"{RESOURCE_FILE} must hold settings (id, name, …).")]
    problems = []
    for key in ("id", "type", "name", "description"):
        if not str(data.get(key) or "").strip():
            problems.append(Problem(where, f"`{key}` is missing."))
    if problems:
        return None, problems
    if data["type"] != type_:
        problems.append(Problem(where, f"`type` is {data['type']!r} but the folder is for {type_}."))
    if not _ID.match(str(data["id"])):
        problems.append(Problem(where, f"`id` {data['id']!r} must be lowercase words joined by '-'."))
    elif data["id"] != folder.name:
        problems.append(Problem(where, f"`id` {data['id']!r} must match the folder name {folder.name!r}."))
    res = Resource(str(data["id"]), type_, str(data["name"]), str(data["description"]).strip(), source, folder, data)
    return res, problems


def scan(type_: str | None = None, workspace: Path | None = None, root: Path | None = None
         ) -> tuple[list[Resource], list[Problem]]:
    """All resources (of one type, or all types) with the problems found while reading."""
    root = root if root is not None else library_root()
    wanted = _workspace_packs(workspace)
    places: list[tuple[str, Path]] = [(pid, d) for pid, d, _ in packs(root) if wanted is None or pid in wanted]
    if workspace and (workspace / "resources").is_dir():
        places.append(("workspace", workspace / "resources"))
    found: dict[tuple[str, str], Resource] = {}
    problems: list[Problem] = []
    for source, base in places:
        for t, sub in TYPES.items():
            if type_ and t != type_:
                continue
            d = base / sub
            if not d.is_dir():
                continue
            for folder in sorted(p for p in d.iterdir() if p.is_dir()):
                if not (folder / RESOURCE_FILE).is_file():
                    if source != "workspace":
                        problems.append(Problem(str(folder), f"no {RESOURCE_FILE}."))
                    continue
                res, probs = _read(folder, source, t)
                problems += probs
                if res is None:
                    continue
                key = (t, res.id)
                if key in found and found[key].source != "workspace" and source != "workspace":
                    problems.append(Problem(str(folder), f"id {res.id!r} is also used by {found[key].folder}."))
                    continue
                found[key] = res  # a workspace resource replaces a pack's
    return sorted(found.values(), key=lambda r: (list(TYPES).index(r.type), r.id)), problems


def load(type_: str | None = None, workspace: Path | None = None, root: Path | None = None) -> list[Resource]:
    return scan(type_, workspace, root)[0]


# ---------------------------------------------------------------- checking

def _check_license(res: Resource) -> list[Problem]:
    where = str(res.folder)
    lic = res.data.get("license")
    if not isinstance(lic, dict) or not lic.get("id"):
        return [Problem(where, "`license` with an `id` is missing.")]
    problems = []
    if res.source != "workspace":
        if lic["id"] not in OPEN_LICENSES:
            problems.append(Problem(where, f"license {lic['id']!r} is not one that allows bundling ({', '.join(OPEN_LICENSES)})."))
        if not lic.get("source"):
            problems.append(Problem(where, "`license.source` (where the files come from) is missing."))
        if lic["id"] not in ("CC0-1.0", "public-domain") and not lic.get("file"):
            problems.append(Problem(where, "`license.file` (the license text) is missing."))
    if lic.get("file") and not (res.folder / lic["file"]).is_file():
        problems.append(Problem(where, f"license file {lic['file']} is missing."))
    return problems


def _name(font, ids: tuple[int, ...]) -> str | None:
    for i in ids:
        n = font["name"].getDebugName(i)
        if n:
            return n
    return None


def _check_font(res: Resource) -> list[Problem]:
    where = str(res.folder)
    d = res.data
    problems = []
    if d.get("category") not in FONT_CATEGORIES:
        problems.append(Problem(where, f"`category` must be one of {', '.join(FONT_CATEGORIES)}."))
    if not str(d.get("family") or "").strip():
        problems.append(Problem(where, "`family` (the font's own family name) is missing."))
    files = d.get("files")
    if not isinstance(files, list) or not files:
        return problems + [Problem(where, "`files` must list the font files, each with weight and style.")]

    from fontTools.ttLib import TTFont, TTLibError

    seen = set()
    for item in files:
        if not isinstance(item, dict) or not item.get("file"):
            problems.append(Problem(where, "each entry in `files` needs `file`, `weight` and `style`."))
            continue
        name, weight, style = item["file"], item.get("weight"), item.get("style", "normal")
        if not isinstance(weight, int) or not 100 <= weight <= 900 or weight % 50:
            problems.append(Problem(where, f"{name}: `weight` must be 100–900 (e.g. 400 regular, 700 bold)."))
        if style not in FONT_STYLES:
            problems.append(Problem(where, f"{name}: `style` must be normal or italic."))
        if (weight, style) in seen:
            problems.append(Problem(where, f"{name}: weight {weight} {style} is listed twice."))
        seen.add((weight, style))
        path = res.folder / name
        if not path.is_file():
            problems.append(Problem(where, f"font file {name} is missing."))
            continue
        try:
            font = TTFont(path, lazy=True)
        except (TTLibError, OSError) as exc:
            problems.append(Problem(where, f"{name} is not a usable font file ({exc})."))
            continue
        if "fvar" in font:
            problems.append(Problem(where, f"{name} is a variable font; use one file per weight (see library README)."))
        family = _name(font, (16, 1))
        if d.get("family") and not belongs_to(family, d["family"]):
            problems.append(Problem(where, f"{name}: the file's family is {family!r}, not {d['family']!r}."))
        real_weight = font["OS/2"].usWeightClass if "OS/2" in font else None
        if isinstance(weight, int) and real_weight is not None and real_weight != weight:
            problems.append(Problem(where, f"{name}: the file's weight is {real_weight}, not {weight}."))
        italic = bool(font["OS/2"].fsSelection & 1) if "OS/2" in font else bool(font["head"].macStyle & 2)
        if style in FONT_STYLES and italic != (style == "italic"):
            problems.append(Problem(where, f"{name}: the file is {'italic' if italic else 'upright'}, not {style}."))
        cmap = font.getBestCmap() or {}
        missing = [c for c in LATIN_TEXT if ord(c) not in cmap]
        if missing:
            problems.append(Problem(where, f"{name} cannot draw: {' '.join(missing[:20])}"
                                           + (" …" if len(missing) > 20 else "")))
        if "equal-width-digits" in (d.get("features") or []) and not equal_digits(font, cmap):
            problems.append(Problem(where, f"{name}: `features` says equal-width-digits, but its digits differ in width."))
    if not any(isinstance(f, dict) and f.get("weight") == 400 and f.get("style", "normal") == "normal" for f in files):
        problems.append(Problem(where, "no regular (weight 400, normal) file.", error=False))
    return problems


def equal_digits(font, cmap) -> bool:
    """All digits have one width as drawn by default, so a counting number does not jitter."""
    widths = {font["hmtx"][cmap[ord(c)]][0] for c in "0123456789" if ord(c) in cmap}
    return len(widths) == 1


def belongs_to(file_family: str | None, family: str) -> bool:
    """Some files name the family with the weight in it ("Poppins SemiBold")."""
    return bool(file_family) and (file_family == family or file_family.startswith(family + " "))


def check(workspace: Path | None = None, root: Path | None = None) -> tuple[list[Resource], list[Problem]]:
    root = root if root is not None else library_root()
    resources, problems = scan(None, workspace, root)
    if root is None:
        problems.insert(0, Problem("library", "The plugin's resource library was not found. Run /sk-setup."))
    for pid, d, info in packs(root):
        for key in ("id", "name", "version", "license"):
            if not info.get(key):
                problems.append(Problem(str(d / PACK_FILE), f"`{key}` is missing."))
        from .sfxlib import PACK_BUDGET_MB, pack_size_mb

        size = pack_size_mb(d)
        if size > PACK_BUDGET_MB:
            problems.append(Problem(str(d), f"the pack is {size:.0f} MB, over the {PACK_BUDGET_MB:.0f} MB budget "
                                            "(every install downloads it; see library README)."))
    for res in resources:
        problems += _check_license(res)
        if res.type == "font":
            problems += _check_font(res)
        elif res.type == "sfx":
            from . import sfxlib

            problems += sfxlib.check_sfx(res, Problem)
        elif res.type == "transition":
            from . import transitions

            problems += transitions.check_transition(res, Problem, {r.id for r in resources if r.type == "sfx"})
        elif not res.files():
            problems.append(Problem(str(res.folder), "`file` is missing."))
        else:
            problems += [Problem(str(res.folder), f"file {f.name} is missing.") for f in res.files() if not f.is_file()]
    return resources, problems


# ---------------------------------------------------------------- preview

WEIGHT_NAMES = {100: "Thin", 200: "ExtraLight", 300: "Light", 400: "Regular", 500: "Medium",
                600: "SemiBold", 700: "Bold", 800: "ExtraBold", 900: "Black"}
PREVIEW_TEXT = "How an AI agent thinks · 0123456789"


def font_preview(fonts: list[Resource], out: Path, width: int = 1800) -> Path:
    """A sample sheet: every font, every weight, light text on the dark video
    background, so people and Claude can see the fonts, not only read about them."""
    from PIL import Image, ImageDraw, ImageFont

    bg, fg, dim, accent = "#0F1117", "#F5F5F5", "#8A8F98", "#4FC3F7"
    label_font = ImageFont.load_default(size=22)
    rows: list[tuple[str, Any, Any, int]] = []  # kind, text, font, height
    for res in fonts:
        rows.append(("head", f"{res.name}  ·  {res.data.get('category', '')}  ·  id: {res.id}", label_font, 46))
        for item in sorted(res.data.get("files") or [], key=lambda f: (f.get("style") != "normal", f.get("weight", 0))):
            path = res.folder / item["file"]
            if not path.is_file():
                continue
            font = ImageFont.truetype(str(path), 48)
            label = WEIGHT_NAMES.get(item.get("weight"), str(item.get("weight")))
            if item.get("style") == "italic":
                label += " Italic"
            rows.append(("line", (label, PREVIEW_TEXT), font, 70))
        rows.append(("gap", None, None, 24))
    height = 40 + sum(r[3] for r in rows)
    img = Image.new("RGB", (width, max(height, 120)), bg)
    draw = ImageDraw.Draw(img)
    y = 30
    for kind, text, font, h in rows:
        if kind == "head":
            draw.text((40, y + 10), text, fill=accent, font=font)
        elif kind == "line":
            draw.text((40, y + 22), text[0], fill=dim, font=label_font)
            draw.text((260, y + 4), text[1], fill=fg, font=font)
        y += h
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out
