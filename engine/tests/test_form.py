"""Tests for `tuhin form`: what the window says about a folder.

The window itself is opened by hand (it needs a person to click); here the
logic behind it is tested.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

import json
import shutil

import pytest

from tuhinstudio import cli, form, system, video
from tuhinstudio.workspace import init_workspace

from test_video import touch, write_wav

system.refresh_path()
needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg not installed")


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("TUHIN_HOME", str(tmp_path / "home"))


def test_folder_messages(tmp_path):
    assert not form.inspect_folder("", None).ok
    assert "does not exist" in form.inspect_folder(str(tmp_path / "nope"), None).message
    touch(tmp_path / "empty", "notes.txt")
    assert "No audio files" in form.inspect_folder(str(tmp_path / "empty"), None).message


def test_one_or_many_files_and_title_from_folder_name(tmp_path):
    touch(tmp_path / "time-dilation_2", "voice.wav")
    info = form.inspect_folder(f'"{tmp_path / "time-dilation_2"}"', None)  # pasted with quotes
    assert info.ok and info.audio_files == 1 and info.message == "1 audio file."
    assert info.suggested_title == "Time dilation 2"
    touch(tmp_path / "Voiceover", "01-hook.wav", "02-act1.mp3", "cover.png")
    info = form.inspect_folder(str(tmp_path / "Voiceover"), None)
    assert info.ok and info.audio_files == 2 and info.suggested_title is None  # generic name


@needs_ffmpeg
def test_existing_video_shows_its_title(tmp_path):
    init_workspace(tmp_path / "ws")
    vo = tmp_path / "Voiceover"
    write_wav(vo / "01-hook.wav", 1.5)
    video.create_video("My Video", vo, tmp_path / "ws")
    info = form.inspect_folder(str(vo), tmp_path / "ws")
    assert info.ok and info.existing_title == "My Video" and info.existing_video
    assert "will be updated" in info.message


def test_no_desktop_means_unavailable(monkeypatch, capsys):
    monkeypatch.setattr(form, "_has_display", lambda: False)
    assert cli.main(["form", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "unavailable"
