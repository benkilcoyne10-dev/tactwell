"""Training log + progressive overload: '3x8 at 185' shorthand, double progression, stalls, the glance's next."""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from basil.cos.lifts import UNLABELED, LiftLog, next_progression, parse_sets, register_lift_tools, rep_range
from basil.skills.registry import ToolContext, ToolRegistry

CHI = ZoneInfo("America/Chicago")
DAY = datetime(2027, 1, 11, 17, 0, tzinfo=CHI)


def _s(weight: float, *reps: int) -> list[dict]:
    return [{"weight": weight, "reps": r} for r in reps]


@pytest.fixture
def lifts(db, clock):  # type: ignore[no-untyped-def]
    clock.freeze(DAY)
    return LiftLog(db, clock)


def test_shorthand_parses_how_owner_says_it():
    assert parse_sets("bench 3x8 at 185") == {"exercise": "bench", "sets": 3, "reps": 8, "weight": 185.0}
    assert parse_sets("Squat 225 for 5") == {"exercise": "squat", "sets": 1, "reps": 5, "weight": 225.0}
    assert parse_sets("deadlift 315x5x3") == {"exercise": "deadlift", "sets": 3, "reps": 5, "weight": 315.0}
    assert parse_sets("incline bench 4 sets of 10 at 135") == {"exercise": "incline bench", "sets": 4, "reps": 10,
                                                                "weight": 135.0}
    assert parse_sets("3 sets of 12 pull-ups") == {"exercise": "pull-ups", "sets": 3, "reps": 12, "weight": 0.0}
    assert parse_sets("overhead press 3 x 6 @ 115 lbs") == {"exercise": "overhead press", "sets": 3, "reps": 6,
                                                            "weight": 115.0}
    assert parse_sets("felt good today") is None


def test_ranges_by_kind_of_lift():
    assert rep_range("back squat") == (5, 8, 10.0)
    assert rep_range("bench") == (6, 10, 5.0)
    assert rep_range("hammer curl") == (8, 12, 5.0)


def test_double_progression_rules():
    # in the range: same weight, one more rep on every set
    out = next_progression("bench", _s(185, 8, 8, 7))
    assert out["text"] == "3×8 at 185" and out["last"] == "185×8,8,7"
    # every set at the top: add weight, back to the bottom
    out = next_progression("bench", _s(185, 10, 10, 10))
    assert out["text"] == "3×6 at 190" and "add 5 lb" in out["why"]
    assert next_progression("squat", _s(225, 8, 8, 8))["text"] == "3×5 at 235"
    # warm-ups at lighter weights don't count as working sets
    assert next_progression("bench", _s(135, 10) + _s(185, 9, 9))["text"] == "2×10 at 185"
    # under the range once: repeat; twice in a row: back off 10%
    assert next_progression("bench", _s(185, 5, 4))["text"] == "2×6 at 185"
    out = next_progression("bench", _s(185, 5, 4), previous=_s(185, 5, 5))
    assert out["text"] == "2×10 at 165" and "back off 10%" in out["why"]
    # bodyweight: reps first, then harder, never weight added to a 0 lb set
    assert next_progression("pull-ups", _s(0, 8, 7))["text"] == "2×8"
    out = next_progression("pull-ups", _s(0, 15, 15))
    assert out["text"] == "3×12" and out["weight"] == 0.0 and "one more set" in out["why"]


def test_bodyweight_moves_get_harder_without_added_weight() -> None:
    # Saturday's Garmin session: one set of 20 sit-ups, push-ups 12, 12, 14, 12, 12
    sit = next_progression("sit-ups", _s(0, 20))
    assert sit["text"] == "1×21" and sit["weight"] == 0.0 and "V-ups once every set reaches 25" in sit["why"]
    assert next_progression("push-ups", _s(0, 12, 12, 14, 12, 12))["text"] == "5×13"
    squats = next_progression("air squats", _s(0, 15, 15, 15, 15, 5))  # a short last set isn't the new target
    assert squats["text"] == "5×15" and squats["why"] == "get every set to 15 first"
    assert next_progression("air squats", _s(0, 25, 25, 10))["text"] == "3×25"
    # every set at the ceiling: the harder version, reps built back up
    out = next_progression("push-ups", _s(0, 20, 20, 20))
    assert out["text"] == "3×10 decline push-ups" and out["variation"] == "decline push-ups"
    assert next_progression("knee push-ups", _s(0, 20, 21))["text"] == "2×10 push-ups"
    assert next_progression("air squats", _s(0, 25, 25, 26))["text"] == "3×12 Bulgarian split squats"
    assert next_progression("crunches", _s(0, 30))["text"] == "1×12 V-ups"
    assert next_progression("calf raises", _s(0, 25, 25))["text"] == "2×12 single-leg calf raises"
    # no harder version known: one more set, then a slower lowering
    assert next_progression("decline push-ups", _s(0, 20, 20, 20))["text"] == "4×20"
    tempo = next_progression("decline push-ups", _s(0, 20, 20, 20, 20))
    assert tempo["text"] == "4×20, 3 s down" and "3 seconds" in tempo["why"]
    for name in ("sit-ups", "push-ups", "pull-ups", "dips", "air squats", "plank jacks", "burpees", "crunches"):
        for reps in ((5,), (12, 12), (20, 20, 20), (40, 40, 40, 40)):
            nxt = next_progression(name, _s(0, *reps))
            assert nxt["weight"] == 0.0 and " lb" not in nxt["text"] + nxt["why"], (name, reps, nxt)
    assert rep_range("air squats") == (5, 8, 10.0)  # weighted squats keep their own range


