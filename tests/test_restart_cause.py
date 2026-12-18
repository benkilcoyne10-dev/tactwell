"""Why the PC restarted, from mocked System log events (1074)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from basil.stopcause import cause

STOPPED = datetime(2026, 12, 11, 9, 38, tzinfo=timezone.utc).timestamp()
CHICAGO = timezone(timedelta(hours=-6))


def restart(program: str, reason: str, at: str = "2026-12-11T09:39:08.1670086Z") -> str:
    return ("<Event xmlns='http://schemas.microsoft.com/win/2004/08/events/event'><System>"
            f"<Provider Name='User32'/><TimeCreated SystemTime='{at}'/></System><EventData>"
            f"<Data Name='param1'>{program}</Data><Data Name='param3'>{reason}</Data></EventData></Event>")


def said(events: str) -> str:
    return cause(STOPPED, CHICAGO, lambda since: "", restarts=lambda since: events)


def test_an_update_restart() -> None:
    events = restart(r"C:\Windows\uus\AMD64\MoUsoCoreWorker.exe (DESKTOP-1)", "Operating System: Service pack (Planned)")
    assert said(events) == "Windows restarted this PC for an update at 3:39 AM."


def test_any_other_restart_names_no_reason() -> None:
    events = restart(r"C:\Windows\explorer.exe (DESKTOP-1)", "Other (Unplanned)")
    assert said(events) == "Windows logged a restart or shutdown of this PC at 3:39 AM."


def test_hours_away_or_unreadable_says_nothing() -> None:
    assert said(restart("x", "y", "2026-12-11T15:00:00Z")) == ""
    assert said("<broken") == ""


def test_an_unreadable_system_log_still_names_a_crash() -> None:
    crash = ("<Event xmlns='http://schemas.microsoft.com/win/2004/08/events/event'><System>"
             "<Provider Name='Application Error'/><TimeCreated SystemTime='2026-12-11T09:39:00Z'/></System>"
             "<EventData><Data>python.exe</Data></EventData></Event>")

    def broken(since: float) -> str:
        raise OSError("no wevtutil here")

    assert cause(STOPPED, CHICAGO, lambda since: crash, restarts=broken).startswith("Windows logged that Python crashed")
