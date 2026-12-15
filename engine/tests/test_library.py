"""Tests for the resource library (fonts so far).

Font files are built here with fontTools, so the tests need no downloads.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

import json
from pathlib import Path

import pytest
import yaml

from tuhinstudio import cli, library
from tuhinstudio.workspace import init_workspace


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("TUHIN_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("TUHIN_LIBRARY", raising=False)


def make_font(path: Path, family: str, weight: int = 400, italic: bool = False,
              chars: str = library.LATIN_TEXT, digit_width: int | None = 500, variable: bool = False) -> Path:
    """A tiny but real TrueType font: every glyph is a box."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    names = [".notdef"] + [f"g{ord(c):04X}" for c in chars]
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(names)
    fb.setupCharacterMap({ord(c): f"g{ord(c):04X}" for c in chars})
    pen = TTGlyphPen(None)
    pen.moveTo((50, 0)); pen.lineTo((50, 700)); pen.lineTo((450, 700)); pen.lineTo((450, 0)); pen.closePath()
    box = pen.glyph()
    fb.setupGlyf({n: box for n in names})
    metrics = {n: (500, 50) for n in names}
    if digit_width is None:  # proportional digits: "1" narrower
        metrics["g0031"] = (300, 50)
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    style = ("Bold " if weight == 700 else "") + ("Italic" if italic else "") or "Regular"
    fb.setupNameTable({"familyName": family, "styleName": style.strip(),
                       "typographicFamily": family})
    fb.setupOS2(usWeightClass=weight, fsSelection=0x01 if italic else 0x40)
    fb.setupPost()
    if variable:
        fb.setupFvar([("wght", 100, 400, 900, "Weight")], [])
    path.parent.mkdir(parents=True, exist_ok=True)
    fb.save(str(path))
    return path


def make_pack(root: Path, pack: str = "core") -> Path:
    (root / pack).mkdir(parents=True, exist_ok=True)
    (root / pack / "pack.yaml").write_text(yaml.safe_dump(
        {"schema_version": 1, "id": pack, "name": "Test pack", "version": "0.1.0", "license": "open"}), encoding="utf-8")
    return root / pack


def add_font(base: Path, fid: str, font_family: str, files=((400, "normal"), (700, "normal")), **extra) -> Path:
    family = font_family
    folder = base / "fonts" / fid
    entries = []
    for weight, style in files:
        name = f"{family.replace(' ', '')}-{weight}{'i' if style == 'italic' else ''}.ttf"
        make_font(folder / name, family, weight, style == "italic")
        entries.append({"file": name, "weight": weight, "style": style})
    (folder / "OFL.txt").write_text("license text", encoding="utf-8")
    data = {"schema_version": 1, "id": fid, "type": "font", "name": family,
            "description": f"{family} for tests.", "family": family, "category": "sans-serif",
            "files": entries, "features": ["equal-width-digits"],
            "license": {"id": "OFL-1.1", "file": "OFL.txt", "source": "https://example.org"}}
    data.update(extra)
    (folder / "resource.yaml").write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return folder


def test_complete_font_passes_check(tmp_path):
    pack = make_pack(tmp_path / "lib")
    add_font(pack, "test-sans", "Test Sans")
    resources, problems = library.check(root=tmp_path / "lib")
    assert [r.id for r in resources] == ["test-sans"]
    assert [p.message for p in problems if p.error] == []
    assert resources[0].files()[0].name == "TestSans-400.ttf"


