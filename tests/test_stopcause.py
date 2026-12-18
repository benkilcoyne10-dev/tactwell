"""Why Basil stopped, from mocked Windows Application log events."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from basil.stopcause import cause
from basil.tools.reminders import ReminderService

STOPPED = datetime(2026, 12, 11, 1, 40, tzinfo=timezone.utc).timestamp()
CHICAGO = timezone(timedelta(hours=-6))


def event(provider: str, program: str, at: str) -> str:
    return ("<Event xmlns='http://schemas.microsoft.com/win/2004/08/events/event'><System>"
            f"<Provider Name='{provider}'/><TimeCreated SystemTime='{at}'/></System>"
            f"<EventData><Data>{program}</Data><Data>3.13</Data></EventData></Event>")


def test_a_hang_near_the_stop_is_named() -> None:
    log = (event("Application Hang", "chrome.exe", "2026-12-11T01:45:00.1234567Z")
           + event("Application Hang", "pythonw.exe", "2026-12-11T01:52:03.1234567Z"))
    assert cause(STOPPED, CHICAGO, lambda since: log) == \
        "Windows logged that Python stopped responding and Windows closed it at 7:52 PM."


def test_a_crash() -> None:
    log = event("Application Error", "python.exe", "2026-12-11T01:41:00Z")
    assert cause(STOPPED, CHICAGO, lambda since: log) == "Windows logged that Python crashed at 7:41 PM."


def test_nothing_logged_or_hours_later_says_nothing() -> None:
    later = event("Application Error", "python.exe", "2026-12-11T05:00:00Z")
    assert cause(STOPPED, CHICAGO, lambda since: "") == ""
    assert cause(STOPPED, CHICAGO, lambda since: later) == ""


def test_an_unreadable_log_says_nothing() -> None:
    def broken(since: float) -> str:
        raise OSError("no wevtutil here")

    assert cause(STOPPED, CHICAGO, broken) == ""


async def test_the_missed_note_carries_the_cause(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    notes: list[dict] = []

    async def notify(payload: dict) -> None:
        notes.append(payload)

    before = ReminderService(db, bus, clock, notify)
    before.add("Take out the trash", "in 10 minutes")
    await before.check_due()
    stopped = clock.now().timestamp()
    clock.advance(timedelta(hours=3))

    after = ReminderService(db, bus, clock, notify)  # the restart
    asked: list[float] = []
    after.stop_cause = lambda since: asked.append(since) or "Windows logged that Python crashed at 7:41 PM."
    await after.check_due()
    assert asked == [stopped]
    assert notes[-1]["text"].endswith("Take out the trash. Windows logged that Python crashed at 7:41 PM.")


async def test_real_gaps_are_kept_and_quick_restarts_are_not(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    await ReminderService(db, bus, clock).check_due()
    clock.advance(timedelta(minutes=2))  # a clean restart
    service = ReminderService(db, bus, clock)
    await service.check_due()
    assert service.outages() == []

    stopped = clock.now().timestamp()
    clock.advance(timedelta(hours=3))
    service = ReminderService(db, bus, clock)
    await service.check_due()
    await service.check_due()
    assert service.outages() == [{"start": stopped, "minutes": 180}]

    for _ in range(8):
        clock.advance(timedelta(minutes=10))
        await service.check_due()
    assert len(service.outages()) == 7
