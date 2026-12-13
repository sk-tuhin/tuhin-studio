"""Tests for the engine skeleton. Part of Tuhin Studio by SK Tuhin Islam. MIT License."""

import json

import pytest
import yaml

from tuhinstudio import __version__, cli, config, quality, system
from tuhinstudio.workspace import PROJECT_FILE, init_workspace, sync_folder_warning


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("TUHIN_HOME", str(tmp_path / "home"))
    for var in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        monkeypatch.delenv(var, raising=False)


def test_version(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_init_creates_workspace(tmp_path):
    ws = tmp_path / "My Workspace"
    result = init_workspace(ws)
    assert not result.existing
    project = yaml.safe_load((ws / PROJECT_FILE).read_text(encoding="utf-8"))
    assert project["name"] == "My Workspace"
    assert project["theme"]["font"] == "Inter"
    # No doctor run yet: a safe 1080p default, never a hard-coded 4K.
    assert project["output"]["final"] == {"width": 1920, "height": 1080, "fps": 30}
    registry = json.loads((ws / "resources" / "registry.json").read_text(encoding="utf-8"))
    assert registry == {"schema_version": 1, "assets": []}
    assert (ws / "resources" / "ai_generated" / "inbox").is_dir()
    assert (ws / "videos").is_dir()


def test_init_never_overwrites(tmp_path):
    ws = tmp_path / "ws"
    init_workspace(ws)
    (ws / PROJECT_FILE).write_text("name: custom\n", encoding="utf-8")
    (ws / "references").rmdir()
    result = init_workspace(ws)
    assert result.existing
    assert result.created == ["references/"]
    assert (ws / PROJECT_FILE).read_text(encoding="utf-8") == "name: custom\n"


def test_init_cli_sets_default_once(tmp_path, capsys):
    first, second = tmp_path / "a", tmp_path / "b"
    assert cli.main(["init", str(first), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["default_workspace"] is True
    assert cli.main(["init", str(second), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["default_workspace"] is False
    assert config.load_config()["workspace"] == str(first.resolve())
    assert cli.main(["init", str(second), "--make-default", "--json"]) == 0
    assert config.load_config()["workspace"] == str(second.resolve())


def test_config_merge_and_env_template():
    config.update_config({"render": {"preview": {"fps": 15}}})
    config.update_config({"render": {"final": {"fps": 30}}})
    data = config.load_config()
    assert data["render"] == {"preview": {"fps": 15}, "final": {"fps": 30}}
    assert data["schema_version"] == 1
    assert "PIXABAY_API_KEY" in config.env_path().read_text(encoding="utf-8")


def test_sync_folder_warning(tmp_path):
    assert sync_folder_warning(tmp_path / "OneDrive" / "Videos") is not None
    assert sync_folder_warning(tmp_path / "TuhinStudio") is None


def test_init_uses_saved_quality(tmp_path):
    config.update_config({"render": {"final": quality.FINALS["1440p"]}})
    ws = tmp_path / "ws"
    init_workspace(ws)
    project = yaml.safe_load((ws / PROJECT_FILE).read_text(encoding="utf-8"))
    assert project["output"]["final"] == {"width": 2560, "height": 1440, "fps": 30}


@pytest.mark.parametrize(
    ("minutes", "expected"),
    [(None, "1080p"), (3.3, "4k"), (10.0, "4k"), (18.0, "1440p"), (25.0, "1440p"), (60.0, "1080p")],
)
def test_recommend_final(minutes, expected):
    assert quality.recommend_final(minutes) == expected


def test_choose_render_keeps_user_choice():
    first = quality.choose_render(None, "1440p", "eevee", "small")
    assert first["final"] == quality.FINALS["1440p"]
    user = quality.choose_render(first, "1440p", "eevee", "small", final_override="4K")
    assert user["final"] == quality.FINALS["4k"]
    # A later run on a slower computer recommends 1080p but keeps the user's 4K.
    later = quality.choose_render(user, "1080p", "eevee", "small")
    assert later["final"] == quality.FINALS["4k"]


def test_choose_render_drops_old_queue_key():
    old = {"final": quality.FINALS["4k"], "final_queue": "overnight"}
    assert "final_queue" not in quality.choose_render(old, "4k", "eevee", "small")


def test_estimate_and_queue():
    assert quality.estimate_minutes(10.0, quality.FINALS["4k"]) == 10.0
    assert quality.estimate_minutes(10.0, quality.FINALS["1080p"]) == 2.5
    assert quality.queue_for(2.5) == "immediate"
    assert quality.queue_for(10.0) == "overnight"


def test_update_config_replace_removes_keys():
    config.update_config({"render": {"final": {"fps": 30}, "final_queue": "overnight"}})
    config.update_config({"render": {"final": {"fps": 30}}}, replace=("render",))
    assert "final_queue" not in config.load_config()["render"]


def test_font_catalog_matches_files():
    from tuhinstudio import fontlib

    fonts = fontlib.load_catalog()
    assert [f["family"] for f in fonts] == ["Inter", "JetBrains Mono", "Source Serif 4", "Caveat"]
    assert fontlib.missing_files() == []
    for f in fonts:
        assert (fontlib.FONTS_DIR / f["license_file"]).is_file()
        assert f["license"] == "OFL-1.1"
        for key in ("style", "mood", "best_for", "languages", "weights"):
            assert f[key], f"{f['id']} has no {key}"


def test_fonts_list_json(capsys):
    assert cli.main(["fonts", "list", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert {f["id"] for f in data["fonts"]} == {"inter", "jetbrains-mono", "source-serif-4", "caveat"}


def test_pyproject_lists_direct_libraries_with_upper_bounds():
    import tomllib
    from pathlib import Path

    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    deps = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["dependencies"]
    names = {d.split(">")[0].split("<")[0].split("=")[0].strip() for d in deps}
    assert {"manim", "manimpango", "faster-whisper", "pydub", "srt", "pillow", "numpy", "pyyaml"} <= names
    assert all("<" in d for d in deps), "every library needs a tested upper version limit"


@pytest.mark.parametrize(
    ("gpus", "ram", "expected"),
    [
        (["Intel(R) Graphics"], 32, "eevee"),
        (["NVIDIA GeForce RTX 4070"], 16, "cycles"),
        (["Apple M3 Pro"], 18, "cycles"),
        (["Apple M1"], 8, "eevee"),
    ],
)
def test_blender_renderer_choice(gpus, ram, expected):
    assert system.blender_renderer_for(gpus, ram) == expected
