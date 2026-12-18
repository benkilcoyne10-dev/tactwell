"""Asking for the brief again the same day gives only what changed since the first."""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from basil.tools.briefing import BriefingService, register_briefing_tools


class Google:
    def __init__(self) -> None:
        self.cal: list[dict[str, Any]] = []
        self.mail: list[dict[str, Any]] = []
        self.down = False

    async def events(self, start: Any, end: Any) -> list[dict[str, Any]]:
        if self.down:
            raise RuntimeError("offline")
        return self.cal

    async def emails(self, **kw: Any) -> list[dict[str, Any]]:
        return self.mail


def _event(clock: Any, title: str) -> dict[str, Any]:
    at = (clock.now() + timedelta(hours=2)).isoformat(timespec="minutes")
    return {"title": title, "start": at, "end": at}


async def test_the_second_ask_says_only_what_changed(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    google, spoken, ready = Google(), [], []
    google.cal = [_event(clock, "Dentist")]

    async def speak(text: str, room: Any) -> None:
        spoken.append(text)

    bus.subscribe("briefing.ready", lambda e: ready.append(e))
    service = BriefingService(clock, bus, db, google=google, speak=speak)
    assert "Dentist" in (await service.run())["text"]
    again = (await service.run())["text"]
    assert again.startswith("Nothing's changed since the ") and "Dentist" not in again
    google.cal = [_event(clock, "Lift")]
    google.mail = [{"from": "Ann", "subject": "Gym key", "important": True}]
    third = (await service.run())["text"]
    assert "Lift at " in third and "Dentist is off your calendar" in third and "New mail from Ann" in third
    assert spoken[-1] == third and len(ready) == 1  # no new episode or push for a change list
    google.down = True
    failed = (await service.run())["text"]
    assert "off your calendar" not in failed and "couldn't check: calendar" in failed
    google.down = False
    assert "Lift" in (await service.run(speak=False))["text"]  # the HUD's Refresh stays whole


async def test_the_tool_and_a_new_day(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    service = BriefingService(clock, bus, db, google=Google())
    tools: list[Any] = []
    register_briefing_tools(type("R", (), {"register": lambda _self, t: tools.append(t)})(), service)
    brief = tools[0].handler
    assert "plain_text" in await brief({}, None)
    assert (await brief({}, None))["changes"].startswith("Nothing's changed")
    assert "plain_text" in await brief({"full": True}, None)
    db.set_setting("briefing.said", '{"date": "2000-01-01"}')
    assert "plain_text" in await brief({}, None)


async def test_whats_new_since_the_brief_is_answered_in_code(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    service = BriefingService(clock, bus, db, google=Google())
    ask = "Basil, what's new since the brief?"
    assert await service.instant(ask, True) is None  # no brief yet today
    await service.run(speak=False)
    assert (await service.instant(ask, True) or "").startswith("Nothing's changed")
    assert await service.instant(ask, False) is None  # never for a background turn
    assert await service.instant("what's new in town?", True) is None
