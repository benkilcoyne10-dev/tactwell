"""Business expenses: only named vendors, one charge counted once, honest when Gmail is missing or fails."""
from __future__ import annotations

import asyncio
from datetime import datetime

from basil.clock import Clock
from basil.cos.expenses import Expenses
from tests.conftest import CHICAGO


def mail(i, sender, day, subject="Your receipt"):  # type: ignore[no-untyped-def]
    return {"id": i, "from": sender, "subject": subject, "snippet": "", "date": f"{day}T09:00:00-06:00"}


class Gmail:
    def __init__(self, mails, bodies):  # type: ignore[no-untyped-def]
        self.mails, self.bodies, self.queries = mails, bodies, []

    async def emails(self, hours=24, limit=10, query=""):  # type: ignore[no-untyped-def]
        self.queries.append(query)
        return self.mails

    async def message_text(self, msg_id):  # type: ignore[no-untyped-def]
        return self.bodies[msg_id]


def build(db, google=None):  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 20, 9, 0, tzinfo=CHICAGO))
    return Expenses(db, clock, google)


def say(e, text, person=True):  # type: ignore[no-untyped-def]
    out = asyncio.run(e.instant(text, person))
    return out and out[0]


def test_named_vendors_are_totalled_by_month(db) -> None:  # type: ignore[no-untyped-def]
    gmail = Gmail(
        [mail("1", "Squarespace <billing@squarespace.com>", "2026-12-03"),
         mail("2", "Squarespace <billing@squarespace.com>", "2026-12-04", "Invoice"),  # the same charge again
         mail("3", "Squarespace <billing@squarespace.com>", "2026-11-03"),
         mail("4", "Netflix <info@netflix.com>", "2026-12-05")],
        {"1": "Total charged $23.00", "2": "Total charged $23.00", "3": "Total charged $23.00",
         "4": "Total charged $15.49"})
    e = build(db, gmail)
    assert "No business vendors named yet" in say(e, "business expenses")
    assert say(e, "Basil, Squarespace is a business expense") == "Squarespace counts as business now."
    assert say(e, "what are my business expenses this month?") == (
        "Business expenses in December so far: $23.00 from 1 receipt in your email. Squarespace $23.00.")
    assert "in November: $23.00" in say(e, "business expenses last month")
    assert 'from:"squarespace"' in gmail.queries[0]
    assert say(e, "stop counting Squarespace") == "I stopped counting Squarespace."
    assert e.vendors() == []


def test_vague_words_background_turns_and_no_gmail(db) -> None:  # type: ignore[no-untyped-def]
    e = build(db)
    assert say(e, "that is a business expense") is None
    assert say(e, "Squarespace is a business expense", person=False) is None
    assert e.vendors() == []
    say(e, "tag Canva as business")
    assert say(e, "business expenses") == "Gmail isn't connected, so I can't read your receipts."


def test_a_failed_read_gives_no_total(db) -> None:  # type: ignore[no-untyped-def]
    e = build(db, Gmail([mail("1", "Canva <a@canva.com>", "2026-12-03")], {}))  # the body read raises
    e.tag("canva")
    assert say(e, "business expenses") == "I couldn't read your receipts just now."
