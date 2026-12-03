"""Gym glance mode: the lift log behind "current exercise and last session's numbers", its API and tools."""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from basil.cos.lifts import LiftLog, norm_exercise, register_lift_tools, set_text, top_set
from basil.db import Database


class Clock:
    def __init__(self, when: datetime) -> None:
        self.when = when

    def now(self) -> datetime:
        return self.when


@pytest.fixture
def log(tmp_path):  # type: ignore[no-untyped-def]
    db = Database(tmp_path / "lifts.db")
    clock = Clock(datetime(2026, 12, 3, 18, 0))
    return LiftLog(db, clock), clock


def test_helpers() -> None:
    assert norm_exercise("  Bench   Press ") == "bench press"
    assert set_text({"weight": 185.0, "reps": 5}) == "185×5"
    assert set_text({"weight": 22.5, "reps": 8}) == "22.5×8"
    assert set_text({"weight": 0, "reps": 12}) == "12 reps"
    assert top_set([{"weight": 185, "reps": 5}, {"weight": 185, "reps": 6}, {"weight": 175, "reps": 10}])["reps"] == 6
    assert top_set([]) is None


def test_empty_log_glance(log) -> None:  # type: ignore[no-untyped-def]
    lifts, _ = log
    g = lifts.glance()
    assert g["exercise"] is None and g["today"] == [] and g["last"] is None


def test_glance_shows_current_exercise_and_last_session(log) -> None:  # type: ignore[no-untyped-def]
    lifts, clock = log
    clock.when = datetime(2026, 11, 28, 18, 0)
    lifts.add("Bench press", 5, 175)
    lifts.add("bench press", 5, 185)
    lifts.add("Squat", 5, 225)
    clock.when = datetime(2026, 12, 3, 18, 0)
    lifts.add("Squat", 5, 225)
    lifts.add("Bench Press", 5, 185)
    lifts.add("bench press", 4, 190)
    g = lifts.glance()
    assert g["exercise"] == "bench press" and g["live"] is True
    assert g["today"] == ["185×5", "190×4"]
    assert g["last"]["day"] == "2026-11-28" and g["last"]["top"] == "185×5" and g["last"]["sets"] == ["175×5", "185×5"]
    assert g["last"]["volume"] == 175 * 5 + 185 * 5
    assert g["beat"] is True  # 190 beats 185
    assert [e["exercise"] for e in g["exercises_today"]] == ["squat", "bench press"]


def test_not_beating_and_yesterdays_lift_is_not_live(log) -> None:  # type: ignore[no-untyped-def]
    lifts, clock = log
    clock.when = datetime(2026, 12, 1, 7, 0)
    lifts.add("deadlift", 3, 315)
    clock.when = datetime(2026, 12, 2, 7, 0)
    g = lifts.glance()
    assert g["exercise"] == "deadlift" and g["live"] is False and g["today"] == [] and g["beat"] is None
    assert g["last"]["top"] == "315×3"  # what to beat today
    lifts.add("deadlift", 3, 305)
    assert lifts.glance()["beat"] is False


def test_validation_and_undo(log) -> None:  # type: ignore[no-untyped-def]
    lifts, clock = log
    for bad in [("x", 5, 100), ("bench", 0, 100), ("bench", 500, 100), ("bench", 5, -1), ("bench", 5, 5000)]:
        with pytest.raises(ValueError):
            lifts.add(*bad)
    assert lifts.undo_last() is None
    clock.when -= timedelta(days=1)
    lifts.add("bench", 5, 185)
    clock.when += timedelta(days=1)
    assert lifts.undo_last() is None  # never removes an older day's set
    lifts.add("bench", 5, 815)
    assert lifts.undo_last()["weight"] == 815
    assert lifts.glance()["today"] == []
    assert [h["top"] for h in lifts.history("Bench")] == ["185×5"]


async def test_tools_log_only_from_owner_and_history_reads(log) -> None:  # type: ignore[no-untyped-def]
    lifts, _ = log
    tools = {}
    reg = SimpleNamespace(register=lambda t: tools.__setitem__(t.name, t))
    register_lift_tools(reg, lifts)
    assert tools["log_set"].category == "health" and tools["lift_history"].category == "health"
    out = await tools["log_set"].handler({"exercise": "Pull-ups", "reps": 10}, SimpleNamespace(source="voice"))
    assert out["saved"] == "10 reps" and out["exercise"] == "pull-ups"
    bg = await tools["log_set"].handler({"exercise": "pull-ups", "reps": 10}, SimpleNamespace(source="autonomous"))
    assert "error" in bg
    bad = await tools["log_set"].handler({"exercise": "pull-ups", "reps": 999}, SimpleNamespace(source="chat"))
    assert "error" in bad
    hist = await tools["lift_history"].handler({"exercise": "pull ups"}, SimpleNamespace(source="chat"))
    assert hist["sessions"] == [] and hist["note"]
    hist = await tools["lift_history"].handler({"exercise": "Pull-ups"}, SimpleNamespace(source="chat"))
    assert hist["sessions"][0]["sets"] == ["10 reps"]


async def test_lifts_api(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        assert {"log_set", "lift_history"} <= set(basil.registry.names())
        empty = await (await client.get("/api/gym/lifts")).json()
        assert empty["exercise"] is None
        assert (await client.delete("/api/gym/lifts/last")).status == 404
        assert (await client.post("/api/gym/lifts", json={"exercise": "squat", "reps": 0})).status == 400
        r = await client.post("/api/gym/lifts", json={"exercise": "Squat", "reps": 5, "weight": 225})
        assert r.status == 201
        body = await r.json()
        assert body["glance"]["exercise"] == "squat" and body["glance"]["today"] == ["225×5"]
        undone = await (await client.delete("/api/gym/lifts/last")).json()
        assert undone["undone"]["weight"] == 225 and undone["glance"]["today"] == []
    finally:
        await client.close()
        await basil.stop()


def test_hud_wires_the_glance() -> None:
    hud = Path(__file__).resolve().parent.parent / "hud" / "src" / "components"
    glance = (hud / "GymGlance.tsx").read_text(encoding="utf-8")
    assert '"/api/gym/lifts"' in glance and '"/api/rooms/gym"' in glance and "bg-black" in glance
    assert "clamp(64px,18vw,180px)" in glance  # the clock is the biggest thing on the screen
    assert "<GymGlance" in (hud / "RoomMode.tsx").read_text(encoding="utf-8")
    assert "<GymGlance" in (hud / "Gym.tsx").read_text(encoding="utf-8")


def test_a_two_digit_weight_and_a_light_back_off() -> None:
    from basil.cos.lifts import next_progression, parse_sets

    one, three = parse_sets("bench 95x5"), parse_sets("ohp 95x5x3")
    assert (one["sets"], one["reps"], one["weight"]) == (1, 5, 95.0)
    assert (three["sets"], three["reps"], three["weight"]) == (3, 5, 95.0)
    assert parse_sets("bench 3x8 at 185")["weight"] == 185.0
    low = [{"weight": 20.0, "reps": 6}]
    assert next_progression("lateral raise", low, low)["weight"] == 15.0
