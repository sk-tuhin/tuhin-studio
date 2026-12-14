"""Tests for `tuhin status`. Part of Tuhin Studio by SK Tuhin Islam. MIT License."""

import json
import shutil

import pytest
import yaml

from tuhinstudio import align, cli, status, system, video
from tuhinstudio.workspace import init_workspace

from test_align import fake_whisper  # noqa: F401  (fixture)
from test_video import write_wav

system.refresh_path()
pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg not installed")


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("TUHIN_HOME", str(tmp_path / "home"))


@pytest.fixture
def made(tmp_path):
    init_workspace(tmp_path / "ws")
    vo = tmp_path / "vo"
    write_wav(vo / "01-hook.wav", 2.0)
    write_wav(vo / "02-closing.wav", 2.0, freq=330)
    r = video.create_video("Status Test", vo, tmp_path / "ws")
    return tmp_path / "ws", r.folder, vo


def test_status_walks_through_the_stages(made, fake_whisper):
    ws, folder, _ = made
    s = status.video_status(folder)
    assert s.stages["voiceover"] == "done" and s.stages["script"] == "not_done"
    assert s.next_step == "tuhin align" and "hook, closing" in s.next_why
    assert s.stages["plan"] == "later"

    align.align_video(folder, ws)
    s = status.video_status(folder)
    assert s.stages["script"] == "done" and s.next_step == "review"
    assert s.acts[0].words == 3 and s.acts[0].unsure_words == 1

    data = yaml.safe_load((folder / "video.yaml").read_text(encoding="utf-8"))
    shas = {a["id"]: a["sha256"] for a in data["acts"]}
    (folder / "corrections.yaml").write_text(yaml.safe_dump({"hook": {"sha256": shas["hook"], "words": []}}),
                                             encoding="utf-8")
    s = status.video_status(folder)
    assert s.stages["review"] == "partly" and "closing" in s.next_why
    (folder / "corrections.yaml").write_text(yaml.safe_dump(
        {k: {"sha256": v, "words": []} for k, v in shas.items()}), encoding="utf-8")
    s = status.video_status(folder)
    assert s.stages["review"] == "done" and s.next_step == "/sk-plan"
    text = status.format_status(s)
    assert "Word check" in text and "Next: /sk-plan." in text and "Visual plan" not in text


def test_status_finds_re_recorded_and_changed_audio(made):
    ws, folder, vo = made
    write_wav(vo / "02-closing.wav", 2.5, freq=500)  # re-recorded at the source
    s = status.video_status(folder)
    assert s.acts[1].voiceover == "re_recorded" and s.next_step == "/sk-new"
    write_wav(folder / "voiceover" / "01-hook.wav", 1.0, freq=900)  # copy inside the video changed
    assert status.video_status(folder).acts[0].voiceover == "copy_changed"


def test_status_when_original_folder_is_gone(made):
    ws, folder, vo = made
    shutil.rmtree(vo)
    s = status.video_status(folder)
    assert s.stages["voiceover"] == "done" and any("is gone" in n for n in s.notes)


def test_status_cli_one_and_many(made, tmp_path, capsys):
    ws, folder, _ = made
    assert cli.main(["status", "--workspace", str(ws), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["next"]["step"] == "tuhin align" and len(data["acts"]) == 2
    other = tmp_path / "other"
    write_wav(other / "talk.wav", 1.0)
    video.create_video("Second", other, ws)
    assert cli.main(["status", "--workspace", str(ws)]) == 0
    out = capsys.readouterr().out
    assert "001-status-test" in out and "002-second" in out
