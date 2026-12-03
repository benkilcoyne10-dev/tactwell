"""Readiness-adjusted training: a low day plus a heavy session of the user's own today gives the lighter version of
that session with the numbers behind it. Mocked health summaries and calendars only."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from basil.clock import Clock
from basil.cos.headsup import HeadsUp
from basil.cos.training import intensity, lighter, numbers, own_sessions, register_training_tools, swap_suggestion
from basil.skills.registry import ToolContext, ToolRegistry
from tests.conftest import CHICAGO

NOW = datetime(2026, 12, 3, 8, 30, tzinfo=CHICAGO)
LOW = {"demo": False, "readiness": {"score": 48, "label": "take it easier", "reasons": ["short sleep (5.2 h)"]},
       "latest": {"date": "2026-12-03", "sleep_hours": 5.2, "resting_hr": 58, "hrv": 41, "body_battery": 31},
       "baseline_7d": {"resting_hr": 52, "hrv": 52}, "workouts_7d": [{"date": "2026-12-01", "kind": "strength"}]}
EVENTS = [{"id": "c1", "title": "PT session: Alex M.", "start": "2026-12-03T07:00:00", "end": "2026-12-03T08:00:00"},
          {"id": "c2", "title": "Training with Brady", "start": "2026-12-03T12:00:00", "end": "2026-12-03T13:00:00"},
          {"id": "l1", "title": "Lower body (squat focus)", "start": "2026-12-03T17:00:00", "end": "2026-12-03T18:15:00"},
          {"id": "x", "title": "ENGL 1711 outline", "start": "2026-12-03T14:00:00", "end": "2026-12-03T15:00:00"}]


def is_client(e: dict[str, Any]) -> bool:
    t = f" {e.get('title', '').lower()} "
    return any(k in t for k in ("pt session", "training with", "client"))


def test_intensity_and_lighter_versions_are_specific() -> None:
    assert intensity("Lower body (squat focus)") == "heavy"
    assert intensity("Mobility + easy walk") == "light"
    assert intensity("Workout") == "moderate"
    assert "70%" in lighter("Lower body") and "hinge" in lighter("Legs day")
    assert lighter("Intervals 6x800") == "30–40 min easy zone 2 instead of the hard efforts"
    assert "half the distance" in lighter("Long run")
    assert "hinge" not in lighter("Upper push")


def test_numbers_against_his_own_week() -> None:
    out = numbers(LOW["latest"], LOW["baseline_7d"])
    assert out == ["sleep 5.2 h", "resting HR 58 (+6 vs your week)", "HRV 41 ms (−21% vs your week)", "body battery 31"]
    assert numbers({"sleep_hours": 8, "resting_hr": 52, "hrv": 55, "body_battery": 80}, LOW["baseline_7d"]) == []


def test_own_sessions_skip_clients_and_finished() -> None:
    s = own_sessions(EVENTS, NOW, is_client)
    assert [e["title"] for e in s] == ["Lower body (squat focus)"]
    later = datetime(2026, 12, 3, 18, 30, tzinfo=CHICAGO)
    assert own_sessions(EVENTS, later, is_client) == []


def test_swap_on_a_low_day_with_a_heavy_session() -> None:
    out = swap_suggestion(LOW, EVENTS, NOW, is_client)
    assert out is not None and out["kind"] == "training" and out["session"] == "Lower body (squat focus)"
    assert out["text"] == ("Readiness 48: lighter Lower body (squat focus) at 5 PM? sleep 5.2 h, "
                           "resting HR 58 (+6 vs your week), HRV 41 ms (−21% vs your week)")
    assert "70%" in out["lighter"] and "70%" in out["say"]
    assert not out["urgent"]


def test_no_swap_when_it_doesnt_apply() -> None:
    assert swap_suggestion({**LOW, "demo": True}, EVENTS, NOW, is_client) is None  # simulator samples
    fine = {**LOW, "readiness": {"score": 74, "label": "normal training"}}
    assert swap_suggestion(fine, EVENTS, NOW, is_client) is None
    assert swap_suggestion({**LOW, "readiness": {"score": None}}, EVENTS, NOW, is_client) is None
    stale = {**LOW, "latest": {**LOW["latest"], "date": "2026-11-30"}}
    assert swap_suggestion(stale, EVENTS, NOW, is_client) is None
    trained = {**LOW, "workouts_7d": [{"date": "2026-12-03", "kind": "strength"}]}
    assert swap_suggestion(trained, EVENTS, NOW, is_client) is None
    only_clients = [e for e in EVENTS if is_client(e)]
    assert swap_suggestion(LOW, only_clients, NOW, is_client) is None
    light = [{"id": "m", "title": "Mobility + easy walk", "start": "2026-12-03T17:00:00", "end": "2026-12-03T17:30:00"}]
    assert swap_suggestion(LOW, light, NOW, is_client) is None


def test_never_generic() -> None:
    out = swap_suggestion(LOW, EVENTS, NOW, is_client)
    text = (out["text"] + " " + out["say"]).lower()
    assert not any(g in text for g in ("listen to your body", "stay hydrated", "drink water", "take a break", "don't forget"))


class Health:
    def __init__(self, s: dict[str, Any]) -> None:
        self.s = s

    def summary(self, day: Any) -> dict[str, Any]:
        return self.s


class Cal:
    name = "google"

    def __init__(self, events: list[dict[str, Any]]) -> None:
        self._e = events

    async def events(self, start: Any, end: Any) -> list[dict[str, Any]]:
        return self._e


def _clock() -> Clock:
    c = Clock("America/Chicago")
    c.freeze(NOW)
    return c


async def test_headsup_swaps_replace_the_generic_go_easy_line(db) -> None:  # type: ignore[no-untyped-def]
    hu = HeadsUp(_clock(), db, google=Cal(EVENTS), health=Health(LOW))
    hu.is_client = is_client
    items = await hu.items()
    kinds = [i["kind"] for i in items]
    assert "training" in kinds and not any(i["key"].startswith("health:low:") for i in items)
    # no heavy session today: the usual low-readiness line stays
    hu2 = HeadsUp(_clock(), db, google=Cal([e for e in EVENTS if is_client(e)]), health=Health(LOW))
    hu2.is_client = is_client
    items2 = await hu2.items()
    assert "training" not in [i["kind"] for i in items2] and any(i["key"].startswith("health:low:") for i in items2)


async def test_training_today_tool(db) -> None:  # type: ignore[no-untyped-def]
    reg = ToolRegistry()
    register_training_tools(reg, Health(LOW), Cal(EVENTS), _clock(), is_client)
    out = await reg.get("training_today").handler({}, ToolContext(source="voice"))
    assert out["readiness"] == 48 and out["swap"]["session"] == "Lower body (squat focus)"
    assert [s["title"] for s in out["sessions_today"]] == ["Lower body (squat focus)"]
    reg2 = ToolRegistry()
    register_training_tools(reg2, Health({**LOW, "demo": True}), Cal(EVENTS), _clock(), is_client)
    assert (await reg2.get("training_today").handler({}, ToolContext()))["available"] is False
