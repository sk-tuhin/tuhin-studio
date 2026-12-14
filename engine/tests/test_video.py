"""Tests for act order, audio checks and `tuhin new`.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

import json
import shutil
import wave
from pathlib import Path

import numpy as np
import pytest
import yaml

from tuhinstudio import acts, audio, cli, system, video
from tuhinstudio.workspace import init_workspace

system.refresh_path()
needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg not installed")


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("TUHIN_HOME", str(tmp_path / "home"))


def touch(folder: Path, *names: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for n in names:
        (folder / n).write_bytes(b"x")
    return folder


def write_wav(path: Path, seconds: float = 2.0, rate: int = 48000, lead: float = 0.0,
              level: float = 0.3, clip_at: float | None = None, freq: float = 220.0) -> Path:
    """A tone (stand-in for a voice) with optional leading silence and a clipped spot."""
    path.parent.mkdir(parents=True, exist_ok=True)
    t = np.arange(int(seconds * rate)) / rate
    x = level * np.sin(2 * np.pi * freq * t)
    x[t < lead] = 0.0
    if clip_at is not None:
        spot = (t >= clip_at) & (t < clip_at + 0.05)
        x[spot] = np.sign(np.sin(2 * np.pi * freq * t[spot]))  # full-scale square wave = clipping
    pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return path


# ---------- act order ----------

def ids(scan):
    return [a.id for a in scan.acts]


def test_numbers_set_the_order_numerically(tmp_path):
    folder = touch(tmp_path / "vo", "10-closing.wav", "2-act1.mp3", "1-hook.m4a", "notes.txt", "desktop.ini")
    scan = acts.scan(folder)
    assert scan.ok and scan.rule == "numbers"
    assert ids(scan) == ["hook", "act1", "closing"]
    assert scan.ignored == ["notes.txt"]  # system files are not even listed
    assert [p.kind for p in scan.problems] == ["gap"]  # 3–9 missing: a note, not a blocker


@pytest.mark.parametrize("name", ["01-hook.wav", "01_hook.wav", "1 Hook.wav", "01 - Hook.wav", "01.Hook.wav"])
def test_tolerated_name_styles(tmp_path, name):
    folder = touch(tmp_path / "vo", name, "02-act1.wav")
    assert ids(acts.scan(folder)) == ["hook", "act1"]


def test_number_without_name_gets_act_id(tmp_path):
    folder = touch(tmp_path / "vo", "01.wav", "02.wav")
    assert ids(acts.scan(folder)) == ["act1", "act2"]


def test_classic_names_without_numbers(tmp_path):
    folder = touch(tmp_path / "vo", "closing.wav", "act2.wav", "hook.wav", "act10.wav", "act1.wav")
    scan = acts.scan(folder)
    assert scan.rule == "classic"
    assert ids(scan) == ["hook", "act1", "act2", "act10", "closing"]


def test_unknown_order_asks(tmp_path):
    folder = touch(tmp_path / "vo", "intro-take.wav", "middle.wav", "end.wav")
    scan = acts.scan(folder)
    assert not scan.ok and scan.rule == "undecided" and scan.acts == []
    assert scan.problems[0].kind == "unknown_order"


def test_mixed_names_ask(tmp_path):
    folder = touch(tmp_path / "vo", "01-hook.wav", "closing.wav")
    assert acts.scan(folder).problems[0].kind == "mixed_names"


def test_duplicate_number_asks(tmp_path):
    folder = touch(tmp_path / "vo", "01-hook.wav", "03-act2.wav", "03-act2-take2.wav", "02-act1.wav")
    scan = acts.scan(folder)
    assert not scan.ok
    p = scan.problems[0]
    assert p.kind == "duplicate_number" and p.files == ["03-act2.wav", "03-act2-take2.wav"]


def test_duplicate_id_asks(tmp_path):
    folder = touch(tmp_path / "vo", "01-intro.wav", "02-Intro.mp3")
    scan = acts.scan(folder)
    assert not scan.ok and scan.problems[0].kind == "duplicate_id"


def test_given_order_overrides_and_can_leave_files_out(tmp_path):
    folder = touch(tmp_path / "vo", "01-hook.wav", "03-act2.wav", "03-act2-take2.wav", "02-act1.wav")
    scan = acts.scan(folder, ["01-hook.wav", "02-act1.wav", "03-act2-take2.wav"])
    assert scan.ok and scan.rule == "given"
    assert ids(scan) == ["hook", "act1", "act2-take2"]
    assert scan.problems[0].kind == "order_left_out" and scan.problems[0].files == ["03-act2.wav"]
    bad = acts.scan(folder, ["01-hook.wav", "missing.wav"])
    assert not bad.ok and bad.problems[0].kind == "order_unknown_file"


def test_single_file_and_single_file_folder(tmp_path):
    folder = touch(tmp_path / "vo", "01.wav")
    assert ids(acts.scan(folder)) == ["main"]
    assert ids(acts.scan(folder / "01.wav")) == ["main"]
    other = touch(tmp_path / "b", "My Talk.mp3")
    assert ids(acts.scan(other)) == ["my-talk"]


def test_empty_and_missing(tmp_path):
    assert acts.scan(touch(tmp_path / "e", "a.txt")).problems[0].kind == "no_audio"
    assert acts.scan(tmp_path / "nope").problems[0].kind == "not_found"


def test_slug():
    assert acts.slug("  Why ChatGPT is NOT an Agent?! ") == "why-chatgpt-is-not-an-agent"
    assert acts.slug("টাইম") == ""


def test_suggest_title(tmp_path):
    assert video.suggest_title(tmp_path / "time-dilation_2") == "Time dilation 2"
    assert video.suggest_title(tmp_path / "Voiceover") is None


# ---------- audio quality ----------

@needs_ffmpeg
def test_quality_clean_file(tmp_path):
    q = audio.check_quality(write_wav(tmp_path / "a.wav", seconds=3))
    assert q.ok and q.notes == [] and q.clipping == []
    assert q.sample_rate == 48000 and abs(q.duration - 3) < 0.01


@needs_ffmpeg
def test_quality_finds_clipping_and_silence(tmp_path):
    q = audio.check_quality(write_wav(tmp_path / "a.wav", seconds=6, lead=2.5, clip_at=4.0, rate=22050))
    assert q.ok
    assert len(q.clipping) == 1 and abs(q.clipping[0][0] - 4.0) < 0.02
    assert abs(q.lead_silence - 2.5) < 0.02
    text = " ".join(q.notes)
    assert "Clipping" in text and "0:04" in text and "silence before" in text and "22.05 kHz" in text


@needs_ffmpeg
def test_quality_silent_file_is_unusable(tmp_path):
    q = audio.check_quality(write_wav(tmp_path / "a.wav", seconds=2, lead=5))
    assert not q.ok


@needs_ffmpeg
def test_decode_gives_16k_mono(tmp_path):
    x = audio.decode(write_wav(tmp_path / "a.wav", seconds=2))
    assert x.dtype == np.float32 and abs(len(x) - 32000) <= 1


# ---------- tuhin new ----------

@pytest.fixture
def ws(tmp_path):
    init_workspace(tmp_path / "ws")
    return tmp_path / "ws"


@pytest.fixture
def vo(tmp_path):
    folder = tmp_path / "Voiceover"
    write_wav(folder / "01-hook.wav", 1.5)
    write_wav(folder / "02-act1.wav", 2.5, freq=330)
    write_wav(folder / "03-closing.wav", 1.2, freq=440)
    return folder


@needs_ffmpeg
def test_new_creates_video(ws, vo):
    r = video.create_video("Why ChatGPT is not an agent", vo, ws)
    assert r.folder == ws / "videos" / "001-why-chatgpt-is-not-an-agent"
    data = yaml.safe_load((r.folder / "video.yaml").read_text(encoding="utf-8"))
    assert [a["id"] for a in data["acts"]] == ["hook", "act1", "closing"]
    assert data["order_rule"] == "numbers" and data["status"] == "new"
    for a in data["acts"]:
        copy = r.folder / a["file"]
        assert audio.sha256(copy) == a["sha256"] == audio.sha256(vo / a["source_name"])
    for sub in video.FOLDERS:
        assert (r.folder / sub).is_dir()
    assert json.loads((r.folder / "sk.lock.json").read_text())["engine"]
    assert "3 acts (hook, act1, closing)" in (r.folder / "CHANGELOG.md").read_text(encoding="utf-8")
    assert not [p for p in (ws / "videos").iterdir() if p.name.startswith(".new-")]


@needs_ffmpeg
def test_new_again_finds_the_same_video(ws, vo):
    first = video.create_video("Title", vo, ws)
    again = video.create_video("Other title", vo, ws)
    assert again.existing and again.folder == first.folder and again.changed == []
    assert again.notes == ["Nothing changed since the video was created."]
    assert len([p for p in (ws / "videos").iterdir() if p.is_dir()]) == 1


@needs_ffmpeg
def test_new_again_refreshes_only_changed_audio(ws, vo):
    first = video.create_video("Title", vo, ws)
    write_wav(vo / "02-act1.wav", 3.0, freq=500)  # act re-recorded
    again = video.create_video(None, vo, ws)
    assert again.changed == ["act1"]
    data = yaml.safe_load((first.folder / "video.yaml").read_text(encoding="utf-8"))
    act1 = data["acts"][1]
    assert abs(act1["duration"] - 3.0) < 0.01
    assert audio.sha256(first.folder / act1["file"]) == audio.sha256(vo / "02-act1.wav")
    assert "new audio for act1" in (first.folder / "CHANGELOG.md").read_text(encoding="utf-8")


@needs_ffmpeg
def test_new_again_with_added_file_needs_order(ws, vo):
    video.create_video("Title", vo, ws)
    write_wav(vo / "04-bonus.wav", 1.0)
    again = video.create_video(None, vo, ws)
    assert not again.scan.ok and again.scan.problems[0].kind == "files_added"
    final = video.create_video(None, vo, ws, ["01-hook.wav", "02-act1.wav", "03-closing.wav", "04-bonus.wav"])
    assert [a["id"] for a in final.acts] == ["hook", "act1", "closing", "bonus"]


@needs_ffmpeg
def test_second_video_gets_next_number(ws, vo, tmp_path):
    video.create_video("First", vo, ws)
    other = tmp_path / "other"
    write_wav(other / "talk.wav", 1.0)
    r = video.create_video("Second one", other, ws)
    assert r.folder.name == "002-second-one" and [a["id"] for a in r.acts] == ["talk"]


def test_new_undecided_order_writes_nothing(ws, tmp_path):
    folder = touch(tmp_path / "vo", "a.wav", "b.wav")
    r = video.create_video("T", folder, ws)
    assert not r.scan.ok
    assert list((ws / "videos").iterdir()) == []


def test_new_without_workspace(tmp_path):
    with pytest.raises(video.VideoError):
        video.find_workspace(None)
    with pytest.raises(video.VideoError):
        video.find_workspace(tmp_path)


@needs_ffmpeg
def test_new_cli_check_and_create(ws, vo, capsys):
    assert cli.main(["new", "--voiceover", str(vo), "--workspace", str(ws), "--check", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [a["id"] for a in data["acts"]] == ["hook", "act1", "closing"]
    assert data["suggested_title"] is None and data["existing_video"] is None
    assert list((ws / "videos").iterdir()) == []  # --check creates nothing

    assert cli.main(["new", "My Video", "--voiceover", str(vo), "--workspace", str(ws), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["folder"].endswith("001-my-video") and data["existing"] is False
    assert len(data["acts"]) == 3 and data["total_duration"] == pytest.approx(5.2, abs=0.05)


def test_new_cli_needs_decision_exit_code(ws, tmp_path, capsys):
    folder = touch(tmp_path / "vo", "x.wav", "y.wav")
    assert cli.main(["new", "T", "--voiceover", str(folder), "--workspace", str(ws), "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["problems"][0]["kind"] == "unknown_order"
