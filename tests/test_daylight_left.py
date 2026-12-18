""""How much daylight is left" comes from the forecast's sun times, and says when that forecast is old."""

from datetime import datetime

import pytest

from basil.integrations.weather import _asks, said

DATA = {"available": True, "days": [{"sunrise": "2026-12-13T07:40", "sunset": "2026-12-13T16:14"},
                                    {"sunrise": "2026-12-14T07:41", "sunset": "2026-12-14T16:14"}]}


@pytest.mark.parametrize("text", ["how much daylight is left", "how much light do we have left today",
                                  "how much daylight do I have left", "how long daylight left"])
def test_daylight_left(text: str) -> None:
    assert _asks(text)
    assert said(DATA, text, datetime(2026, 12, 13, 14, 0)) == "Sunset is in 2 hours and 14 minutes."


def test_dark_and_old_forecast() -> None:
    assert said(DATA, "how much daylight is left", datetime(2026, 12, 13, 18, 0)).startswith("The sun is down. Sunrise")
    old = {**DATA, "stale": True}
    assert said(old, "how long until sunset", datetime(2026, 12, 13, 15, 14)).endswith("That forecast is a while old.")


def test_dark_or_light() -> None:
    noon, night = datetime(2026, 12, 13, 12, 0), datetime(2026, 12, 13, 18, 0)
    assert said(DATA, "is it dark out", noon).startswith("No. Sunset is in")
    assert said(DATA, "is it dark outside yet", night).startswith("Yes. The sun is down.")
    assert said(DATA, "is it light out", night).startswith("No. The sun is down.")
    assert said(DATA, "when does it get dark", noon) == "Sunset is in 4 hours and 14 minutes."
    assert said(DATA, "what time will it be light", night).startswith("Sunrise is in")


def test_no_forecast_claims_nothing() -> None:
    assert said({"available": False}, "how much daylight is left") is None
