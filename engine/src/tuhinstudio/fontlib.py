"""Fonts for rendering: the library's fonts (see library.py), registered with
Manim's text engine at render time, so nothing is installed into the
operating system and every user's video looks the same.

Scenes write text with `make_text("…", font, weight)`; it loads just the
one font file that text needs (see `render_copy` and `make_text`).

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import library

# Weight number -> the name Manim's Text understands.
WEIGHT_NAMES = {100: "THIN", 200: "ULTRALIGHT", 300: "LIGHT", 400: "NORMAL", 500: "MEDIUM",
                600: "SEMIBOLD", 700: "BOLD", 800: "ULTRABOLD", 900: "HEAVY"}

class FontError(RuntimeError):
    """A font that is not in the library; the message says what is."""


@dataclass
class FontChoice:
    id: str
    family: str  # the file's own family name (make_text renders with a private copy's name)
    weight: int  # the weight actually used (nearest one the font has)
    style: str  # normal or italic
    path: Path

    def text_kwargs(self) -> dict[str, object]:
        """Arguments for Manim's Text: Text("…", **choice.text_kwargs()).
        The missing-font check is off: it lists every font on the computer
        before each text (about 30 s on Windows), and our font is registered."""
        return {"font": self.family, "weight": WEIGHT_NAMES.get(self.weight, "NORMAL"),
                "slant": "ITALIC" if self.style == "italic" else "NORMAL", "warn_missing_font": False}


def fonts(workspace: Path | None = None) -> list[library.Resource]:
    return library.load("font", workspace)


RENDER_COPY_VERSION = b"2"  # change when render_copy changes, so old copies are not re-used


def render_copy(path: Path) -> tuple[Path, str]:
    """A private copy of a font file under a unique family name, for rendering.

    The text engine finds fonts by family name, and the names inside font files
    are not reliable for that: some files name every weight as its own family
    ("Poppins Medium"), some carry an optical size ("DM Sans 14pt"), and a font
    of the same name may already be installed on the computer (a different
    version, or the one-file-for-all-weights kind). A copy whose family name is
    unique and holds this one file means the text engine always draws exactly
    this file. The copy lives in the user's cache and is never shared; the
    library files stay unchanged."""
    import hashlib

    from fontTools.ttLib import TTFont

    from .config import config_dir

    data = path.read_bytes()
    digest = hashlib.sha256(data + RENDER_COPY_VERSION).hexdigest()[:16]
    family = f"TSF {digest}"
    out = config_dir() / "cache" / "fonts" / f"{digest}.ttf"
    if not out.is_file():
        font = TTFont(path)
        italic = bool(font["OS/2"].fsSelection & 1) if "OS/2" in font else False
        sub = "Italic" if italic else "Regular"
        # The style table makes Windows add axis names to the family
        # ("DM Sans 14pt"); a single static file does not need it.
        if "STAT" in font:
            del font["STAT"]
        name = font["name"]
        for nid in (16, 17, 21, 22, 25):
            name.removeNames(nameID=nid)
        for nid, text in ((1, family), (2, sub), (3, f"{family} {sub}"), (4, f"{family} {sub}"),
                          (6, f"TSF-{digest}-{sub}")):
            name.removeNames(nameID=nid)
            name.setName(text, nid, 3, 1, 0x409)
        if "OS/2" in font:  # plain style bits: the weight comes from the weight class
            sel = font["OS/2"].fsSelection & ~0b1100001  # clear italic, bold, regular
            font["OS/2"].fsSelection = sel | (0b1 if italic else 0b1000000)
        font["head"].macStyle = 0b10 if italic else 0
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".part")
        font.save(tmp)
        tmp.replace(out)
    return out, family


def make_text(text: str, font: str, weight: int = 400, style: str = "normal",
              workspace: Path | None = None, **kwargs):
    """Manim Text in a library font: make_text("Hello", "montserrat", 700, font_size=48).

    The text engine re-loads every registered font file for each piece of text
    (about 2 s per file on Windows), so the one file needed is registered just
    for this text and released again: the cost stays at one file per text,
    however many fonts a video uses. Manim re-uses a text it has drawn before."""
    import manimpango
    from manim import Text

    choice = choose(font, weight, style, workspace)
    path, choice.family = render_copy(choice.path)
    if not manimpango.register_font(str(path)):
        raise FontError(f"The font file {choice.path.name} could not be loaded.")
    try:
        return Text(text, **{**choice.text_kwargs(), **kwargs})
    finally:
        manimpango.unregister_font(str(path))


def try_load(path: Path) -> bool:
    """Whether the text engine can load this file (registered and released again)."""
    import manimpango

    key = str(path)
    ok = bool(manimpango.register_font(key))
    if ok:
        manimpango.unregister_font(key)
    return ok


def _nearest(files: list[dict], weight: int, style: str) -> dict:
    same = [f for f in files if f.get("style", "normal") == style] or files
    # Like web browsers: for heavy requests prefer the heavier neighbour.
    return min(same, key=lambda f: (abs(f["weight"] - weight), -f["weight"] if weight > 500 else f["weight"]))


def choose(font: str, weight: int = 400, style: str = "normal", workspace: Path | None = None) -> FontChoice:
    """The file to use for a font (id or family name) at a weight and style;
    the nearest weight the font has when that exact one is not there."""
    wanted = font.strip().lower()
    for res in fonts(workspace):
        if wanted in (res.id, str(res.data.get("family", "")).lower(), res.name.lower()):
            files = [f for f in res.data.get("files") or [] if isinstance(f, dict) and f.get("file")]
            if not files:
                break
            item = _nearest(files, int(weight), style)
            path = res.folder / item["file"]
            return FontChoice(res.id, str(res.data.get("family") or res.name), item["weight"], item.get("style", "normal"), path)
    known = ", ".join(r.id for r in fonts(workspace)) or "none (the library was not found; run /sk-setup)"
    raise FontError(f"No font {font!r} in the library. Fonts: {known}.")


# ---------------------------------------------------------------- text roles

# Sizes in pixels at 1080p; the workspace style (theme.text) can change any of them.
DEFAULT_ROLES = {
    "title": {"font": "montserrat", "weight": 700, "size": 96},
    "heading": {"font": "montserrat", "weight": 600, "size": 64},
    "body": {"font": "inter", "weight": 400, "size": 44},
    "label": {"font": "inter", "weight": 500, "size": 36},
    "caption": {"font": "inter", "weight": 600, "size": 40},
    "number": {"font": "jetbrains-mono", "weight": 500, "size": 44},
    "code": {"font": "jetbrains-mono", "weight": 400, "size": 40},
}
MIN_SIZE = 28  # smaller text is hard to read on a phone


def text_roles(workspace: Path | None = None) -> tuple[dict[str, dict], list[str]]:
    """The text roles for a workspace (its theme.text over the defaults), and
    the problems found in them, in plain words."""
    import yaml

    theme_text: dict = {}
    if workspace and (workspace / "sk.project.yaml").is_file():
        try:
            data = yaml.safe_load((workspace / "sk.project.yaml").read_text(encoding="utf-8")) or {}
            theme_text = ((data.get("theme") or {}).get("text")) or {}
        except yaml.YAMLError as exc:
            return {k: dict(v) for k, v in DEFAULT_ROLES.items()}, [f"sk.project.yaml cannot be read: {exc}"]
    roles = {k: dict(v) for k, v in DEFAULT_ROLES.items()}
    problems = []
    if not isinstance(theme_text, dict):
        return roles, ["theme.text must list roles (title, body, …)."]
    for role, value in theme_text.items():
        if not isinstance(value, dict):
            problems.append(f"theme.text.{role} must have font, weight and size.")
            continue
        roles[role] = {**roles.get(role, {"font": "inter", "weight": 400, "size": 44}), **value}
    ids = {r.id for r in fonts(workspace)}
    for role, v in roles.items():
        if v.get("font") not in ids:
            problems.append(f"theme.text.{role}: no font {v.get('font')!r} in the library.")
        if not isinstance(v.get("weight"), int) or not 100 <= v["weight"] <= 900:
            problems.append(f"theme.text.{role}: weight must be 100–900.")
        if not isinstance(v.get("size"), (int, float)) or v["size"] < MIN_SIZE:
            problems.append(f"theme.text.{role}: size must be at least {MIN_SIZE} (pixels at 1080p).")
    return roles, problems
