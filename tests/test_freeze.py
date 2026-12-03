"""Hard-freeze alerts that matter: only a really cold night, only once there's a house, never naggy."""
from __future__ import annotations

from datetime import datetime

from basil.clock import Clock
from basil.cos.headsup import HeadsUp
from basil.integrations.weather import cold_nights
from basil.integrations.weather import shape as parse
from tests.conftest import CHICAGO
from tests.test_not_naggy import NAGGING


class Fresh:
    available = True

    def __init__(self, moved: str) -> None:
        self.moved = moved

    def snapshot(self):  # type: ignore[no-untyped-def]
        return {"moved_in": self.moved}

    def open_items(self):  # type: ignore[no-untyped-def]
        return []


class Weather:
    enabled = True

    def __init__(self, days):  # type: ignore[no-untyped-def]
        self.days = days

    async def get(self):  # type: ignore[no-untyped-def]
        return {"available": True, "now": {}, "hours": [], "cold_nights": self.days}


def day(date: str, low: float, wind: float | None = None) -> dict:
    return {"night_of": date, "low_f": low, "wind_mph": wind}


def hu_at(db, moment: datetime, days, moved: str = "2026-12-01") -> HeadsUp:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(moment)
    return HeadsUp(clock, db, Weather(days), fresh=Fresh(moved))


async def freeze_items(hu: HeadsUp) -> list[dict]:
    return [i for i in await hu.items() if str(i["key"]).startswith("freeze:")]


async def test_hard_freeze_with_wind(db) -> None:  # type: ignore[no-untyped-def]
    hu = hu_at(db, datetime(2026, 12, 8, 15, tzinfo=CHICAGO),
               [day("2026-12-08", 18, 9), day("2026-12-09", 6, 22), day("2026-12-10", -8, 5)])
    [chip] = await freeze_items(hu)
    assert chip["text"] == ("Hard freeze tomorrow night: low 6°F, wind to 22 mph, cold enough to freeze an "
                            "uninsulated garage line or an outside spigot")
    assert chip["urgent"] is False and not NAGGING.search(chip["text"])


async def test_below_zero_alone_counts_and_mild_nights_say_nothing(db) -> None:  # type: ignore[no-untyped-def]
    hu = hu_at(db, datetime(2026, 12, 8, 15, tzinfo=CHICAGO), [day("2026-12-08", -3)])
    assert (await freeze_items(hu))[0]["text"].startswith("Hard freeze tonight: low -3°F")
    calm = hu_at(db, datetime(2026, 12, 8, 15, tzinfo=CHICAGO),
                 [day("2026-12-08", 8, 10), day("2026-12-09", 15, 30), day("2026-12-10", 2)])
    assert await freeze_items(calm) == []


async def test_nothing_before_he_has_the_house(db) -> None:  # type: ignore[no-untyped-def]
    hu = hu_at(db, datetime(2026, 11, 28, 15, tzinfo=CHICAGO), [day("2026-11-28", -10)])
    assert await freeze_items(hu) == []
    assert await freeze_items(hu_at(db, datetime(2026, 12, 8, 15, tzinfo=CHICAGO), [day("2026-12-08", -10)],
                                    moved="")) == []


def test_daily_wind_is_parsed() -> None:
    raw = {"current": {}, "hourly": {"time": []},
           "daily": {"time": ["2026-12-08"], "temperature_2m_max": [20], "temperature_2m_min": [4],
                     "wind_speed_10m_max": [19.5], "weather_code": [0]}}
    assert parse(raw)["days"][0]["wind_mph"] == 19.5
    raw["daily"].pop("wind_speed_10m_max")
    assert parse(raw)["days"][0]["wind_mph"] is None  # older cached replies still parse


def test_each_night_takes_its_own_hours_and_passed_ones_drop_out() -> None:
    hourly = {"time": ["2026-12-08T05:00", "2026-12-08T13:00", "2026-12-08T22:00", "2026-12-09T06:00",
                       "2026-12-09T23:00"],
              "temperature_2m": [-12, -20, 8, -5, 14], "wind_speed_10m": [4, 30, 18, 6, 3]}
    nights = cold_nights(hourly, "2026-12-08T12")
    assert nights == [{"night_of": "2026-12-08", "low_f": -5, "wind_mph": 18},
                      {"night_of": "2026-12-09", "low_f": 14, "wind_mph": 3}]


async def test_the_night_under_way_is_this_morning(db) -> None:  # type: ignore[no-untyped-def]
    hu = hu_at(db, datetime(2026, 12, 9, 3, tzinfo=CHICAGO), [day("2026-12-08", -5)])
    assert (await freeze_items(hu))[0]["text"].startswith("Hard freeze before 10 this morning: low -5°F")
