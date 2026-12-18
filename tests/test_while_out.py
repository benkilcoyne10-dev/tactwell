from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

from basil.skills.registry import ToolContext, ToolRegistry
from basil.tools.while_out import parse_moment, register_while_out_tools, say, summarize

TZ = timezone(timedelta(hours=-6))
NOW = datetime(2026, 12, 11, 18, 0, tzinfo=TZ)
MAP = {"rooms": {"kitchen": {"motion": "binary_sensor.kitchen_motion"},
                 "gym": {"motion": "binary_sensor.garage_motion"}},
       "doors": {"front": "binary_sensor.front_door_contact"}}


def row(entity: str, state: str, stamp: str) -> dict[str, Any]:
    return {"entity_id": entity, "state": state, "last_changed": stamp}


HISTORY = [
    [row("binary_sensor.kitchen_motion", "off", "2026-12-11T20:00:00+00:00"),  # before the window
     row("binary_sensor.kitchen_motion", "on", "2026-12-11T21:10:00+00:00"),  # 15:10 local
     row("binary_sensor.kitchen_motion", "off", "2026-12-11T21:11:00+00:00"),
     row("binary_sensor.kitchen_motion", "on", "2026-12-11T22:30:00+00:00")],  # 16:30
    [row("binary_sensor.front_door_contact", "on", "2026-12-11T21:05:00+00:00"),  # 15:05 opened
     row("binary_sensor.front_door_contact", "off", "2026-12-11T21:06:00+00:00"),
     row("binary_sensor.front_door_contact", "unavailable", "2026-12-11T22:00:00+00:00")],
    [row("sensor.unrelated", "on", "2026-12-11T21:30:00+00:00")],
]
SINCE = datetime(2026, 12, 11, 15, 0, tzinfo=TZ)


def test_parse_moment():
    assert parse_moment("3 hours ago", NOW) == NOW - timedelta(hours=3)
    assert parse_moment("45 min ago", NOW) == NOW - timedelta(minutes=45)
    assert parse_moment("2026-12-11T15:30", NOW) == datetime(2026, 12, 11, 15, 30, tzinfo=TZ)
    assert parse_moment("whenever", NOW) is None
    assert parse_moment(None, NOW) is None


def test_summarize_groups_by_room_in_order():
    result = summarize(HISTORY, MAP, SINCE, NOW, TZ)
    rooms = {r["room"]: r["events"] for r in result["rooms"]}
    assert [r["room"] for r in result["rooms"]] == ["front", "kitchen"]  # earliest event first
    assert rooms["front"] == {"opened": {"count": 1, "times": ["15:05"], "more": 0},
                              "closed": {"count": 1, "times": ["15:06"], "more": 0}}
    assert rooms["kitchen"]["motion"] == {"count": 2, "times": ["15:10", "16:30"], "more": 0}
    assert not result["quiet"]
    assert "Kitchen: motion 2x (15:10, 16:30)" in say(result)


def test_unavailable_off_and_unwatched_are_ignored():
    result = summarize(HISTORY, MAP, SINCE, NOW, TZ)
    assert "unrelated" not in str(result)
    assert "unavailable" not in str(result)


def test_quiet_window_says_so():
    result = summarize([], MAP, SINCE, NOW, TZ)
    assert result["quiet"] and "no door or motion changes" in say(result)


def test_long_lists_are_capped_but_counted():
    rows = [row("binary_sensor.kitchen_motion", "on", f"2026-12-11T21:{m:02d}:00+00:00") for m in range(10)]
    result = summarize([rows], MAP, SINCE, NOW, TZ)
    motion = result["rooms"][0]["events"]["motion"]
    assert motion["count"] == 10 and len(motion["times"]) == 6 and motion["more"] == 4


class FakeHome:
    mode = "live"
    map = MAP

    def __init__(self, reply: Any = None, boom: Exception | None = None) -> None:
        self.reply, self.boom, self.path = reply, boom, ""

    async def _get(self, path: str) -> Any:
        self.path = path
        if self.boom:
            raise self.boom
        return self.reply


def run_tool(home: Any, args: dict[str, Any]) -> dict[str, Any]:
    registry = ToolRegistry()
    clock = SimpleNamespace(now=lambda: NOW)
    register_while_out_tools(registry, SimpleNamespace(home=home), clock)
    tool = registry.get("what_happened_while_out")
    ctx = ToolContext(source="chat", session="zz-test")
    return asyncio.run(tool.handler(args, ctx))


def test_tool_reads_history_and_summarizes():
    home = FakeHome(HISTORY)
    out = run_tool(home, {"since": "3 hours ago"})
    assert out["status"] == "ok" and "Front" in out["summary"]
    assert "filter_entity_id=binary_sensor.front_door_contact,binary_sensor.garage_motion" in home.path
    assert "minimal_response" in home.path


def test_tool_says_when_history_is_missing():
    assert run_tool(FakeHome(boom=ConnectionError("x")), {"since": "3 hours ago"})["status"] == "no_history"
    assert run_tool(FakeHome([]), {"since": "3 hours ago"})["status"] == "no_history"
    sim = SimpleNamespace(mode="simulator", map=MAP)
    assert run_tool(sim, {"since": "3 hours ago"})["status"] == "no_history"


def test_tool_needs_a_usable_window():
    assert run_tool(FakeHome(HISTORY), {"since": "soon"})["status"] == "need_time"
    assert run_tool(FakeHome(HISTORY), {"since": "1 hour ago", "until": "2 hours ago"})["status"] == "need_time"
