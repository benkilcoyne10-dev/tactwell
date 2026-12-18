""""What's the weather" and "will it snow tomorrow" answered from the forecast, with no model call."""
from datetime import datetime

import pytest

from basil.integrations.weather import Weather, said

DATA = {"available": True, "now": {"temp_f": 26.2, "feels_f": 17.6, "label": "Clear"},
        "days": [{"sunrise": "2026-12-13T07:24", "sunset": "2026-12-13T16:14", "high_f": 30.4, "low_f": 15.1, "precip_pct": 5, "snow_in": 0.0, "label": "Clear"},
                 {"high_f": 28, "low_f": 20, "precip_pct": 60, "snow_in": 1.2, "label": "Light snow"}]}


@pytest.mark.parametrize("asked, reply", [
    ("what's the weather", "26 degrees and clear, feels like 18. High 30, low 15."),
    ("how cold is it outside", "26 degrees and clear, feels like 18. High 30, low 15."),
    ("what's the weather like tomorrow", "Tomorrow: light snow, high 28, low 20, 60% chance of rain or snow."),
    ("will it snow tomorrow", "Tomorrow: 1.2 inches of snow forecast."),
    ("will it snow today", "No snow in today's forecast."),
    ("is it going to rain tomorrow", "Tomorrow: 60% chance of rain or snow, light snow."),
    ("what time is sunset", "Sunset today is 4:14 PM."),
    ("when does the sun rise", None),
    ("what time does the sun come up", "Sunrise today is 7:24 AM."),
    ("when is sunset tomorrow", None),
])
def test_said(asked: str, reply: str | None) -> None:
    assert said(DATA, asked) == reply


def test_old_reading_says_so() -> None:
    assert said({**DATA, "stale": True}, "what's the weather").endswith("That reading is a while old.")


@pytest.mark.parametrize("asked", ["what's the weather in London", "what's the weather on Friday", "how hot is it",
                                   "will it rain on my wedding"])
def test_left_to_the_model(asked: str) -> None:
    assert said(DATA, asked) is None


async def test_no_forecast_goes_to_the_model() -> None:
    assert await Weather("", "").instant("what's the weather", True) is None


def test_this_week() -> None:
    days = [{"date": f"2026-12-{13 + i}", "precip_pct": pct, "snow_in": snow}
            for i, (pct, snow) in enumerate([(5, 0.0), (60, 1.2), (39, 0.0), (45, 0.0), (0, 0.0)])]
    data = {"available": True, "days": days}
    assert said(data, "will it rain this week") == "Chance of rain or snow in the next 5 days: Monday 60%, Wednesday 45%."
    assert said(data, "is it going to snow this week") == "Snow in the next 5 days: Monday 1.2 inches."
    dry = {"available": True, "days": [{**d, "precip_pct": 10, "snow_in": 0.0} for d in days]}
    assert said(dry, "will it snow at all this week") == "No snow in the next 5 days."
    assert said(dry, "will it rain this week") == "No day above a 40% chance of rain or snow in the next 5 days."
    assert said({"available": True, "days": days[:1]}, "will it rain this week") is None


@pytest.mark.parametrize("asked, at, reply", [
    ("how long until sunset", "2026-12-13T12:40", "Sunset is in 3 hours and 34 minutes."),
    ("how much time until sunset", "2026-12-13T15:13", "Sunset is in 1 hour and 1 minute."),
    ("how long till sunrise", "2026-12-13T12:40", "Sunrise is in 18 hours and 45 minutes."),
    ("how long until sunset", "2026-12-13T17:00", None),  # tomorrow's sunset isn't in this forecast
])
def test_until_the_sun(asked: str, at: str, reply: str | None) -> None:
    days = [DATA["days"][0], {**DATA["days"][1], "sunrise": "2026-12-14T07:25"}]
    assert said({**DATA, "days": days}, asked, datetime.fromisoformat(at)) == reply
