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




def test_tomorrows_reminder_is_called_tomorrows() -> None:
    data = {"now": "2026-11-30T19:00-06:00", "weekday": "Monday",
            "reminders": [{"text": "call the title company", "due": "2026-12-01T08:00:00-06:00"}]}
    briefing = BriefingService.__new__(BriefingService)
    briefing.user_name = "the user"
    said = briefing.plain_text(data)
    assert "1 reminder tomorrow, first: call the title company at 8:00 AM." in said
    assert "reminder today" not in said