def test_unlabeled_sets_never_drive_a_tip(lifts) -> None:  # type: ignore[no-untyped-def]
    day, base = DAY.date().isoformat(), DAY.timestamp() - 3600
    lifts.upsert_garmin(7, 1, day, "push-ups", 12, 0, base, "PUSH_UP")
    lifts.upsert_garmin(7, 3, day, UNLABELED, 15, 0, base + 60, "UNKNOWN")  # newer, but no name
    lifts.upsert_garmin(7, 5, day, UNLABELED, 15, 15, base + 120, "UNKNOWN")
    g = lifts.glance()
    assert g["exercise"] == "push-ups" and g["next"]["text"] == "1×13"
    assert lifts.next_for(UNLABELED) is None and lifts.next_for("Unlabeled") is None
    lifts.db.execute("DELETE FROM lift_sets WHERE exercise='push-ups'")
    g = lifts.glance()  # a day of nothing but unlabeled sets: they show, with no tip
    assert g["exercise"] is None and "next" not in g and g["exercises_today"] == [{"exercise": UNLABELED, "sets": 2}]


async def test_lift_next_says_why_unlabeled_has_no_tip(lifts) -> None:  # type: ignore[no-untyped-def]
    registry = ToolRegistry()
    register_lift_tools(registry, lifts)
    lifts.upsert_garmin(7, 3, DAY.date().isoformat(), UNLABELED, 15, 0, DAY.timestamp(), "UNKNOWN")
    out = (await registry.execute("lift_next", {"exercise": "unlabeled"}, ToolContext(source="chat"))).data
    assert "text" not in out and "no exercise name yet" in out["note"]


def test_log_many_and_glance_shows_next(lifts, clock) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(DAY - timedelta(days=3))
    lifts.add_many("Bench", 3, 8, 185)
    clock.freeze(DAY)
    assert lifts.glance()["next"]["text"] == "3×9 at 185"
    lifts.add_many("bench", 3, 10, 185)
    g = lifts.glance()
    assert g["today"] == ["185×10", "185×10", "185×10"] and g["next"]["text"] == "3×6 at 190"
    assert g["next"]["based_on"] == "2027-01-11"
    with pytest.raises(ValueError):
        lifts.add_many("bench", 0, 8, 185)
    with pytest.raises(ValueError):
        lifts.add_many("bench", 3, 0, 185)
    assert lifts.next_for("squat") is None


async def test_tools(lifts) -> None:  # type: ignore[no-untyped-def]
    registry = ToolRegistry()
    register_lift_tools(registry, lifts)
    chat = ToolContext(session="zz-test", source="chat")
    out = (await registry.execute("log_set", {"exercise": "bench", "sets": 3, "reps": 8, "weight": 185}, chat)).data
    assert out["saved"] == "3× 185×8" and out["next_time"]["text"] == "3×9 at 185"
    nxt = (await registry.execute("lift_next", {"exercise": "Bench"}, chat)).data
    assert nxt["text"] == "3×9 at 185" and "not generic" in nxt["note"]
    assert "note" in (await registry.execute("lift_next", {"exercise": "squat"}, chat)).data
    auto = ToolContext(session="zz-test", source="autonomous")
    assert "error" in (await registry.execute("log_set", {"exercise": "bench", "reps": 8}, auto)).data


async def test_route_shorthand(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    app = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await app.start()
    try:
        async with TestClient(TestServer(create_app(app))) as client:
            resp = await client.post("/api/gym/lifts", json={"text": "bench 3x8 at 185"})
            assert resp.status == 201
            out = await resp.json()
            assert out["glance"]["today"] == ["185×8", "185×8", "185×8"] and out["glance"]["next"]["text"] == "3×9 at 185"
            assert (await client.post("/api/gym/lifts", json={"text": "great session"})).status == 400
    finally:
        await app.stop()
