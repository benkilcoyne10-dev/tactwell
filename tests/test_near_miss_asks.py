"""Other wordings of answers Basil already has, plus "what's my next deadline"."""
from __future__ import annotations

import pytest

from basil.cos.keydates import KeyDates
from basil.cos.waiting import _ASK
from basil.roadmap import is_debrief_request


@pytest.mark.parametrize("said", ["what did you change last night", "Basil, what did you fix overnight?"])
def test_debrief_wordings(said: str) -> None:
    assert is_debrief_request(said)


@pytest.mark.parametrize("said", ["what am I waiting to hear back about", "what am I still waiting to hear on",
                                  "who owes me a reply", "who still owes me an email"])
def test_waiting_wordings(said: str) -> None:
    assert _ASK.match(said)


def test_owing_money_is_not_the_waiting_list() -> None:
    assert not _ASK.match("who owes me money")


async def test_next_deadline(tmp_path, clock) -> None:  # type: ignore[no-untyped-def]
    dates = KeyDates(tmp_path / "key_dates.yaml", clock)  # the clock says Nov 26 2026
    dates._write([])
    assert await dates.instant("what's my next deadline", True) == (
        "No deadline on your key dates in the next year.", "next_deadline")
    dates.add("2026-12-04", "License renewal")
    dates.add("2026-11-27", "Practice", routine=True)
    said = await dates.instant("How many days until my next deadline?", True)
    assert said == ("Your next deadline is License renewal, Friday, December 4, in 8 days.", "next_deadline")
    assert await dates.instant("what's my next deadline", False) is None
    assert await dates.instant("what's my next move", True) is None


@pytest.mark.parametrize("said", ["what did you change last night", "who owes me a reply",
                                  "what am I waiting to hear back about", "what's my next deadline"])
async def test_the_app_answers_them_before_the_model(settings, clock, said, tmp_path) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from basil.cos.hold import REQUEST_SOURCE

    app = BasilApp(settings, None, clock=clock, background=False, mcp_config={})
    await app.start()
    log = tmp_path / "CHANGELOG_AUTO.md"  # one run shipped last night, so the debrief has something to say
    log.write_text("### 2026-11-26 23:48 · BUILD · Pin to Today (21-pin-to-today) · shipped\n", encoding="utf-8")
    app.roadmap.changelog = log
    try:
        REQUEST_SOURCE.set("voice")
        assert await app.voice.protocol_runner(said)
    finally:
        await app.stop()
