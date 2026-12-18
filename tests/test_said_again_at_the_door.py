"""A one-off reminder that rang while he was out is said once more when he's back."""
import asyncio
from datetime import datetime, timedelta, timezone

from basil.clock import Clock
from basil.db import Database
from basil.events import EventBus
from basil.tools.reminders import ReminderService


def test_said_again_once_unless_answered(tmp_path) -> None:
    now = [datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)]
    clock = Clock()
    clock.now = lambda: now[0]  # type: ignore[method-assign]
    said: list[str] = []

    async def notify(payload) -> None:
        said.append(payload["text"])

    service = ReminderService(Database(tmp_path / "t.db"), EventBus(), clock, notify)

    async def scenario() -> None:
        ids = {text: service.add(text, "in 5 minutes")["id"] for text in ("Call Mom", "Trash", "Alarm", "Oil")}
        service.add("Stretch", "in 5 minutes", repeat="daily")
        service.add("Timer", "in 5 minutes", kind="timer")
        await service.on_presence({"state": "away"})
        now[0] += timedelta(minutes=5)
        await service.check_due()
        service.snooze(ids["Trash"], 600)  # answered on the phone
        service.db.execute("UPDATE reminders SET status='cancelled' WHERE id=?", (ids["Oil"],))
        await service.on_presence({"state": "away"})  # a restart while away keeps the list
        said.clear()
        now[0] += timedelta(hours=2)
        await service.on_presence({"state": "home"})
        assert service.get(ids["Call Mom"])["fired_at"] == now[0].timestamp()  # "snooze that" finds it
        assert said == ["Call Mom (it came due while you were out)"]
        await service.on_presence({"state": "home"})
        assert len(said) == 1

    asyncio.run(scenario())
