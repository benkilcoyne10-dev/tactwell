"""What-if engine: options side by side from the user's own numbers, facts only (no pick, no advice)."""
from __future__ import annotations

import re

import pytest

from basil.cos.whatif import WhatIf, clean, clock, compare, figure, register_whatif_tools, shift_hours

SECOND = {"name": "Greenheck 2nd shift", "work_hours_week": 40, "work_days_week": 5, "pay_per_hour": 24,
          "commute_min": 20, "shift": "2:30pm-11pm"}
YMCA = {"name": "YMCA plus coaching", "work_hours_week": 30, "work_days_week": 5, "pay_per_hour": 16,
        "commute_min": 10, "shift": "6:00-12:00", "coaching_hours_week": 6, "coaching_rate": 50}


def test_shifts_and_clock_times() -> None:
    assert shift_hours("14:30-23:00") == (14.5, 23.0)
    assert shift_hours("2:30pm to 11pm") == (14.5, 23.0)
    assert shift_hours("22:00-6:30") == (22.0, 6.5)
    assert shift_hours("soon") is None
    assert clock(23.0) == "11:00 PM" and clock(5.25) == "5:15 AM" and clock(24.5) == "12:30 AM"


def test_second_shift_numbers() -> None:
    f = figure(SECOND)
    assert f["hours_week"] == pytest.approx(40 + 2 * (20 / 60) * 5, abs=0.1)
    assert f["income_month"] == round(40 * 24 * 52 / 12)  # 4160, before taxes
    # home 11:20 PM, wound down 12:20 AM; up by 1:25 PM: plenty of room, so 8 h, bed 5:25 AM
    assert f["sleep_hours"] == 8 and f["wake"] == "1:25 PM" and f["bed"] == "5:25 AM"
    assert f["training_days"] == 7  # days off plus mornings free on work days


def test_a_tight_turnaround_shows_short_sleep() -> None:
    f = figure({"name": "Evenings", "work_hours_week": 40, "shift": "15:00-23:00", "commute_min": 30})
    # a 16-hour day: home 10:30 PM, wound down 11:30, up by 4:45 AM; no work day has room to train
    long_day = figure({"name": "Doubles", "work_hours_week": 40, "shift": "6:00-22:00", "commute_min": 30})
    assert f["sleep_hours"] == 8
    assert long_day["sleep_hours"] == 5.2 and long_day["training_days"] == 2


def test_compare_is_facts_never_a_pick() -> None:
    out = compare([SECOND, YMCA], mission_hours_now=12)
    labels = [r["label"] for r in out["rows"]]
    assert labels[:2] == ["Hours a week it takes", "Income a month, before taxes"]
    income = next(r for r in out["rows"] if r["key"] == "income_month")["values"]
    assert income == [4160, round((30 * 16 + 6 * 50) * 52 / 12)]
    text = " ".join(out["facts"]) + out["note"]
    assert "Greenheck 2nd shift: $780 more income a month, before taxes than YMCA plus coaching." in out["facts"]
    assert not re.search(r"\b(should|recommend|better|best|invest|advise)\b", text, re.I)
    assert out["options"][0]["missions_this_week"] == 12


def test_bad_numbers_are_refused() -> None:
    with pytest.raises(ValueError):
        clean({"name": "x", "work_days_week": 9})
    with pytest.raises(ValueError):
        clean({"name": "x", "shift": "evenings"})
    with pytest.raises(ValueError):
        clean({"work_hours_week": 40})
    with pytest.raises(ValueError):
        compare([SECOND])


class FakeHours:
    async def week(self):  # type: ignore[no-untyped-def]
        return {"total_min": 450, "missions": []}


async def test_saved_options_compare_by_name_with_this_weeks_mission_hours(db) -> None:  # type: ignore[no-untyped-def]
    engine = WhatIf(db, FakeHours())
    engine.save(SECOND)
    engine.save(YMCA)
    out = await engine.compare(["greenheck", "YMCA plus coaching"])
    assert [o["name"] for o in out["options"]] == ["Greenheck 2nd shift", "YMCA plus coaching"]
    assert out["options"][0]["missions_this_week"] == 7.5
    with pytest.raises(ValueError, match="no saved option"):
        engine.resolve(["Walmart"])
    assert engine.forget("greenheck 2nd shift") and len(engine.saved()) == 1


def test_sleep_aims_at_his_usual_night_and_says_so() -> None:
    from basil.cos.whatif import sleep_basis

    long_day = {"name": "Doubles", "work_hours_week": 40, "shift": "6:00-22:00", "commute_min": 30}
    usual = sleep_basis(7.0, 21)
    assert usual["from_garmin"] and "median of 21 real Garmin nights" in usual["label"]
    # Greenheck has room: he gets his own usual 7 h, not 8
    assert figure(SECOND, sleep_target=7.0)["sleep_hours"] == 7
    out = compare([SECOND, long_day], basis=usual)
    assert out["options"][0]["sleep_hours"] == 7
    assert "Doubles leaves 5.2 h for sleep on work nights, 1.8 h under your usual 7 h." in out["facts"]
    assert not any(f.startswith("Greenheck") and "for sleep" in f for f in out["facts"])
    assert "your usual 7.0 h" in out["note"]
    default = compare([SECOND, long_day])  # no Garmin: the 8-hour default, said plainly
    assert "8-hour night" in default["sleep_basis"] and "under the 8 h" in " ".join(default["facts"])


