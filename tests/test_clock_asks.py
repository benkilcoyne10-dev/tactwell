"""'Is it AM or PM', 'what time zone am I in', 'when do the clocks change'."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from basil.cos.datequestions import clock_answer

TZ = ZoneInfo("America/Chicago")
NOW = datetime(2026, 12, 13, 16, 5, tzinfo=TZ)


@pytest.mark.parametrize("said, reply", [
    ("is it am or pm", "PM. It's 4:05."),
    ("is it AM or PM right now?", "PM. It's 4:05."),
    ("what time zone am I in", "Central time."),
    ("what's my timezone", "Central time."),
    ("when is daylight saving time", "Clocks spring forward Sunday, March 14, 2027."),
    ("when does daylight savings end", "Clocks fall back Sunday, November 7, 2027."),
    ("when do the clocks change", "Clocks spring forward Sunday, March 14, 2027."),
    ("when do clocks fall back", "Clocks fall back Sunday, November 7, 2027."),
])
def test_clock_asks(said: str, reply: str) -> None:
    assert clock_answer(said, NOW, TZ) == reply


def test_a_zone_without_changes_goes_to_the_model() -> None:
    phoenix = ZoneInfo("America/Phoenix")
    assert clock_answer("when do the clocks change", NOW.astimezone(phoenix), phoenix) is None


@pytest.mark.parametrize("said", ["what time zone is my meeting in", "why do the clocks change"])
def test_other_questions_go_to_the_model(said: str) -> None:
    assert clock_answer(said, NOW, TZ) is None


async def test_instant_answers_it(db, clock) -> None:  # type: ignore[no-untyped-def]
    from tests.test_instant import make

    inst, *_ = make(db, clock)
    assert (await inst.answer("is it am or pm", person=True) or "")[:2] in ("AM", "PM")