def test_check_finds_what_does_not_match_the_files(tmp_path):
    pack = make_pack(tmp_path / "lib")
    folder = add_font(pack, "wrong", "Wrong Family", family="Other Name")
    data = yaml.safe_load((folder / "resource.yaml").read_text(encoding="utf-8"))
    data["files"][1]["weight"] = 600  # the file is really 700
    data["files"].append({"file": "Missing.ttf", "weight": 900, "style": "normal"})
    (folder / "resource.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    make_font(pack / "fonts" / "varfont" / "Var.ttf", "Var", variable=True)
    make_font(pack / "fonts" / "short" / "Short.ttf", "Short", chars="ABC")
    for fid, fam, file in (("varfont", "Var", "Var.ttf"), ("short", "Short", "Short.ttf")):
        (pack / "fonts" / fid / "resource.yaml").write_text(yaml.safe_dump({
            "id": fid, "type": "font", "name": fam, "description": "x", "family": fam, "category": "serif",
            "files": [{"file": file, "weight": 400, "style": "normal"}],
            "license": {"id": "CC0-1.0", "source": "https://example.org"}}), encoding="utf-8")
    _, problems = library.check(root=tmp_path / "lib")
    text = "\n".join(p.message for p in problems)
    assert "family is 'Wrong Family', not 'Other Name'" in text
    assert "weight is 700, not 600" in text
    assert "Missing.ttf is missing" in text
    assert "variable font" in text
    assert "Short.ttf cannot draw" in text


def test_resource_config_rules(tmp_path):
    pack = make_pack(tmp_path / "lib")
    folder = add_font(pack, "ok-font", "Ok Font")
    data = yaml.safe_load((folder / "resource.yaml").read_text(encoding="utf-8"))
    bad = pack / "fonts" / "Bad Name"
    bad.mkdir()
    (bad / "resource.yaml").write_text(yaml.safe_dump(dict(data, id="Bad Name")), encoding="utf-8")
    nolic = pack / "fonts" / "no-license"
    nolic.mkdir()
    (nolic / "resource.yaml").write_text(yaml.safe_dump(
        {k: v for k, v in dict(data, id="no-license").items() if k != "license"}), encoding="utf-8")
    (pack / "fonts" / "empty").mkdir()
    _, problems = library.check(root=tmp_path / "lib")
    text = "\n".join(p.message for p in problems)
    assert "lowercase words joined by '-'" in text
    assert "`license` with an `id` is missing" in text
    assert "no resource.yaml" in text


def test_workspace_resources_add_and_replace(tmp_path):
    pack = make_pack(tmp_path / "lib")
    add_font(pack, "test-sans", "Test Sans")
    init_workspace(tmp_path / "ws")
    add_font(tmp_path / "ws" / "resources", "test-sans", "Test Sans", description="My own copy.")
    add_font(tmp_path / "ws" / "resources", "brand-font", "Brand Font",
             license={"id": "commercial", "note": "bought for this channel"})
    items = library.load("font", tmp_path / "ws", tmp_path / "lib")
    assert {(r.id, r.source) for r in items} == {("test-sans", "workspace"), ("brand-font", "workspace")}
    # A workspace may use any license (it is not shared); packs must be open.
    _, problems = library.check(tmp_path / "ws", tmp_path / "lib")
    assert [p.message for p in problems if p.error] == []


def test_workspace_chooses_packs(tmp_path):
    make_pack(tmp_path / "lib", "core")
    add_font(make_pack(tmp_path / "lib", "extra"), "extra-font", "Extra Font")
    init_workspace(tmp_path / "ws")  # packs: [core]
    assert library.load("font", tmp_path / "ws", tmp_path / "lib") == []
    assert [r.id for r in library.load("font", None, tmp_path / "lib")] == ["extra-font"]


def test_library_location(tmp_path, monkeypatch):
    make_pack(tmp_path / "lib")
    with pytest.raises(library.LibraryError):
        library.use_library(tmp_path / "nope")
    assert library.use_library(tmp_path / "lib") == tmp_path / "lib"
    assert library.library_root() == (tmp_path / "lib").resolve()
    other = make_pack(tmp_path / "other").parent
    monkeypatch.setenv("TUHIN_LIBRARY", str(other))
    assert library.library_root() == other.resolve()


def test_cli_list_check_preview(tmp_path, monkeypatch, capsys):
    pack = make_pack(tmp_path / "lib")
    add_font(pack, "test-sans", "Test Sans", files=((400, "normal"), (700, "normal"), (400, "italic")))
    monkeypatch.setenv("TUHIN_LIBRARY", str(tmp_path / "lib"))
    assert cli.main(["library", "list", "--type", "font", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    font = data["resources"][0]
    assert font["id"] == "test-sans" and font["source"] == "core" and len(font["files"]) == 3
    assert Path(font["files"][0]["path"]).is_file()
    assert cli.main(["library", "check"]) == 0
    assert "All resources are complete." in capsys.readouterr().out
    out = tmp_path / "sheet.png"
    assert cli.main(["library", "preview", "--out", str(out)]) == 0
    from PIL import Image

    assert Image.open(out).size[0] == 1800


def test_the_plugin_library_is_complete():
    """The real core pack in this repository passes its own check."""
    root = library._dev_library()
    resources, problems = library.check(root=root)
    assert [f"{p.where}: {p.message}" for p in problems if p.error] == []


def test_text_roles_default_and_workspace(tmp_path, monkeypatch):
    from tuhinstudio import fontlib

    pack = make_pack(tmp_path / "lib")
    for fid, fam in (("montserrat", "Montserrat"), ("inter", "Inter"), ("jetbrains-mono", "JetBrains Mono")):
        add_font(pack, fid, fam)
    monkeypatch.setenv("TUHIN_LIBRARY", str(tmp_path / "lib"))
    init_workspace(tmp_path / "ws")
    roles, problems = fontlib.text_roles(tmp_path / "ws")
    assert problems == []
    assert roles["title"] == {"font": "montserrat", "weight": 700, "size": 96}
    # The nearest weight the font has (test fonts have 400 and 700).
    assert fontlib.choose("montserrat", 600).weight == 700
    assert fontlib.choose("inter", 500).weight == 400
    assert fontlib.choose("Inter", 900).text_kwargs()["weight"] == "BOLD"

    ws_file = tmp_path / "ws" / "sk.project.yaml"
    data = yaml.safe_load(ws_file.read_text(encoding="utf-8"))
    data["theme"]["text"]["title"] = {"font": "nope", "weight": 700, "size": 20}
    ws_file.write_text(yaml.safe_dump(data), encoding="utf-8")
    _, problems = fontlib.text_roles(tmp_path / "ws")
    assert any("no font 'nope'" in p for p in problems)
    assert any("at least 28" in p for p in problems)


def test_render_copy_has_a_unique_family(tmp_path):
    from fontTools.ttLib import TTFont

    from tuhinstudio import fontlib

    src = make_font(tmp_path / "src" / "Poppins-Medium.ttf", "Poppins Medium", weight=500)
    copy, family = fontlib.render_copy(src)
    assert family.startswith("TSF ") and copy.is_file()
    font = TTFont(copy)
    assert font["name"].getDebugName(1) == family and font["name"].getDebugName(16) is None
    assert font["name"].getDebugName(2) == "Regular"
    assert font["OS/2"].usWeightClass == 500
    assert fontlib.render_copy(src) == (copy, family)  # made once, then re-used
    italic = make_font(tmp_path / "src" / "X-Italic.ttf", "X", italic=True)
    copy2, family2 = fontlib.render_copy(italic)
    assert family2 != family and TTFont(copy2)["name"].getDebugName(2) == "Italic"
