"""Render quality presets and the per-computer recommendation.

Every user gets a recommendation from their own measured render speed;
their own choice always wins and is never reset by `tuhin doctor`.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

from __future__ import annotations

from typing import Any

PREVIEW = {"width": 854, "height": 480, "fps": 15}

FINALS: dict[str, dict[str, int]] = {
    "1080p": {"width": 1920, "height": 1080, "fps": 30},
    "1440p": {"width": 2560, "height": 1440, "fps": 30},
    "4k": {"width": 3840, "height": 2160, "fps": 30},
}
FALLBACK_FINAL = "1080p"  # used before the speed of a computer is known

# Minutes of rendering per minute of video, measured at 4K, below which each
# quality is recommended. A slower computer gets a lower quality.
_RECOMMEND_4K_UP_TO = 10.0
_RECOMMEND_1440P_UP_TO = 25.0
_OVERNIGHT_ABOVE = 5.0  # finals estimated slower than this run overnight

_PIXELS_4K = 3840 * 2160


def label(size: dict[str, Any]) -> str:
    """'4K', '1440p', '480p' ..."""
    height = int(size.get("height", 0))
    return "4K" if height == 2160 else f"{height}p"


def recommend_final(minutes_per_minute_4k: float | None) -> str:
    """Preset name recommended for a computer with this measured 4K speed."""
    if minutes_per_minute_4k is None:
        return FALLBACK_FINAL
    if minutes_per_minute_4k <= _RECOMMEND_4K_UP_TO:
        return "4k"
    if minutes_per_minute_4k <= _RECOMMEND_1440P_UP_TO:
        return "1440p"
    return "1080p"


def estimate_minutes(minutes_per_minute_4k: float | None, size: dict[str, Any]) -> float | None:
    """Estimated render minutes per minute of video at this size (simple scenes)."""
    if minutes_per_minute_4k is None:
        return None
    pixels = int(size["width"]) * int(size["height"])
    fps_ratio = int(size.get("fps", 30)) / 30
    return round(minutes_per_minute_4k * pixels / _PIXELS_4K * fps_ratio, 1)


def queue_for(minutes_per_minute: float | None) -> str:
    if minutes_per_minute is None or minutes_per_minute > _OVERNIGHT_ABOVE:
        return "overnight"
    return "immediate"


def choose_render(
    existing: dict[str, Any] | None,
    recommended_final: str,
    blender_renderer: str,
    whisper_model: str | None,
    final_override: str | None = None,
    whisper_override: str | None = None,
) -> dict[str, Any]:
    """The user's render settings: saved choices are kept, only missing ones
    are filled from the recommendation, and an explicit override wins.

    The speech model is different: it is chosen by the speech test on every
    run (`whisper_model`; None when the test was skipped), unless the user
    picked one themselves (`whisper_override`, then kept for good)."""
    choices = dict(existing or {})
    choices.pop("final_queue", None)  # derived from speed, not a user choice (engine 0.1.0 saved it)
    choices.setdefault("preview", dict(PREVIEW))
    choices.setdefault("final", dict(FINALS[recommended_final]))
    choices.setdefault("blender_renderer", blender_renderer)
    if final_override:
        choices["final"] = dict(FINALS[final_override.lower()])
    if whisper_override:
        choices["whisper_model"] = whisper_override
        choices["whisper_model_chosen_by"] = "user"
    elif whisper_model and choices.get("whisper_model_chosen_by") != "user":
        choices["whisper_model"] = whisper_model
        choices["whisper_model_chosen_by"] = "speed test"
    return choices
