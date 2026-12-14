"""Tests for the speech recognition check and model choice in `tuhin doctor`.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

import pytest

from tuhinstudio import doctor, quality


@pytest.fixture
def trials(monkeypatch, tmp_path):
    """Replace the real model runs; `speeds` sets minutes per 10 min of voiceover."""
    calls = []
    speeds = {"small": 2.0, "large-v3-turbo": 6.0}
    fail = set()

    def fake_trial(name, samples, expected):
        calls.append(name)
        if name in fail:
            return {"model": name, "ok": False, "error": "broken"}
        return {"model": name, "ok": True, "seconds": 1.0, "minutes_per_10": speeds[name], "heard": "x"}

    monkeypatch.setattr(doctor, "make_test_audio", lambda work: ([0.0], doctor.TEST_SPEECH))
    monkeypatch.setattr(doctor, "whisper_trial", fake_trial)
    return calls, speeds, fail, tmp_path


def test_fast_computer_gets_the_best_model(trials):
    calls, _, _, work = trials
    check, chosen, info = doctor.check_whisper(work, 8)
    assert check.ok and chosen == "large-v3-turbo" and calls == ["small", "large-v3-turbo"]
    assert "heard correctly" in check.detail and "about 6 min per 10 min" in check.detail


def test_slow_computer_gets_small_without_downloading_turbo(trials):
    calls, speeds, _, work = trials
    speeds["small"] = 15.0  # estimate for turbo: 37.5 min per 10 min
    check, chosen, _ = doctor.check_whisper(work, 16)
    assert chosen == "small" and calls == ["small"]
    assert "lighter model" in check.detail and "38 min" in check.detail


def test_little_memory_gets_small(trials):
    calls, _, _, work = trials
    _, chosen, _ = doctor.check_whisper(work, 4)
    assert chosen == "small" and calls == ["small"]


def test_turbo_measured_too_slow_falls_back(trials):
    _, speeds, _, work = trials
    speeds["large-v3-turbo"] = 45.0
    check, chosen, _ = doctor.check_whisper(work, 8)
    assert chosen == "small" and "45 min" in check.detail


def test_turbo_broken_falls_back_and_whisper_broken_fails(trials):
    _, _, fail, work = trials
    fail.add("large-v3-turbo")
    check, chosen, _ = doctor.check_whisper(work, 8)
    assert check.ok and chosen == "small"
    fail.add("small")
    check, chosen, _ = doctor.check_whisper(work, 8)
    assert not check.ok and chosen is None and "does not work" in check.detail


def test_speech_model_follows_the_test_unless_user_chose():
    old = {"whisper_model": "small"}  # saved by engine 0.1.0, not by the user
    r = quality.choose_render(old, "4k", "eevee", "large-v3-turbo")
    assert r["whisper_model"] == "large-v3-turbo" and r["whisper_model_chosen_by"] == "speed test"
    user = quality.choose_render(r, "4k", "eevee", None, whisper_override="small")
    assert user["whisper_model"] == "small" and user["whisper_model_chosen_by"] == "user"
    later = quality.choose_render(user, "4k", "eevee", "large-v3-turbo")
    assert later["whisper_model"] == "small"  # the user's choice is kept
    skipped = quality.choose_render(r, "4k", "eevee", None)
    assert skipped["whisper_model"] == "large-v3-turbo"  # test skipped: nothing changes


def test_words_heard_scoring():
    assert doctor._words("The quick-brown fox, 8 minutes!") == ["the", "quick", "brown", "fox", "8", "minutes"]
