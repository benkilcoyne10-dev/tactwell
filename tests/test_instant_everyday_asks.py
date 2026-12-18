"""Everyday wordings a probe found going to the model."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said,start", [
    ("do you know what day it is", "Thursday, November 26."),
    ("do you know what the date is today", "Thursday, November 26."),
    ("what's the first day of spring", "Spring"),
    ("pick a number", None),
    ("choose a number for me", None),
])
async def test_everyday_asks(db, clock, said, start):  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    reply = await inst.answer(said, person=True)
    assert reply is not None
    assert reply.endswith(", from 1 to 100.") if start is None else reply.startswith(start)


@pytest.mark.parametrize("said", ["give me a number", "pick a number for the lottery", "do you know what day it was"])
async def test_still_the_models(db, clock, said):  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None
