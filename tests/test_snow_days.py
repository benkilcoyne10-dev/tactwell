"""Snow days: enough snow overnight to bury the drive → how long to clear it before the first morning thing."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from basil.clock import Clock
from basil.cos.headsup import HeadsUp
from basil.cos.leaveby import LeaveBy, snowed_in
from basil.integrations.weather import shape, snow_nights

CHI = ZoneInfo("America/Chicago")


def hourly(snow_by_hour: dict[str, float], days=("2026-12-03", "2026-12-04", "2026-12-05")) -> dict:
    times = [f"{d}T{h:02d}:00" for d in days for h in range(24)]
    snow = [snow_by_hour.get(t, 0.0) for t in times]
    return {"time": times, "snowfall": snow, "weather_code": [73 if s else 3 for s in snow],
            "temperature_2m": [25.0] * len(times), "precipitation_probability": [80 if s else 5 for s in snow]}


# 0.7"/h from 10 PM Dec 3 through 4 AM Dec 4: 4.9" overnight, done by about 5 AM
STORM = {f"2026-12-03T{h}:00": 0.7 for h in (22, 23)} | {f"2026-12-04T0{h}:00": 0.7 for h in range(5)}


class FakeWeather:
    enabled = True

    def __init__(self, snow):
        self.data = {"available": True, "now": {}, "hours": [], "days": [],
                     "snow_nights": snow_nights(hourly(snow))}

    async def get(self):
        return self.data


class FakeGoogle:
    def __init__(self, events):
        self._events = events

    async def events(self, start, end):
        return [dict(e) for e in self._events]


class Fresh:
    available = True

    def __init__(self, moved="2026-12-01"):
        self.moved = moved

    def snapshot(self):
        return {"moved_in": self.moved}

    def open_items(self):
        return []


def clock(day, h, m=0):
    c = Clock("America/Chicago")
    c.freeze(datetime(2026, 12, day, h, m, tzinfo=CHI))
    return c


CALL = [{"id": "c", "title": "Clerk call", "start": "2026-12-04T08:00:00-06:00"},
        {"id": "l", "title": "Lunch", "start": "2026-12-04T12:30:00-06:00"}]


def test_snow_nights_add_up_6pm_to_10am_and_drop_finished_nights():
    nights = snow_nights(hourly(STORM | {"2026-12-04T14:00": 3.0}), "2026-12-03T13")  # afternoon snow isn't overnight
    assert nights[0] == {"night_of": "2026-12-03", "total_in": 4.9, "first": "2026-12-03T22:00",
                         "last": "2026-12-04T04:00"}
    assert nights[1]["total_in"] == 0 and nights[1]["night_of"] == "2026-12-04"
    assert [n["night_of"] for n in snow_nights(hourly(STORM), "2026-12-04T11")] == ["2026-12-04", "2026-12-05"]
    assert snow_nights({"time": ["2026-12-03T22:00"]}) == []  # no snowfall field: no claim either way


def test_shape_carries_snow_per_day_and_per_night():
    raw = {"current": {"time": "2026-12-03T13:00"}, "hourly": hourly(STORM),
           "daily": {"time": ["2026-12-03"], "weather_code": [73], "snowfall_sum": [1.4]}}
    out = shape(raw)
    assert out["days"][0]["snow_in"] == 1.4 and out["snow_nights"][0]["total_in"] == 4.9


async def test_overnight_snow_plans_the_shoveling_before_the_first_call(db):
    hu = HeadsUp(clock(3, 20, 30), db, FakeWeather(STORM), FakeGoogle(CALL), None, Fresh())
    snow = [i for i in await hu.items() if i["key"].startswith("snow:")]
    assert len(snow) == 1
    assert snow[0]["text"] == ('4.9" of snow overnight, from about 10 PM to 5 AM: plan 45 min to clear the drive '
                               "before Clerk call at 8 AM (start by 7:15 AM)")
    assert snow[0]["key"] == "snow:2026-12-03" and snow[0]["urgent"] is False
    assert "4.9 inches of snow" in snow[0]["say"]


async def test_still_snowing_at_the_call_and_no_call_at_all(db):
    late = STORM | {f"2026-12-04T0{h}:00": 0.7 for h in range(5, 9)}  # keeps going past 8 AM: 7.7"
    hu = HeadsUp(clock(3, 15), db, FakeWeather(late), FakeGoogle(CALL), None, Fresh())
    text = [i["text"] for i in await hu.items() if i["key"].startswith("snow:")][0]
    assert text.startswith('7.7" of snow tonight, from about 10 PM to 9 AM: plan 45 min')
    assert text.endswith("(start by 7:15 AM), and it's still falling then")
    hu = HeadsUp(clock(3, 20), db, FakeWeather(STORM), FakeGoogle([]), None, Fresh())
    assert [i["text"] for i in await hu.items() if i["key"].startswith("snow:")] == [
        '4.9" of snow overnight, from about 10 PM to 5 AM: plan 45 min to clear the drive in the morning']


async def test_quiet_when_it_doesnt_matter(db):
    light = {"2026-12-03T23:00": 2.9}  # under 3": flurries and dustings get no line
    assert not await HeadsUp(clock(3, 20), db, FakeWeather(light), None, None, Fresh())._snow(clock(3, 20).now())
    before_move = HeadsUp(clock(3, 20), db, FakeWeather(STORM), None, None, Fresh("2026-12-10"))
    assert await before_move._snow(before_move.clock.now()) == []  # no drive of his own yet
    early = HeadsUp(clock(3, 9), db, FakeWeather(STORM), None, None, Fresh())
    assert await early._snow(early.clock.now()) == []  # 9 AM the day before: too early to plan around
    past = HeadsUp(clock(4, 7, 30), db, FakeWeather(STORM), FakeGoogle(CALL), None, Fresh())
    assert await past._snow(past.clock.now()) == []  # start-by already gone


async def test_evening_look_ahead_says_the_snow_plan(db):
    hu = HeadsUp(clock(3, 20, 31), db, FakeWeather(STORM), FakeGoogle(CALL), None, Fresh())
    said = await hu.evening()
    assert said.endswith("4.9 inches of snow overnight, from about 10 PM to 5 AM: plan 45 min to clear the drive "
                         "before Clerk call at 8 AM (start by 7:15 AM).")


async def test_a_known_place_gets_its_leave_by_moved_earlier_in_the_line_and_on_the_chip(db):
    practice = [{"id": "p", "title": "Practice", "location": "Northside High", "start": "2026-12-04T08:00:00-06:00"}]
    dry_hours = FakeWeather(STORM)  # the storm is over by leave time: only the overnight total says "slow roads"
    lb = LeaveBy(db, clock(3, 20), FakeGoogle(practice), dry_hours)
    lb.teach("Northside High", 12)
    hu = HeadsUp(clock(3, 20), db, FakeWeather(STORM), FakeGoogle(practice), None, Fresh())
    hu.leaveby = lb
    assert [i["text"] for i in await hu._snow(hu.clock.now())] == [
        '4.9" of snow overnight, from about 10 PM to 5 AM: leave by 7:38 AM for Practice at 8 AM (10 min early '
        "for the snow), with 45 min to clear the drive first (start by 6:53 AM)"]
    lb.clock = clock(4, 6)
    chip = (await lb.upcoming())[0]
    assert chip["leave_by"] == "7:38 AM" and chip["snow"] is True
    lb.weather = FakeWeather({"2026-12-03T23:00": 1.0})
    assert (await lb.upcoming())[0]["leave_by"] == "7:48 AM"  # flurries move nothing


def test_snowed_in_covers_only_the_morning_after():
    nights = [{"night_of": "2026-12-03", "total_in": 3.0}]
    assert snowed_in(nights, datetime(2026, 12, 4, 7, 38, tzinfo=CHI))
    assert not snowed_in(nights, datetime(2026, 12, 4, 12, 0, tzinfo=CHI))
    assert not snowed_in(nights, datetime(2026, 12, 5, 7, 38, tzinfo=CHI))


async def test_weather_tool_reports_overnight_snow():
    import time

    from basil.integrations.weather import Weather, register_weather_tools
    from basil.skills.registry import ToolContext, ToolRegistry

    w = Weather("44.9", "-89.7")
    w._cache = (time.time(), shape({"current": {"time": "2026-12-03T13:00"}, "hourly": hourly(STORM),
                                    "daily": {"time": ["2026-12-03"], "snowfall_sum": [0.0]}}))
    registry = ToolRegistry()
    register_weather_tools(registry, w)
    out = (await registry.execute("local_weather", {}, ToolContext())).data
    assert out["snow_overnight"][0]["total_in"] == 4.9 and out["days"][0]["snow_in"] == 0.0


def test_after_midnight_the_night_keeps_last_evenings_snow() -> None:
    raw = {"current": {"time": "2026-12-03T01:15"},
           "hourly": {"time": ["2026-12-02T22:00", "2026-12-03T00:00", "2026-12-03T05:00"], "snowfall": [4.0, 1.0, 1.0],
                      "weather_code": [73, 73, 73], "temperature_2m": [20, 19, 18],
                      "precipitation_probability": [90, 90, 90]},
           "daily": {"time": ["2026-12-02", "2026-12-03"], **{k: [0, 0] for k in (
               "weather_code", "temperature_2m_max", "temperature_2m_min", "precipitation_probability_max",
               "sunrise", "sunset")}}}
    out = shape(raw)
    assert out["snow_nights"][0]["total_in"] == 6.0
    assert out["days"][0]["date"] == "2026-12-03"
