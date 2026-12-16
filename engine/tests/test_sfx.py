"""Tests for sound effects in the library: generating, measuring, checking.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

from pathlib import Path

import numpy as np
import pytest
import yaml

from tuhinstudio import audio, library, sfxgen, sfxlib

pytestmark = pytest.mark.skipif(not audio.system.which("ffmpeg"), reason="needs FFmpeg")


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("TUHIN_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("TUHIN_LIBRARY", raising=False)


def make_pack(root: Path) -> Path:
    (root / "core").mkdir(parents=True)
    (root / "core" / "pack.yaml").write_text(yaml.safe_dump(
        {"id": "core", "name": "Test", "version": "0.1.0", "license": "open"}), encoding="utf-8")
    return root / "core"


def add_sound(pack: Path, sid: str, sounds: list, loop=False, **extra) -> Path:
    folder = pack / "sfx" / sid
    files = []
    for i, snd in enumerate(sounds, 1):
        path = folder / f"{sid}-{i}.flac"
        info = sfxgen.finish(snd, path)
        item = {"file": path.name, **sfxlib.measure(path).to_config()}
        if not loop:
            item["hit_at"] = info["hit_at"]
        files.append(item)
    data = {"id": sid, "type": "sfx", "name": sid.title(), "description": "test", "category": "transition",
            "loop": loop, "files": files, "license": {"id": "CC0-1.0", "source": "test"}}
    data.update(extra)
    (folder / "resource.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    return folder


def errors(root):
    return [p.message for p in library.check(root=root)[1] if p.error]


def test_generated_sounds_pass_the_check(tmp_path):
    pack = make_pack(tmp_path / "lib")
    add_sound(pack, "whoosh", [sfxgen.vary(sfxgen.make("whoosh", s), v)[0] for s, v in ((1, 1), (2, 2), (3, 4))])
    add_sound(pack, "drone", [sfxgen.make("drone", 1, dur=4.0)], loop=True, category="tension")
    assert errors(tmp_path / "lib") == []
    res = library.load("sfx", root=tmp_path / "lib")
    whoosh = next(r for r in res if r.id == "whoosh")
    for item in whoosh.data["files"]:
        assert 0.1 < item["hit_at"] < item["duration"]  # the pass is inside the sound
        assert item["peak"] == pytest.approx(-1.0, abs=0.2)
        assert item["loudness"] is not None


def test_check_finds_broken_sounds(tmp_path):
    pack = make_pack(tmp_path / "lib")
    folder = add_sound(pack, "bad", [sfxgen.make("pop", 1)] * 3)
    # Overwrite one take with a sound that starts late, clips and stops dead.
    x = np.concatenate([np.zeros(4800), np.sin(np.arange(9600) / 5) * 1.0])
    raw = folder / "raw.f32"
    np.stack([x, x], 1).astype(np.float32).tofile(raw)
    import subprocess

    subprocess.run([audio.ffmpeg(), "-v", "error", "-y", "-f", "f32le", "-ar", "48000", "-ac", "2", "-i", str(raw),
                    "-c:a", "flac", str(folder / "bad-1.flac")], check=True)
    raw.unlink()
    # A loop whose end jumps back to the start.
    t = np.arange(48000) / 48000
    looped = sfxgen.Sound(np.stack([np.sin(2 * np.pi * 101.3 * t)] * 2, 1) * 0.5, None, loop=True)
    add_sound(pack, "bad-loop", [looped], loop=True, category="tension")
    text = "\n".join(errors(tmp_path / "lib"))
    assert "starts after 100 ms of silence" in text
    assert "peaks at" in text
    assert "ends abruptly" in text
    assert "`duration` says" in text  # the config no longer matches the file
    assert "would click" in text


def test_hit_point_and_missing_fields(tmp_path):
    pack = make_pack(tmp_path / "lib")
    folder = add_sound(pack, "riser", [sfxgen.make("riser", 1, dur=2.0)] * 3, category="build")
    data = yaml.safe_load((folder / "resource.yaml").read_text(encoding="utf-8"))
    # A riser lands at its end.
    assert data["files"][0]["hit_at"] == pytest.approx(data["files"][0]["duration"], abs=0.03)
    data["files"][0]["hit_at"] = 99
    del data["files"][1]["hit_at"]
    data["category"] = "noise"
    (folder / "resource.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    text = "\n".join(errors(tmp_path / "lib"))
    assert "outside the sound" in text and "`hit_at` (where the sound lands" in text
    assert "`category` must be one of" in text


def test_reel_and_cue_sheet(tmp_path):
    pack = make_pack(tmp_path / "lib")
    add_sound(pack, "pop", [sfxgen.make("pop", s) for s in (1, 2)])
    sounds = library.load("sfx", root=tmp_path / "lib")
    path, cues = sfxlib.reel(sounds, tmp_path / "reel.mp3")
    assert path.is_file() and [c["take"] for c in cues] == [1, 2]
    assert cues[1]["time"] > cues[0]["time"]
    assert audio.probe(path).duration > 1.0


def test_every_recipe_makes_sound():
    for name in sfxgen.RECIPES:
        params = {"dur": 3.0} if name == "drone" else {}
        snd = sfxgen.make(name, 7, **params)
        assert snd.x.ndim == 2 and snd.x.shape[1] == 2 and len(snd.x) > 100, name
        assert np.isfinite(snd.x).all() and np.abs(snd.x).max() > 0.01, name


def test_duplicate_takes_are_found(tmp_path):
    pack = make_pack(tmp_path / "lib")
    pop = sfxgen.make("pop", 1)
    add_sound(pack, "copies", [pop, pop, sfxgen.vary(pop, 2)[0]])
    text = "\n".join(errors(tmp_path / "lib"))
    assert "copies-2.flac sounds the same as copies-1.flac" in text
    assert "copies-3.flac sounds the same" not in text  # a varied take is a different performance


def test_finish_leaves_the_sound_unchanged(tmp_path):
    pop = sfxgen.make("pop", 1)
    before = pop.x.copy()
    first = sfxgen.finish(pop, tmp_path / "a.flac")
    assert np.array_equal(pop.x, before)
    assert sfxgen.finish(pop, tmp_path / "b.flac") == first


def test_vary_is_a_real_repeat():
    snd = sfxgen.make("boing", 1)
    assert sfxgen.vary(snd, 1)[0] is snd  # take 1 is the sound as designed
    faster, info = sfxgen.vary(snd, 2)
    assert info == {"speed": 1.07, "brightness_db": 3.0}
    assert len(faster.x) == pytest.approx(len(snd.x) / 1.07, abs=2)
    assert faster.hit_at == pytest.approx(snd.hit_at / 1.07)
    loop = sfxgen.make("drone", 1, dur=3.0)
    assert sfxgen.vary(loop, 3)[0] is loop  # loops are never varied
