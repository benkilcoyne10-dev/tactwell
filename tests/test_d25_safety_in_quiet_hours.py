"""Water leaks, smoke and carbon monoxide are said in quiet hours, at 3 AM, whoever raised them; other lines still wait."""
from __future__ import annotations

import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

from basil.clock import Clock
from basil.cos.checkins import Notifier
from basil.events import EventBus

TZ = ZoneInfo("America/Chicago")


def test_leak_smoke_and_co_are_never_held_for_quiet_hours(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock()
    clock.freeze(datetime(2027, 1, 4, 3, 0, tzinfo=TZ))  # 3 AM: quiet hours
    said: list[str] = []

    async def speak(text: str, room: str | None = None) -> bool:
        said.append(text)
        return True

    n = Notifier(db, EventBus(), clock, speak)

    async def go() -> list[dict]:
        return [await n.notify("anomaly", "Water leak: the basement sensor reads wet."),
                await n.notify("smoke", "The hallway smoke alarm is sounding."),
                await n.notify("automation", "Carbon monoxide detected by the garage detector."),
                await n.notify("anomaly", "The back door has been open for 10 minutes."),
                await n.notify("checkin", "Did the sample parcel arrive?")]

    out = asyncio.run(go())
    assert [(o["spoken"], o["held_for_quiet"]) for o in out[:3]] == [(True, False)] * 3
    assert all(o["urgent"] for o in out[:3])
    assert [o["held_for_quiet"] for o in out[3:]] == [True, True]  # everything else still waits for morning
    assert len(said) == 3
