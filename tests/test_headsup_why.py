""""Why did you tell me that?": the reason behind a heads-up, from its key and kind."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from aiohttp.test_utils import TestClient, TestServer

from basil.app import BasilApp
from basil.cos.headsup import HeadsUp, register_headsup_tools
from basil.cos.headsup_why import why
from basil.server import create_app
from basil.skills.registry import ToolRegistry
from tests.conftest import FakeAnthropic


def test_each_family_has_its_reason_and_unknowns_say_so() -> None:
    assert "55" in why({"key": "health:low:2026-12-01", "kind": "health"})
    assert "20 mph" in why({"key": "wx:wind:2026-12-01", "kind": "weather"})
    assert "airport on your trip" in why({"key": "wx:ORD:2026-12-01T07:00", "kind": "route_weather"})
    assert "snow or ice" in why({"key": "wx:snow:2026-12-01", "kind": "weather"})
    assert "two hours" in why({"key": "cal:flight:x:2026-12-01", "kind": "flight"})
    assert "nothing on it beyond" in why({"key": "mystery:1", "kind": "package"})


def test_every_heads_up_basil_can_raise_has_a_real_reason() -> None:
    """Reads each heads-up key's family out of the source, so a new heads-up can't ship without its why."""
    families: dict[str, str] = {}
    for path in (Path(__file__).resolve().parent.parent / "basil").rglob("*.py"):
        text = path.read_text(encoding="utf-8-sig")
        if "def heads_up" not in text and path.name not in ("headsup.py", "training.py", "people.py", "packages.py",
                                                           "inactivity.py"):
            continue
        for family, kind in re.findall(r'"key": f"([a-z]+(?::[a-z]+)?):[^\n]*?"kind": "([a-z_]+)"', text):
            families[family + ":"] = kind
    # built away from their "kind", so the scan above doesn't see them
    families.update({"date:": "deadline", "pkg:": "package", "bday:": "birthday", "touch:": "touch",
                     "clash:": "deadline"})
    assert len(families) > 25
    silent = [k for k, kind in families.items() if "nothing on it beyond" in why({"key": k + "x", "kind": kind})]
    assert silent == []


async def test_each_tile_on_today_carries_its_reason(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        async def items(include_snoozed: bool = False) -> list[dict[str, Any]]:
            return [{"key": "health:low:today", "kind": "health", "icon": "heart", "text": "Readiness 41"}]

        basil.headsup.items = items  # type: ignore[method-assign]
        feed = await (await client.get("/api/today")).json()
        assert "Garmin" in feed["heads_up"][0]["why"]
    finally:
        await client.close()
        await basil.stop()


async def test_tool_explains_the_last_spoken_one_or_the_one_named(db, clock) -> None:  # type: ignore[no-untyped-def]
    said: list[str] = []

    class Notifier:
        async def notify(self, kind: str, text: str) -> None:
            said.append(text)

    headsup = HeadsUp(clock, db)
    headsup.notifier = Notifier()
    low = {"key": "health:low:today", "kind": "health", "text": "Go easy today: readiness 41", "urgent": False}
    flight = {"key": "cal:flight:1:today", "kind": "flight", "text": "UA 12 at 6 PM", "urgent": True}

    async def items(include_snoozed: bool = False) -> list[dict[str, Any]]:
        return [flight, low]

    headsup.items = items  # type: ignore[method-assign]
    registry = ToolRegistry()
    register_headsup_tools(registry, headsup)
    ask = registry.get("why_heads_up").handler
    assert "haven't spoken" in (await ask({}, None))["error"]
    await headsup.tick()
    assert said and (await ask({}, None))["heads_up"] == flight["text"]
    named = await ask({"which": "readiness"}, None)
    assert named["heads_up"] == low["text"] and "Garmin" in named["why"]
    assert "no matching" in (await ask({"which": "parade"}, None))["error"]
