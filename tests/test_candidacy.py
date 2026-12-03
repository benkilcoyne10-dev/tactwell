"""Candidacy kit + signature tracker: range only from the clerk, 25% buffer capped at the max, pace, the card."""
from __future__ import annotations

from datetime import datetime

import pytest

from basil.clock import Clock
from basil.cos.candidacy import Candidacy, parse_range, register_candidacy_tools
from basil.cos.clerk import ClerkPrep
from basil.skills.registry import ToolContext, ToolRegistry
from tests.conftest import CHICAGO


def kit_at(db, moment: datetime) -> tuple[Candidacy, Clock]:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(moment)
    return Candidacy(db, clock, ClerkPrep(db, clock)), clock


@pytest.mark.parametrize("text,expected", [
    ("100 to 200", (100, 200)), ("between 200 and 100", (100, 200)), ("at least 20", (20, None)),
    ("no idea", (None, None)), ("", (None, None)), (None, (None, None)),
])
def test_parse_range(text, expected) -> None:  # type: ignore[no-untyped-def]
    assert parse_range(text) == expected


def test_before_the_clerk_answers_no_range_is_invented(db) -> None:  # type: ignore[no-untyped-def]
    cand, _ = kit_at(db, datetime(2026, 12, 2, 9, tzinfo=CHICAGO))
    kit = cand.log(12, "your town Kwik Trip")
    assert kit["collected"] == 12 and kit["required_min"] is None and kit["target"] is None
    assert "isn't known yet" in kit["status"] and kit["show"] and kit["window_open"]
    assert kit["days_left"] == 34 and kit["forms"] == {"filed": 0, "total": 3}


def test_buffer_pace_and_the_maximum(db) -> None:  # type: ignore[no-untyped-def]
    cand, clock = kit_at(db, datetime(2026, 12, 10, 9, tzinfo=CHICAGO))
    cand.clerk.answer("signatures", "100 to 200")
    kit = cand.log(30, "neighbors", "2026-12-06")
    assert kit["target"] == 125 and kit["under_buffer"]
    assert kit["per_day"] == 4  # 95 more over Dec 10 → Jan 4 (26 days)
    assert kit["status"] == "30 of 125 (the 100 required plus 25%), about 4 a day."
    kit = cand.log(75, "school concert")
    assert kit["status"] == "105 signatures: the 100 minimum is met, 20 short of the 125 buffer for invalid lines."
    kit = cand.log(25)
    assert kit["status"].startswith("130 signatures: past the 125 buffer") and not kit["under_buffer"]
    kit = cand.log(80)
    assert kit["over_max"] and "File no more than 200" in kit["status"]
    # a tight range caps the buffer at the max
    cand.clerk.answer("signatures", "20 to 22")
    assert cand.kit()["target"] == 22


def test_sheets_validate_and_remove(db) -> None:  # type: ignore[no-untyped-def]
    cand, _ = kit_at(db, datetime(2026, 12, 3, 9, tzinfo=CHICAGO))
    with pytest.raises(ValueError):
        cand.log(0)
    with pytest.raises(ValueError):
        cand.log(10, day="Dec 3")
    kit = cand.log(10)
    sid = kit["sheets"][0]["id"]
    assert cand.remove(sid) and not cand.remove(sid) and cand.kit()["collected"] == 0
    db.set_setting("candidacy.sheets", "{bad")
    assert cand.sheets() == []


def test_card_shows_only_in_the_window(db) -> None:  # type: ignore[no-untyped-def]
    cand, _ = kit_at(db, datetime(2026, 11, 27, 9, tzinfo=CHICAGO))
    assert not cand.kit()["show"]  # before Dec 1 with nothing logged: no card on Today
    late, _ = kit_at(db, datetime(2027, 1, 7, 9, tzinfo=CHICAGO))
    assert not late.kit()["show"] and late.kit()["days_left"] == 0
    filed, _ = kit_at(db, datetime(2026, 12, 20, 9, tzinfo=CHICAGO))
    for key in ("nomination", "declaration", "registration"):
        filed.clerk.set_form(key, "filed")
    assert not filed.kit()["show"]  # everything filed: the card retires


@pytest.mark.parametrize("moment,days,left,passed", [
    (datetime(2027, 1, 4, 16, tzinfo=CHICAGO), 1, "1 day to file", False),
    (datetime(2027, 1, 4, 18, tzinfo=CHICAGO), 1, "1 day to file", False),  # said "passed" before
    (datetime(2027, 1, 5, 9, tzinfo=CHICAGO), 0, "due today, 5 PM", False),
    (datetime(2027, 1, 5, 16, 59, tzinfo=CHICAGO), 0, "due today, 5 PM", False),
    (datetime(2027, 1, 5, 17, tzinfo=CHICAGO), 0, "filing deadline passed", True),
    (datetime(2026, 12, 2, 18, tzinfo=CHICAGO), 34, "34 days to file", False),  # the count turns over at midnight
])
def test_the_countdown_counts_calendar_days_through_filing_day(db, moment, days, left, passed) -> None:  # type: ignore[no-untyped-def]
    kit = kit_at(db, moment)[0].kit()
    assert (kit["days_left"], kit["left"], kit["passed"]) == (days, left, passed)


async def test_tools(db) -> None:  # type: ignore[no-untyped-def]
    cand, _ = kit_at(db, datetime(2026, 12, 5, 9, tzinfo=CHICAGO))
    reg = ToolRegistry()
    register_candidacy_tools(reg, cand)
    ctx = ToolContext(source="voice")
    out = await reg.get("signature_sheet").handler({"count": 18, "where": "lacrosse parents"}, ctx)
    assert out["logged"] and out["collected"] == 18
    assert "error" in await reg.get("signature_sheet").handler({"count": 900}, ctx)
    kit = await reg.get("candidacy_kit").handler({}, ctx)
    assert kit["collected"] == 18 and "sheets" not in kit and "never invent" in kit["note"]


async def test_api(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        client = TestClient(TestServer(create_app(basil)))
        await client.start_server()
        try:
            out = await (await client.post("/api/candidacy/sheets", json={"count": 14, "where": "church"})).json()
            assert out["collected"] == 14
            assert (await client.post("/api/candidacy/sheets", json={"count": "x"})).status == 400
            sid = out["sheets"][0]["id"]
            assert (await (await client.post(f"/api/candidacy/sheets/{sid}/remove")).json())["collected"] == 0
            assert (await client.post("/api/candidacy/sheets/nope/remove")).status == 404
            assert "status" in await (await client.get("/api/candidacy")).json()
        finally:
            await client.close()
    finally:
        await basil.stop()


def test_dates_and_form_numbers_are_not_signature_counts() -> None:
    from basil.cos.candidacy import parse_range

    assert parse_range("100 minimum, due Jan 5") == (100, None)
    assert parse_range("for 2027, 100 to 200 on form EL-169 by 1/5/2027") == (100, 200)