class FakeClock:
    def now(self):  # type: ignore[no-untyped-def]
        from datetime import datetime

        return datetime(2026, 11, 29, 9, 0)


async def test_engine_reads_real_garmin_nights_and_ignores_demo(db) -> None:  # type: ignore[no-untyped-def]
    from datetime import date, timedelta

    engine = WhatIf(db, clock=FakeClock())
    assert engine.sleep_basis()["from_garmin"] is False  # no nights yet
    for n in range(10):
        d = (date(2026, 11, 28) - timedelta(days=n)).isoformat()
        db.execute("INSERT INTO health_daily(date, sleep_hours, source) VALUES(?,?,?)", (d, 6.5, "garmin"))
    db.execute("INSERT INTO health_daily(date, sleep_hours, source) VALUES(?,?,?)", ("2026-11-29", 11.0, "demo"))
    basis = engine.sleep_basis()
    assert basis["from_garmin"] and basis["target"] == 6.5 and "10 real Garmin nights" in basis["label"]
    out = await engine.compare([SECOND, YMCA])
    assert out["options"][0]["sleep_hours"] == 6.5


async def test_what_if_tool(db) -> None:  # type: ignore[no-untyped-def]
    from basil.skills.registry import ToolRegistry

    registry = ToolRegistry()
    register_whatif_tools(registry, WhatIf(db))
    tool = registry.get("what_if")
    await tool.handler({"action": "save", "option": SECOND}, None)
    await tool.handler({"action": "save", "option": YMCA}, None)
    assert len((await tool.handler({"action": "list"}, None))["saved"]) == 2
    out = await tool.handler({"action": "compare"}, None)  # no names: the saved ones
    assert len(out["options"]) == 2 and "missions_this_week" not in out["options"][0]


async def test_time_moves_every_missions_projection_as_a_stated_assumption(db, clock) -> None:  # type: ignore[no-untyped-def]
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from basil.cos.missions import Missions
    from basil.skills.registry import ToolRegistry

    class Candidacy:
        collected = 10

        def kit(self):
            return {"collected": self.collected, "target": 150, "status": ""}

    cand = Candidacy()
    missions = Missions(db, clock, candidacy=cand)
    for day, n in ((1, 10), (4, 22), (7, 34)):  # 4 signatures a day
        clock.freeze(datetime(2026, 12, day, 12, 0, tzinfo=ZoneInfo("America/Chicago")))
        cand.collected = n
        missions.board()
    school = lambda out: next(m for m in out["missions"] if m["id"] == "school-board")
    same, faster = school(missions.at_pace(1)), school(missions.at_pace(2))
    assert same["moved"] and same["reach"] > faster["reach"]
    assert "at 2x that pace" in faster["then"] and faster["now"] == same["now"]
    assert "stays at 34 of 150" in school(missions.at_pace(0))["then"]
    out = missions.at_pace(2)
    assert "assumption" in out["note"].lower()
    other = next(m for m in out["missions"] if m["id"] == "coaching")
    assert not other["moved"] and other["then"]  # no data: no made-up date
    for bad in (-1, 6, float("nan")):
        with pytest.raises(ValueError):
            missions.at_pace(bad)

    class Hours:
        pass

    hours = Hours()
    hours.missions = missions
    registry = ToolRegistry()
    register_whatif_tools(registry, WhatIf(db, hours))
    run = registry.get("what_if").handler
    assert school(await run({"action": "time", "times": 2}, None))["moved"]
    assert "1.5" in (await run({"action": "time"}, None))["error"]

    engine = WhatIf(db, hours)
    plain = engine.sliders(2)["lines"]
    assert any("at 2x that pace" in line for line in plain) and not any("coaching hours" in line for line in plain)
    assert "changes nothing" in engine.sliders(1, 40)["lines"][-1]  # no saved coaching option
    engine.save({"name": "YMCA", "coaching_hours_week": 6, "monthly_income": 2000})
    assert engine.sliders(1, 40)["lines"][-1] == ("YMCA: $1,040 a month from 6 coaching hours a week at $40/h, "
                                                  "before taxes")
    for times, rate in ((9, None), (1, -1), (1, float("nan"))):
        with pytest.raises(ValueError):
            engine.sliders(times, rate)


async def test_whatif_api_reads_the_sliders(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        ok = await client.get("/api/whatif?times=2&rate=40")
        assert ok.status == 200 and (await ok.json())["lines"]
        assert (await client.get("/api/whatif?times=lots")).status == 400
    finally:
        await client.close()
        await basil.stop()
