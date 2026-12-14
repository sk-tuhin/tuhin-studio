"""Tests for `tuhin align`: timing fix, corrections, outputs, caching.

Whisper itself is replaced by a stand-in here (it needs a 1.6 GB model);
the real model is tested by `tuhin doctor` and on real voiceover.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

import json
import shutil

import pytest
import yaml

from tuhinstudio import align, cli, system, video
from tuhinstudio.workspace import init_workspace

from test_video import write_wav

system.refresh_path()
needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg not installed")


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("TUHIN_HOME", str(tmp_path / "home"))


def W(text, start, end, conf=0.95):
    return {"text": text, "start": start, "end": end, "conf": conf}


# ---------- timing fix ----------

def test_word_glued_across_pause_moves_to_the_next_stretch():
    # Real case from the test voiceover: "be no? | It says" with Whisper's "It"
    # starting inside the pause (28.26) while speech resumes at 28.72.
    words = [W("how", 26.32, 26.70), W("be", 27.70, 27.94), W("no?", 27.94, 28.26),
             W("It", 28.26, 28.80), W("says", 28.80, 29.10)]
    stretches = [(26.62, 28.43), (28.72, 30.35)]
    out = align.place_words(words, stretches)
    assert [w["stretch"] for w in out] == [0, 0, 0, 1, 1]
    assert out[0]["start"] == 26.62  # first word of a stretch starts where speech starts
    assert out[2]["end"] == 28.43  # last word before the pause ends where speech stops
    assert out[3]["start"] == 28.72  # first word after it starts where speech starts
    assert out[3]["end"] == 28.80 and out[4]["start"] == 28.80  # inside a phrase: Whisper's own times
    assert out[1] == dict(words[1], stretch=0)


def test_words_stay_ordered_and_inside_their_stretch():
    words = [W("a", 0.0, 0.5), W("b", 0.4, 0.45), W("c", 0.45, 2.0)]
    out = align.place_words(words, [(0.2, 1.0)])
    for w in out:
        assert 0.2 <= w["start"] < w["end"] <= 1.0
    assert out[0]["start"] < out[1]["start"] < out[2]["start"]


def test_no_stretches_keeps_whisper_times():
    words = [W("hi", 0.1, 0.4)]
    assert align.place_words(words, []) == [dict(words[0], stretch=0)]


# ---------- corrections ----------

RAW = [W("the", 0, 0.2), W("Lawrence", 0.2, 0.6, 0.4), W("factor", 0.6, 1.0), W("Chat", 1.2, 1.4), W("GPT.", 1.4, 1.8)]


def test_corrections_replace_merge_and_remove():
    entry = {"sha256": "abc", "words": [
        {"word": 1, "heard": "Lawrence", "text": "Lorentz"},
        {"words": [3, 4], "heard": "Chat GPT.", "text": "ChatGPT."},
        {"word": 0, "text": ""},
    ]}
    out, applied, stale, unmatched = align.apply_corrections(RAW, entry, "abc")
    assert not stale and len(applied) == 3 and unmatched == []
    assert [w["text"] for w in out] == ["Lorentz", "factor", "ChatGPT."]
    assert out[0]["heard"] == "Lawrence" and out[0]["conf"] == 0.4
    assert out[2]["start"] == 1.2 and out[2]["end"] == 1.8 and out[2]["heard"] == "Chat GPT."
    assert "heard" not in out[1]


def test_corrections_for_other_audio_are_not_applied():
    out, applied, stale, _ = align.apply_corrections(RAW, {"sha256": "old", "words": [{"word": 1, "text": "X"}]}, "new")
    assert stale and applied == [] and out[1]["text"] == "Lawrence"


def test_corrections_found_by_heard_when_the_number_is_a_bit_off():
    entry = {"sha256": "abc", "words": [
        {"word": 4, "heard": "Lawrence", "text": "Lorentz"},  # really word 1
        {"word": 1, "heard": "ChatGPT.", "text": "ChatGPT."},  # words 3-4, spaces ignored
        {"word": 0, "heard": "Einstein", "text": "Einstein"},  # not there
        {"word": 2, "heard": "Lawrence factor", "text": "x"},  # overlaps the first fix
    ]}
    out, applied, _, unmatched = align.apply_corrections(RAW, entry, "abc")
    assert [a["words"] for a in applied] == [[1], [3, 4]]
    assert [w["text"] for w in out] == ["the", "Lorentz", "factor", "ChatGPT."]
    assert [u["heard"] for u in unmatched] == ["Einstein", "Lawrence factor"]


def test_learned_terms_skip_punctuation_case_and_common_words():
    applied = [{"heard": "Lawrence", "text": "Lorentz,"}, {"heard": "Alex.", "text": "Alex,"},
               {"heard": "you'll", "text": "You'll"}, {"heard": "two", "text": "to"},
               {"heard": "Chat GPT", "text": "ChatGPT"}, {"heard": "um", "text": ""}]
    assert align.learned_terms(applied) == ["Lorentz"]


def test_vocabulary_add_once(tmp_path):
    init_workspace(tmp_path / "ws")
    ws = tmp_path / "ws"
    assert align.read_vocabulary(ws) == []
    assert align.add_to_vocabulary(ws, ["Lorentz", "ChatGPT.", "lorentz", "42"]) == ["Lorentz", "ChatGPT."]
    assert align.add_to_vocabulary(ws, ["Lorentz"]) == []
    assert align.read_vocabulary(ws) == ["Lorentz", "ChatGPT."]


# ---------- repair of Whisper's mistakes ----------

def test_find_skipped_speech():
    # Real case: "...hands and legs. [3.2 s of speech with no words] or send an email"
    words = [W("legs.", 111.9, 112.28), W("or", 115.64, 115.74), W("send", 115.74, 116.0)]
    stretches = [(111.9, 112.4), (112.63, 116.6)]
    assert align.find_skips(words, stretches, 117.0) == [(1, 112.28, 115.64)]
    # a real pause (silence) is not a skip
    assert align.find_skips(words, [(111.9, 112.3), (115.6, 116.6)], 117.0) == []
    # speech before the first word is a skip too
    assert align.find_skips(words, [(108.0, 112.3), (115.6, 116.6)], 117.0) == [(0, 0.0, 111.9)]


def test_find_unpunctuated_passage():
    words = [W("You", 0, 0.2), W("approve.", 0.2, 0.6)]
    words += [W(f"w{i}", 1 + i * 0.3, 1.2 + i * 0.3) for i in range(25)]
    words += [W("passivity.", 9, 9.5), W("Next.", 10, 10.4)]
    assert align.find_unpunctuated(words) == [(2, 27)]
    assert align.find_unpunctuated(words[:10] + [W("end.", 5, 5.2)]) == []


def test_repair_fills_skip_and_punctuation(monkeypatch):
    clips = []

    def fake_transcribe(model, samples, language, hotwords, progress=None):
        clips.append(len(samples) / 16000)
        if len(clips) == 1:  # the skipped spot, heard alone (with its neighbours at the edges)
            return {"language": "en", "language_probability": 1, "words": [
                W("legs.", 0.3, 0.45), W("They", 0.6, 0.8), W("book", 0.8, 1.2), W("or", 3.65, 3.75)]}
        return {"language": "en", "language_probability": 1, "words": [W("Hello.", 0.4, 0.8)]}

    monkeypatch.setattr(align, "transcribe", fake_transcribe)
    import numpy as np

    samples = np.zeros(16000 * 10, np.float32)
    words = [W("legs.", 1.0, 1.5), W("or", 5.0, 5.2), W("send.", 5.2, 5.6)]
    out, repairs = align.repair(None, samples, words, [(0.9, 1.6), (1.7, 5.7)], "en")
    assert [w["text"] for w in out] == ["legs.", "They", "book", "or", "send."]
    assert repairs[0]["kind"] == "skipped_speech" and repairs[0]["after"] == "They book"
    assert all(out[i]["start"] <= out[i + 1]["start"] for i in range(len(out) - 1))


def test_join_words_and_sentence_ends():
    assert align.join_words(["a", "built", "-in", "guarantee"]) == "a built-in guarantee"
    assert align.join_words(["all", "in", "U", ".S.", "dollars."]) == "all in U.S. dollars."
    assert align.join_words(["Wait", "-", "what"]) == "Wait - what"
    assert align.ends_sentence(".S.", "dollars.") is False
    assert align.ends_sentence("dollars.", "Has") is True
    assert align.ends_sentence("prices.", "$650") is True
    assert align.ends_sentence("ok.", None) is True
    words = [dict(W(t, i, i + 0.5), stretch=0) for i, t in enumerate(["in", "U", ".S.", "dollars.", "Has", "it?"])]
    t = align.build_timing("c", words)
    assert [s["text"] for s in t["sentences"]] == ["in U.S. dollars.", "Has it?"]


# ---------- outputs ----------

def test_build_timing_sentences_and_pauses():
    placed = [dict(W("Hi", 0.1, 0.3), stretch=0), dict(W("there.", 0.3, 0.7), stretch=0),
              dict(W("Are", 1.2, 1.4), stretch=1), dict(W("you", 1.4, 1.6), stretch=1),
              dict(W("ready?", 1.6, 2.0), stretch=1), dict(W("Go", 2.0, 2.2), stretch=1)]
    t = align.build_timing("hook", placed)
    assert [w["id"] for w in t["words"]][:2] == ["hook.w0", "hook.w1"]
    assert [s["text"] for s in t["sentences"]] == ["Hi there.", "Are you ready?", "Go"]
    assert t["sentences"][1] == {"id": "hook.s1", "text": "Are you ready?", "start": 1.2, "end": 2.0,
                                 "words": ["hook.w2", "hook.w4"]}
    assert t["pauses"] == [{"after": "hook.w1", "start": 0.7, "end": 1.2, "length": 0.5}]


def test_srt_splits_long_sentences(tmp_path):
    words = [{"id": f"a.w{i}", "text": "word", "start": i * 0.5, "end": i * 0.5 + 0.4, "conf": 1} for i in range(30)]
    sentences = [{"id": "a.s0", "text": "", "start": 0, "end": 15, "words": ["a.w0", "a.w29"]}]
    path = tmp_path / "a.srt"
    align.write_srt(path, sentences, words)
    text = path.read_text(encoding="utf-8")
    assert text.startswith("1\n00:00:00,000 --> ")
    blocks = [b for b in text.strip().split("\n\n")]
    assert len(blocks) >= 3 and all(len(b.splitlines()[2]) <= 84 for b in blocks)


def test_clock():
    assert align.clock(23.44) == "0:23.4" and align.clock(81.5, False) == "1:21"


# ---------- the whole command, with a stand-in for Whisper ----------

@pytest.fixture
def made_video(tmp_path):
    init_workspace(tmp_path / "ws")
    vo = tmp_path / "vo"
    write_wav(vo / "01-hook.wav", 2.0)
    write_wav(vo / "02-closing.wav", 2.0, freq=330)
    r = video.create_video("Test Video", vo, tmp_path / "ws")
    return tmp_path / "ws", r.folder


@pytest.fixture
def fake_whisper(monkeypatch):
    calls = []

    def fake_transcribe(model, samples, language, hotwords, progress=None):
        calls.append({"language": language, "hotwords": hotwords})
        return {"language": "en", "language_probability": 1.0,
                "words": [W("Hello", 0.1, 0.5), W("Lawrence", 0.5, 0.9, 0.3), W("world.", 1.0, 1.5)]}

    monkeypatch.setattr(align, "load_model", lambda name: object())
    monkeypatch.setattr(align, "transcribe", fake_transcribe)
    monkeypatch.setattr(align, "speech_stretches", lambda samples: [(0.1, 0.9), (1.0, 1.5)])
    return calls


@needs_ffmpeg
def test_align_writes_everything_and_reuses_the_transcript(made_video, fake_whisper):
    ws, folder = made_video
    r = align.align_video(folder, ws, "large-v3-turbo")
    assert [a.id for a in r.acts] == ["hook", "closing"] and all(a.whisper_ran for a in r.acts)
    assert len(fake_whisper) == 2 and fake_whisper[1]["language"] == "en"  # detected once, then reused
    t = json.loads((folder / "timing" / "hook.json").read_text(encoding="utf-8"))
    assert t["schema_version"] == 1 and t["whisper"] == {"model": "large-v3-turbo", "language": "en"}
    assert [w["text"] for w in t["words"]] == ["Hello", "Lawrence", "world."]
    assert t["pauses"][0]["after"] == "hook.w1"
    assert (folder / "timing" / "raw" / "hook.json").is_file() and (folder / "timing" / "hook.srt").is_file()
    script = (folder / "script.md").read_text(encoding="utf-8")
    assert "# Test Video" in script and "## closing · 0:02" in script
    assert "[hook.s0 · 0:00.1] Hello Lawrence world." in script
    data = yaml.safe_load((folder / "video.yaml").read_text(encoding="utf-8"))
    assert data["status"] == "aligned" and data["language"] == "en"
    assert r.acts[0].low_confidence == [{"id": "hook.w1", "text": "Lawrence", "conf": 0.3}]

    # Corrections: applied from the saved transcript, Whisper is not run again.
    sha = data["acts"][0]["sha256"]
    (folder / "corrections.yaml").write_text(yaml.safe_dump(
        {"hook": {"sha256": sha, "words": [{"word": 1, "heard": "Lawrence", "text": "Lorentz"}]}}), encoding="utf-8")
    again = align.align_video(folder, ws, "large-v3-turbo")
    assert len(fake_whisper) == 2 and not any(a.whisper_ran for a in again.acts)
    assert again.acts[0].corrections and again.vocabulary_added == ["Lorentz"]
    assert again.acts[0].corrections_unmatched == []
    t = json.loads((folder / "timing" / "hook.json").read_text(encoding="utf-8"))
    assert t["words"][1] == {"id": "hook.w1", "text": "Lorentz", "start": 0.5, "end": 0.9, "conf": 0.3,
                             "heard": "Lawrence"}
    assert "Hello Lorentz world." in (folder / "script.md").read_text(encoding="utf-8")

    # The hint list goes to Whisper next time it runs; another model means a new transcript.
    align.align_video(folder, ws, "small")
    assert len(fake_whisper) == 4 and "Lorentz" in fake_whisper[-1]["hotwords"]


@needs_ffmpeg
def test_align_stops_when_the_copy_was_changed(made_video, fake_whisper):
    ws, folder = made_video
    write_wav(folder / "voiceover" / "01-hook.wav", 1.0, freq=900)
    with pytest.raises(align.AlignError, match="was changed"):
        align.align_video(folder, ws)


@needs_ffmpeg
def test_resolve_video_by_number_and_name(made_video):
    ws, folder = made_video
    assert video.resolve_video(None, ws) == folder
    assert video.resolve_video("1", ws) == folder
    assert video.resolve_video("001-test-video", ws) == folder
    assert video.resolve_video(str(folder), None) == folder
    with pytest.raises(video.VideoError):
        video.resolve_video("nope", ws)


@needs_ffmpeg
def test_align_cli_json(made_video, fake_whisper, capsys):
    ws, folder = made_video
    assert cli.main(["align", "1", "--workspace", str(ws), "--model", "small", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["model"] == "small" and data["script"].endswith("script.md") and len(data["acts"]) == 2


def test_speech_stretches_on_silence():
    pytest.importorskip("faster_whisper")
    import numpy as np

    assert align.speech_stretches(np.zeros(16000, np.float32)) == []


@needs_ffmpeg
def test_review_sheet_and_estimate(made_video, fake_whisper, capsys, monkeypatch):
    ws, folder = made_video
    with pytest.raises(align.AlignError, match="no transcript"):
        align.review_sheet(folder)
    assert align.estimate_minutes(folder, "large-v3-turbo") > 0
    align.align_video(folder, ws, "large-v3-turbo")
    assert align.estimate_minutes(folder, "large-v3-turbo") == 0

    sheet = align.review_sheet(folder)
    hook = sheet["acts"][0]
    assert hook["id"] == "hook" and hook["words"] == 3 and not hook["reviewed"]
    assert hook["lines"][0]["first"] == 0 and hook["lines"][0]["text"] == "Hello Lawrence world."
    assert hook["unsure"][0]["word"] == 1 and hook["unsure"][0]["text"] == "Lawrence"

    data = yaml.safe_load((folder / "video.yaml").read_text(encoding="utf-8"))
    (folder / "corrections.yaml").write_text(yaml.safe_dump(
        {"hook": {"sha256": data["acts"][0]["sha256"], "words": []}}), encoding="utf-8")
    assert cli.main(["review", "1", "--workspace", str(ws), "--act", "hook"]) == 0
    text = capsys.readouterr().out
    assert "## hook" in text and "already checked" in text and "Unsure: 1 Lawrence (0.30)" in text
    assert "## closing" not in text
    assert cli.main(["review", "1", "--workspace", str(ws), "--act", "nope", "--json"]) == 1



def test_clock_rounds_before_splitting_minutes():
    assert align.clock(59.96) == "1:00.0"
    assert align.clock(23.44) == "0:23.4"
    assert align.clock(59.96, tenths=False) == "0:59"
    assert align.clock(125.0, tenths=False) == "2:05"
