"""Three small truths: an empty cart is not a price, a UTC event keeps its local day, and tomorrow's reminder is called tomorrow's. Fakes only."""
from __future__ import annotations

from datetime import datetime

from basil.cos.eventsradar import EventsRadar
from basil.cos.pagewatch import page_price
from basil.tools.briefing import BriefingService
from tests.conftest import CHICAGO


def test_an_empty_cart_is_not_the_price() -> None:
    assert page_price("<p>Cart $0.00</p><p>Boots $189.99</p>") == 189.99
    assert page_price("<p>Cart $0.00</p>") is None


async def test_a_utc_event_keeps_its_local_day(db, clock) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(datetime(2026, 12, 1, 9, tzinfo=CHICAGO))
    ics = ("BEGIN:VEVENT\nSUMMARY:School board candidate forum\nDTSTART:20261204T010000Z\nLOCATION:Library\n"
           "END:VEVENT")

    async def fetch(_url: str) -> str:
        return ics

    db.set_setting("events_radar:feeds", '["https://x.test/cal.ics"]')
    out = await EventsRadar(db, clock, fetch=fetch).scan()
    assert [m["date"] for m in out["matches"]] == ["2026-12-03"]


def test_tomorrows_reminder_is_called_tomorrows() -> None:
    data = {"now": "2026-11-30T19:00-06:00", "weekday": "Monday",
            "reminders": [{"text": "call the title company", "due": "2026-12-01T08:00:00-06:00"}]}
    briefing = BriefingService.__new__(BriefingService)
    briefing.user_name = "the user"
    said = briefing.plain_text(data)
    assert "1 reminder tomorrow, first: call the title company at 8:00 AM." in said
    assert "reminder today" not in said
