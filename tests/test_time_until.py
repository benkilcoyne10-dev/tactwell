"""'How long until 5 pm' and 'when is Christmas'."""
from datetime import datetime

import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("how long until 5 pm", "2 hours 30 minutes until 5:00 PM."),
    ("how much time do I have until 3:15", "45 minutes until 3:15 PM."),
    ("how long is it till midnight", "9 hours 30 minutes until 12:00 AM tomorrow."),
    ("how many hours until noon", "21 hours 30 minutes until 12:00 PM tomorrow."),
    ("when is Christmas", "Christmas is Friday, December 25."),
    ("what day is New Year's Eve", "New Year's Eve is Thursday, December 31."),
])
async def test_until(db, clock, monkeypatch, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    now = datetime(2026, 11, 26, 14, 30, tzinfo=clock.now().tzinfo)
    monkeypatch.setattr(inst.clock, "now", lambda: now)
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said", ["how long until my flight", "how long until 25", "when is my dentist appointment"])
async def test_left_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None
