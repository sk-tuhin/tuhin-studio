"""Tests for ready-made transitions: templates, settings, joining scenes.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

import subprocess
from pathlib import Path

import numpy as np
import pytest
import yaml

from tuhinstudio import audio, library, sfxgen, sfxlib, transitions

pytestmark = pytest.mark.skipif(not audio.system.which("ffmpeg"), reason="needs FFmpeg")

SIZE = dict(width=192, height=108, fps=10)


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("TUHIN_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("TUHIN_LIBRARY", raising=False)


@pytest.fixture
def lib(tmp_path):
    root = tmp_path / "lib"
    pack = root / "core"
    pack.mkdir(parents=True)
    (pack / "pack.yaml").write_text(yaml.safe_dump({"id": "core", "name": "T", "version": "0.1", "license": "open"}),
                                    encoding="utf-8")
    (pack / "LICENSE.txt").write_text("MIT", encoding="utf-8")
    # one sound for the transitions
    folder = pack / "sfx" / "whoosh"
    files = []
    for i in (1, 2, 3):
        path = folder / f"whoosh-{i}.flac"
        info = sfxgen.finish(sfxgen.vary(sfxgen.make("whoosh", i), [1, 2, 4][i - 1])[0], path)
        files.append({"file": path.name, **sfxlib.measure(path).to_config(), "hit_at": info["hit_at"]})
    (folder / "resource.yaml").write_text(yaml.safe_dump(
        {"id": "whoosh", "type": "sfx", "name": "Whoosh", "description": "t", "category": "transition",
         "files": files, "license": {"id": "CC0-1.0", "source": "test"}}), encoding="utf-8")
    for effect in transitions.EFFECTS:
        add(pack, effect, effect, sound={"id": "whoosh"} if effect == "whip" else None)
    return root


def add(pack: Path, id_: str, effect: str, defaults=None, sound=None, **extra):
    folder = pack / "transitions" / id_
    folder.mkdir(parents=True, exist_ok=True)
    data = {"id": id_, "type": "transition", "name": id_.title(), "description": "t", "family": "clean",
            "effect": effect, "defaults": defaults or ({} if effect == "cut" else {"duration": 0.5}),
            "use_for": ["x"], "avoid_for": ["y"], "license": {"id": "MIT", "file": "../../LICENSE.txt", "source": "t"}}
    if sound:
        data["sound"] = sound
    data.update(extra)
    (folder / "resource.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")


def scenes(tmp_path, root, seconds=1.5, **b_size):
    a = transitions.sample_scene(tmp_path / "a.mp4", "t", "A", (40, 90, 200), seconds=seconds, root=root, **SIZE)
    b = transitions.sample_scene(tmp_path / "b.mp4", "t", "B", (220, 110, 40), seconds=seconds, root=root,
                                 **(b_size or SIZE))
    return a, b


def test_templates_are_checked(lib):
    add(lib / "core", "broken", "spin", )
    add(lib / "core", "no-sound", "push", sound={"id": "missing"})
    add(lib / "core", "bad-direction", "push", defaults={"duration": 0.5, "direction": "sideways"})
    problems = [p.message for p in library.check(root=lib)[1] if p.error]
    text = "\n".join(problems)
    assert "`effect` must be one of" in text
    assert "sound 'missing' is not in the sound library" in text
    assert "direction must be one of" in text
    assert len(problems) == 3  # every other template is fine


def test_settings(lib):
    whip = transitions.find("whip", root=lib)
    opts = transitions.resolve(whip, {})
    assert opts["duration"] == 0.5 and opts["direction"] == "left" and opts["sound"]["id"] == "whoosh"
    opts = transitions.resolve(whip, {"duration": 0.8, "direction": "up", "sound": False})
    assert opts["duration"] == 0.8 and opts["direction"] == "up" and opts["sound"] is None
    assert transitions.resolve(transitions.find("dip", root=lib), {"color": "#ff8800"})["rgb"] == (255, 136, 0)
    for bad in ({"duration": 9}, {"direction": "sideways"}, {"speed": 2}, {"color": "red"}):
        with pytest.raises(transitions.TransitionError):
            transitions.resolve(whip if "color" not in bad else transitions.find("dip", root=lib), bad)
    with pytest.raises(transitions.TransitionError):
        transitions.find("nope", root=lib)


@pytest.mark.parametrize("effect", list(transitions.EFFECTS))
def test_every_effect_joins(tmp_path, lib, effect):
    a, b = scenes(tmp_path, lib)
    info = transitions.join(a, b, effect, tmp_path / "out.mp4", root=lib)
    clip = transitions.probe_clip(tmp_path / "out.mp4")
    expected = 3.0 - (0 if effect == "cut" else 0.5)
    assert (clip.width, clip.height) == (192, 108)
    assert clip.duration == pytest.approx(expected, abs=0.11)
    assert info["length"] == pytest.approx(expected, abs=0.01)
    assert clip.has_audio  # the scenes' own (silent) sound is kept


def test_sound_lands_on_the_change(tmp_path, lib):
    a, b = scenes(tmp_path, lib)
    a2 = tmp_path / "silent-a.mp4"  # scenes without sound: the transition's sound becomes the track
    b2 = tmp_path / "silent-b.mp4"
    for src, dst in ((a, a2), (b, b2)):
        subprocess.run([audio.ffmpeg(), "-v", "error", "-y", "-i", str(src), "-an", "-c", "copy", str(dst)], check=True)
    info = transitions.join(a2, b2, "whip", tmp_path / "out.mp4", root=lib)
    x = audio.decode(tmp_path / "out.mp4", 16000)
    loudest = np.argmax(np.abs(x)) / 16000
    assert info["sound"] == "whoosh"
    assert loudest == pytest.approx(info["change_at"], abs=0.12)
    assert len(x) / 16000 == pytest.approx(info["length"], abs=0.1)


def test_other_size_and_rate_are_fitted(tmp_path, lib):
    a, b = scenes(tmp_path, lib, width=320, height=240, fps=25)
    transitions.join(a, b, "whip", tmp_path / "out.mp4", root=lib, direction="down")
    clip = transitions.probe_clip(tmp_path / "out.mp4")
    assert (clip.width, clip.height, round(clip.fps)) == (192, 108, 10)


def test_scenes_shorter_than_the_transition(tmp_path, lib):
    a, b = scenes(tmp_path, lib, seconds=0.4)
    with pytest.raises(transitions.TransitionError, match="longer than the transition"):
        transitions.join(a, b, "crossfade", tmp_path / "out.mp4", root=lib)


def test_whip_frames_keep_size_in_every_direction():
    a = np.zeros((60, 80, 3), np.uint8)
    b = np.full((60, 80, 3), 255, np.uint8)
    for d in transitions.DIRS4:
        for p in (0.05, 0.5, 0.95):
            f = transitions._whip(a, b, p, {"direction": d, "frames": 10, "blur": 1.0}, 0)
            assert f.shape == a.shape and f.dtype == np.uint8
    # half-way the new scene has come in from the right when moving left
    mid = transitions._whip(a, b, 0.5, {"direction": "left", "frames": 10, "blur": 0.0}, 0)
    assert mid[:, -5:].mean() > 200 and mid[:, :5].mean() < 50
