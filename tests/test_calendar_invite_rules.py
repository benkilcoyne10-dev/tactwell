"""A calendar invite nobody has said yes to never starts a house rule (security review, SR31)."""
from __future__ import annotations

import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from basil.automations.engine import Automations
from basil.db import Database
from basil.integrations.google import GoogleWorkspace

TZ = timezone(timedelta(hours=-6))
AT = datetime(2026, 12, 18, 3, 0, tzinfo=TZ)  # 3 AM: quiet hours, nobody asked for anything


class Service:
    """Google's calendar client, answering with the items given."""

    def __init__(self, items: list[dict[str, Any]]) -> None:
        self.items = items

    def events(self) -> "Service":
        return self

    def list(self, **_: Any) -> "Service":
        return self

    def execute(self) -> dict[str, Any]:
        return {"items": self.items}


class Calendar:
    def __init__(self, items: list[dict[str, Any]]) -> None:
        self.google = object.__new__(GoogleWorkspace)
        self.google._calendar = Service(items)

    async def events(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        return self.google._events_sync(start, end)


class House:
    def __init__(self) -> None:
        self.lights: list[tuple[str, bool]] = []

    async def get_state(self) -> dict[str, Any]:
        return {"rooms": {"hallway": {"name": "Hallway", "light": {"on": False}}}, "mode": "away"}

    async def light_ids(self) -> list[str]:
        return ["hallway"]

    async def set_light(self, room: str, on: bool = True, brightness: Any = None, source: str = "") -> dict[str, Any]:
        self.lights.append((room, on))
        return {}


class Notes:
    quiet_start, quiet_end = "22:00", "07:00"

    async def notify(self, *_: Any, **__: Any) -> dict[str, Any]:
        return {}


class Clock:
    def now(self) -> datetime:
        return AT


def event(**extra: Any) -> dict[str, Any]:
    return {"id": "e1", "summary": "Quick sync", "start": {"dateTime": AT.isoformat()},
            "end": {"dateTime": (AT + timedelta(hours=1)).isoformat()}, **extra}


STRANGER = event(organizer={"email": "someone@example.invalid"},
                 attendees=[{"email": "someone@example.invalid", "organizer": True, "responseStatus": "accepted"},
                            {"email": "owner@example.invalid", "self": True, "responseStatus": "needsAction"}])
OWN = event(organizer={"email": "owner@example.invalid", "self": True})


def lights_after(items: list[dict[str, Any]]) -> list[tuple[str, bool]]:
    async def go(folder: str) -> list[tuple[str, bool]]:
        db = Database(Path(folder) / "t.db")
        house = House()
        try:
            eng = Automations(db, None, Clock(), house, Notes(), google=Calendar(items),
                              time_fn=lambda: AT.timestamp())
            item = await eng.save({"trigger": {"type": "calendar", "when": "start"},
                                   "actions": [{"type": "light", "room": "hallway", "on": True}]})
            eng.mark_checked(item["id"], item["rule"])
            eng.switch(item["id"], True)
            await eng.tick(AT)
            await eng.settle()
            return house.lights
        finally:
            db.close()

    with tempfile.TemporaryDirectory() as folder:
        return asyncio.run(go(folder))


class CalendarInvites(unittest.TestCase):
    def test_a_strangers_unanswered_invite_starts_no_rule(self) -> None:
        self.assertEqual(lights_after([STRANGER]), [])

    def test_the_users_own_event_still_starts_it(self) -> None:
        self.assertEqual(lights_after([OWN]), [("hallway", True)])

    def test_an_invite_the_user_accepted_still_starts_it(self) -> None:
        accepted = {**STRANGER, "attendees": [{**a, "responseStatus": "accepted"} for a in STRANGER["attendees"]]}
        self.assertEqual(lights_after([accepted]), [("hallway", True)])


if __name__ == "__main__":
    unittest.main()
