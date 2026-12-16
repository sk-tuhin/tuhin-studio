"""Bring chosen Kenney sounds (public domain, CC0) into the core pack.

Kenney's packs are made for games; only the sounds that suit video are
taken, grouped into library sounds with up to five takes each. Every take
is converted to the pack's standard: 48 kHz FLAC, start trimmed, end faded,
peak at -1 dBFS; mono when both channels are the same. The hit point is the
loudest moment (where the sound lands).

    python tools/import_kenney_sfx.py <folder with the unpacked packs> [--only id,id]

The folder holds one subfolder per pack, named as on kenney.nl
(impact-sounds/, interface-sounds/, …) with the .ogg files and License.txt.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine" / "src"))

from tuhinstudio import audio, sfxgen, sfxlib  # noqa: E402

OUT = ROOT / "plugins" / "tuhin-studio" / "library" / "core" / "sfx"
LICENSE_COPY = ROOT / "plugins" / "tuhin-studio" / "library" / "core" / "LICENSE-kenney.txt"
S = []


def sound(id, name, category, intensity, description, best_for, avoid_for, pack, pattern, tags=()):
    S.append(dict(id=id, name=name, category=category, intensity=intensity, description=description,
                  best_for=best_for, avoid_for=avoid_for, pack=pack, pattern=pattern, tags=list(tags)))


# ---- interface (recorded)
sound("mouse-click", "Mouse click", "interface", "soft",
      "Real computer mouse click.", ["cursor clicks in screen recordings", "app mockups"], ["big moments"],
      "ui-audio", "mouse*.ogg", ["mouse", "computer"])
sound("switch-flip", "Switch flip", "interface", "soft",
      "Small mechanical switch being flipped.", ["switches", "settings", "turning things on"], ["emphasis"],
      "ui-audio", "switch*.ogg", ["switch", "mechanical"])
sound("button-click", "Button click", "interface", "soft",
      "Soft, clean button press.", ["buttons", "selections", "menus"], ["dramatic moments"],
      "ui-audio", "click*.ogg", ["button"])
sound("hover", "Hover", "interface", "soft",
      "Very light tick for pointing at something.", ["hovering over items", "pointing out details"], ["emphasis"],
      "ui-audio", "rollover*.ogg", ["subtle"])
sound("select", "Select", "interface", "soft",
      "Short, clear selection sound.", ["choosing an option", "highlighting a list item"], ["errors"],
      "interface-sounds", "select_*.ogg", ["choose"])
sound("confirm", "Confirm", "interface", "soft",
      "Positive confirmation tone.", ["confirming", "correct choices", "saving"], ["failures"],
      "interface-sounds", "confirmation_*.ogg", ["ok", "done"])
sound("error-soft", "Soft error", "interface", "soft",
      "Gentle error tone; something is not right, without drama.", ["wrong options", "warnings in app mockups"], ["success"],
      "interface-sounds", "error_*.ogg", ["wrong"])
sound("question", "Question", "interface", "soft",
      "Curious, questioning tone.", ["asking the viewer", "a question appears"], ["answers"],
      "interface-sounds", "question_*.ogg", ["ask"])
sound("panel-open", "Panel open", "interface", "soft",
      "A window or panel opening.", ["windows opening", "menus unfolding", "zooming into a box"], ["closing"],
      "interface-sounds", "open_*.ogg", ["window"])
sound("panel-close", "Panel close", "interface", "soft",
      "A window or panel closing.", ["windows closing", "menus folding away"], ["opening"],
      "interface-sounds", "close_*.ogg", ["window"])
sound("expand", "Expand", "interface", "soft",
      "Something growing to fill the screen.", ["boxes growing", "zooming a card"], ["shrinking"],
      "interface-sounds", "maximize_*.ogg", ["grow"])
sound("collapse", "Collapse", "interface", "soft",
      "Something shrinking away.", ["boxes shrinking", "minimizing"], ["growing"],
      "interface-sounds", "minimize_*.ogg", ["shrink"])
sound("drop", "Drop", "interface", "soft",
      "An item dropped into place.", ["drag and drop", "pieces fitting", "placing items"], ["big impacts"],
      "interface-sounds", "drop_*.ogg", ["place"])
sound("scroll", "Scroll", "interface", "soft",
      "A list scrolling.", ["scrolling lists", "feeds", "timelines moving"], ["emphasis"],
      "interface-sounds", "scroll_*.ogg", ["list"])
sound("glass-ping", "Glass ping", "interface", "soft",
      "Bright glassy ping.", ["notifications", "highlights", "clean tech topics"], ["heavy moments"],
      "interface-sounds", "glass_*.ogg", ["ping", "bright"])
sound("toggle", "Toggle", "interface", "soft",
      "Recorded toggle switch.", ["checkboxes", "toggles"], ["emphasis"],
      "interface-sounds", "toggle_*.ogg", ["switch"])
sound("pluck", "Pluck", "interface", "soft",
      "Short plucked tone.", ["playful appearances", "bullets"], ["serious topics"],
      "interface-sounds", "pluck_*.ogg", ["playful"])

# ---- impacts (recorded)
sound("punch", "Punch", "impact", "hard",
      "A solid punch.", ["hits", "conflict", "a word landing hard"], ["calm topics"],
      "impact-sounds", "impactPunch_*.ogg", ["fight", "hit"])
sound("soft-thump", "Soft thump", "impact", "soft",
      "Soft, padded thump.", ["things landing softly", "pillows", "gentle emphasis"], ["sharp moments"],
      "impact-sounds", "impactSoft_*.ogg", ["pad", "land"])
sound("tap", "Tap", "impact", "soft",
      "Light tap on a surface.", ["tapping", "light touches", "small emphasis"], ["big moments"],
      "impact-sounds", "impactGeneric_light_*.ogg", ["touch"])
sound("bell-hit", "Bell hit", "impact", "hard",
      "A heavy bell struck once.", ["round starts", "alarms", "time's up"], ["quiet scenes"],
      "impact-sounds", "impactBell_heavy_*.ogg", ["bell", "ring"])

# ---- real world (recorded)
for surface in ("concrete", "wood", "grass", "snow", "carpet"):
    sound(f"footstep-{surface}", f"Footstep on {surface}", "real-world", "soft",
          f"One footstep on {surface}; repeat takes for walking.", ["walking", "someone arriving", "journeys"],
          ["fast action"], "impact-sounds", f"footstep_{surface}_*.ogg", ["walk", surface])
for material, label in (("Glass", "glass"), ("Metal", "metal"), ("Wood", "wood"), ("Plate", "ceramic")):
    for weight in ("light", "heavy"):
        sound(f"{label}-hit-{weight}", f"{label.title()} hit ({weight})", "real-world",
              "soft" if weight == "light" else "medium",
              f"{'Light' if weight == 'light' else 'Heavy'} hit on {label}.",
              [f"{label} objects", "materials", "things knocking together"], ["unrelated scenes"],
              "impact-sounds", f"impact{material}_{weight}_*.ogg", [label, "hit"])
sound("page-turn", "Page turn", "writing", "soft",
      "A book page turning.", ["turning pages", "history", "reading", "new chapter"], ["tech scenes"],
      "rpg-audio", "bookFlip*.ogg", ["book", "paper"])
sound("book-open", "Book open", "writing", "soft",
      "A book opening.", ["opening a story", "studying"], ["endings"],
      "rpg-audio", "bookOpen*.ogg", ["book"])
sound("book-close", "Book close", "writing", "soft",
      "A book closing.", ["endings", "summaries"], ["openings"],
      "rpg-audio", "bookClose*.ogg", ["book"])
sound("book-place", "Book down", "writing", "soft",
      "A book put down on a table.", ["placing documents", "evidence"], ["fast action"],
      "rpg-audio", "bookPlace*.ogg", ["book"])
sound("cloth", "Cloth", "real-world", "soft",
      "Cloth rustling.", ["clothes", "bags", "people moving"], ["machines"],
      "rpg-audio", "cloth?.ogg", ["fabric"])
sound("door-open", "Door open", "real-world", "soft",
      "A wooden door opening.", ["entering", "new places", "opportunities"], ["sci-fi"],
      "rpg-audio", "doorOpen*.ogg", ["door"])
sound("door-close", "Door close", "real-world", "medium",
      "A wooden door closing.", ["leaving", "endings", "shutting out"], ["sci-fi"],
      "rpg-audio", "doorClose*.ogg", ["door"])
sound("creak", "Creak", "real-world", "soft",
      "Wood creaking.", ["old places", "suspense", "something giving way"], ["modern tech"],
      "rpg-audio", "creak*.ogg", ["wood", "old"])
sound("coins", "Coins", "real-world", "soft",
      "A handful of coins.", ["money", "prices", "economics"], ["unrelated scenes"],
      "rpg-audio", "handleCoins*.ogg", ["money"])
sound("latch", "Latch", "real-world", "soft",
      "A metal latch or lock clicking.", ["locks", "security", "closing a case"], ["soft scenes"],
      "rpg-audio", "metal[CL]*.ogg", ["lock", "metal"])
sound("card-place", "Card place", "real-world", "soft",
      "A playing card placed down.", ["cards", "laying out options", "games"], ["serious topics"],
      "casino-audio", "card-place-*.ogg", ["card"])
sound("card-slide", "Card slide", "real-world", "soft",
      "A card sliding across a table.", ["sliding cards or items in", "dealing"], ["big moments"],
      "casino-audio", "card-slide-*.ogg", ["card", "slide"])
sound("dice-throw", "Dice throw", "real-world", "soft",
      "Dice thrown and rolling.", ["chance", "probability", "games"], ["certainty"],
      "casino-audio", "dice-throw-*.ogg", ["dice", "chance"])
sound("chips-stack", "Chips stack", "real-world", "soft",
      "Plastic chips stacking.", ["counting", "stacking up", "betting"], ["serious topics"],
      "casino-audio", "chips-stack-*.ogg", ["stack"])

# ---- tech and sci-fi (recorded and designed)
sound("laser", "Laser", "tech", "medium",
      "Sci-fi laser shot.", ["lasers", "space battles", "beams"], ["realistic scenes"],
      "sci-fi-sounds", "laserSmall_*.ogg", ["sci-fi", "beam"])
sound("laser-large", "Large laser", "tech", "hard",
      "Big sci-fi laser blast.", ["powerful beams", "weapons", "energy"], ["calm scenes"],
      "sci-fi-sounds", "laserLarge_*.ogg", ["sci-fi", "beam"])
sound("laser-retro", "Retro laser", "tech", "medium",
      "8-bit style laser.", ["retro games", "pixel art", "nostalgia"], ["serious topics"],
      "sci-fi-sounds", "laserRetro_*.ogg", ["retro", "8-bit"])
sound("force-field", "Force field", "tech", "medium",
      "Humming energy shield.", ["shields", "barriers", "energy"], ["natural scenes"],
      "sci-fi-sounds", "forceField_*.ogg", ["energy", "sci-fi"])
sound("explosion", "Explosion", "impact", "hard",
      "Crunchy explosion.", ["explosions", "destruction", "big events"], ["calm topics"],
      "sci-fi-sounds", "explosionCrunch_*.ogg", ["blast", "boom"])
sound("explosion-deep", "Deep explosion", "impact", "hard",
      "Deep, low explosion.", ["huge blasts", "space", "big turning points"], ["small moments"],
      "sci-fi-sounds", "lowFrequency_explosion_*.ogg", ["blast", "bass"])
sound("thruster", "Thruster", "tech", "medium",
      "Rocket thruster firing.", ["rockets", "launches", "acceleration"], ["quiet scenes"],
      "sci-fi-sounds", "thrusterFire_*.ogg", ["rocket", "space"])
sound("sci-fi-door", "Sci-fi door", "tech", "medium",
      "Sliding spaceship door.", ["entering a lab", "futuristic places"], ["historical topics"],
      "sci-fi-sounds", "doorOpen_*.ogg", ["door", "sci-fi"])
sound("computer-noise", "Computer noise", "tech", "soft",
      "Busy computer processing chatter.", ["computers working", "data", "AI thinking"], ["nature"],
      "sci-fi-sounds", "computerNoise_*.ogg", ["computer", "data"])
sound("engine-hum", "Engine hum", "tech", "soft",
      "Spaceship engine hum.", ["spaceships", "machines running", "travel"], ["quiet nature"],
      "sci-fi-sounds", "spaceEngineLow_*.ogg", ["engine", "space"])
sound("power-up-retro", "Retro power up", "comedic", "medium",
      "8-bit power-up jingle.", ["levelling up", "game topics", "achievements"], ["serious topics"],
      "digital-audio", "powerUp*.ogg", ["retro", "8-bit", "game"])
sound("phaser-up", "Phaser up", "tech", "medium",
      "Rising digital phaser.", ["energy rising", "activation", "retro tech"], ["calm scenes"],
      "digital-audio", "phaserUp*.ogg", ["retro", "rise"])
sound("phaser-down", "Phaser down", "tech", "medium",
      "Falling digital phaser.", ["energy dropping", "deactivation"], ["openings"],
      "digital-audio", "phaserDown*.ogg", ["retro", "fall"])
sound("digital-zap", "Digital zap", "tech", "medium",
      "Short digital zap.", ["digital hits", "teleports", "retro effects"], ["realistic scenes"],
      "digital-audio", "zap[0-9]*.ogg", ["retro", "zap"])


def pick(paths: list[Path], n: int = 5) -> list[Path]:
    """Up to n takes, spread across the available ones."""
    if len(paths) <= n:
        return paths
    idx = np.linspace(0, len(paths) - 1, n).round().astype(int)
    return [paths[i] for i in idx]


def load(path: Path) -> np.ndarray:
    out = subprocess.run([audio.ffmpeg(), "-nostdin", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "2",
                          "-ar", str(sfxgen.SR), "-af", "aresample=resampler=soxr", "-"],
                         capture_output=True, timeout=300)
    if out.returncode != 0:
        out = subprocess.run([audio.ffmpeg(), "-nostdin", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "2",
                              "-ar", str(sfxgen.SR), "-"], capture_output=True, timeout=300)
    return np.frombuffer(out.stdout, np.float32).reshape(-1, 2).astype(float)


def hit_point(x: np.ndarray) -> float:
    """The loudest 5 ms moment: where the sound lands."""
    w = int(0.005 * sfxgen.SR)
    e = np.sqrt(np.convolve(np.mean(x ** 2, axis=1), np.ones(w) / w, mode="same"))
    return float(np.argmax(e) / sfxgen.SR)


def build(entry: dict, src: Path) -> int:
    paths = sorted((src / entry["pack"]).glob(entry["pattern"]))
    paths = [p for p in paths if not p.stem.lower().startswith("preview")]
    if not paths:
        raise SystemExit(f"{entry['id']}: no files match {entry['pack']}/{entry['pattern']}")
    folder = OUT / entry["id"]
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    # Kenney often ships near copies; keep only takes that sound different
    # (sfxlib.same_take), trying the files in a spread-out order.
    order = pick(paths) + [p for p in paths if p not in pick(paths)]
    kept: list[dict] = []  # {"tmp", "fp", "hit", "original", "variation", "x"}
    for p in order:
        if len(kept) == sfxlib.MAX_TAKES:
            break
        x = load(p)
        tmp = folder / f"_take{len(kept) + 1}-{p.stem}.flac"
        mono = np.allclose(x[:, 0], x[:, 1], atol=1e-3)
        info = sfxgen.finish(sfxgen.Sound(x, hit_point(x)), tmp, mono=mono, fade_power=3.0)
        fp = sfxlib.fingerprint(tmp, info["hit_at"])
        if any(sfxlib.same_take(fp, k["fp"]) for k in kept):
            tmp.unlink()
            continue
        kept.append({"tmp": tmp, "fp": fp, "hit": info["hit_at"], "original": f"{entry['pack']}/{p.name}",
                     "variation": None, "x": x, "mono": mono})
    # Fewer than 3 different recordings: add the same recording performed
    # a little faster or slower and brighter or darker (sfxgen.vary).
    originals = list(kept)
    for slot in range(2, len(sfxgen.VARIATIONS) + 1):
        for base in originals:
            if len(kept) >= 3:
                break
            snd, variation = sfxgen.vary(sfxgen.Sound(base["x"], hit_point(base["x"])), slot)
            tmp = folder / f"_var{slot}-{len(kept)}.flac"
            info = sfxgen.finish(snd, tmp, mono=base["mono"], fade_power=3.0)
            fp = sfxlib.fingerprint(tmp, info["hit_at"])
            if any(sfxlib.same_take(fp, k["fp"]) for k in kept):
                tmp.unlink()
                continue
            kept.append({"tmp": tmp, "fp": fp, "hit": info["hit_at"], "original": base["original"],
                         "variation": variation, "x": None, "mono": base["mono"]})
    files = []
    for i, k in enumerate(kept, 1):
        out = folder / f"{entry['id']}-{i}.flac"
        k["tmp"].rename(out)
        item = {"file": out.name, **sfxlib.measure(out).to_config(), "hit_at": k["hit"], "original": k["original"]}
        if k["variation"]:
            item["variation"] = k["variation"]
        files.append(item)
    data = {
        "schema_version": 1, "id": entry["id"], "type": "sfx", "name": entry["name"],
        "description": entry["description"], "category": entry["category"], "intensity": entry["intensity"],
        "loop": False, "tags": entry["tags"], "best_for": entry["best_for"], "avoid_for": entry["avoid_for"],
        "files": files,
        "license": {"id": "CC0-1.0", "file": "../../LICENSE-kenney.txt",
                    "source": f"https://kenney.nl/assets/{entry['pack']}", "author": "Kenney (www.kenney.nl)"},
    }
    with open(folder / "resource.yaml", "w", encoding="utf-8", newline="\n") as fh:
        fh.write(f"# {entry['name']}: part of the Tuhin Studio core pack. From Kenney's "
                 f"{entry['pack']} (CC0), converted to the pack standard.\n")
        yaml.safe_dump(data, fh, sort_keys=False, allow_unicode=True, width=100)
    return len(files)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("source", help="folder with the unpacked Kenney packs")
    ap.add_argument("--only", help="comma-separated ids")
    args = ap.parse_args()
    src = Path(args.source)
    lic = src / "impact-sounds" / "License.txt"
    if lic.is_file():
        LICENSE_COPY.write_text(
            "Sounds in this pack whose license file is this file come from Kenney (www.kenney.nl),\n"
            "converted to the pack standard (48 kHz FLAC, trimmed, faded, peak -1 dBFS).\n"
            "Kenney's license text, as shipped with the packs:\n\n" + lic.read_text(encoding="utf-8", errors="replace"),
            encoding="utf-8")
    wanted = set(args.only.split(",")) if args.only else None
    total = 0
    for entry in S:
        if wanted and entry["id"] not in wanted:
            continue
        total += build(entry, src)
        print("made", entry["id"], flush=True)
    print(f"{total} takes")


if __name__ == "__main__":
    main()
