"""Fonts: the core fonts shipped with the engine and their catalog.

Font files are registered with Manim's text engine at render time, so nothing
is installed into the operating system and every user's video looks the same.
Every scene that uses text calls `register_fonts()` first.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

FONTS_DIR = Path(__file__).resolve().parent / "fonts"
CATALOG_FILE = FONTS_DIR / "catalog.yaml"

_registered: list[str] | None = None


def load_catalog() -> list[dict[str, Any]]:
    """Core font entries, each with `source: core` and an absolute `path`."""
    data = yaml.safe_load(CATALOG_FILE.read_text(encoding="utf-8")) or {}
    fonts = []
    for entry in data.get("fonts", []):
        item = dict(entry)
        item["source_kind"] = "core"
        item["path"] = str(FONTS_DIR / entry["file"])
        fonts.append(item)
    return fonts


def missing_files() -> list[str]:
    return [f["file"] for f in load_catalog() if not Path(f["path"]).is_file()]


def register_fonts() -> list[str]:
    """Register the core fonts with Manim's text engine; returns their family names.

    Safe to call many times: registration happens once per process.
    """
    global _registered
    if _registered is not None:
        return _registered
    import manimpango

    families = []
    for font in load_catalog():
        if Path(font["path"]).is_file() and manimpango.register_font(font["path"]):
            families.append(font["family"])
    _registered = families
    return families
