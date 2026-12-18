"""'How many days until my birthday' and a bare 'spell Wednesday', answered in code."""
import datetime as dt

import pytest

from basil.cos.instant import Instant


class Clock:
    def now(self):
        return dt.datetime(2026, 12, 13, 9, 0).astimezone()


class DB:
    def __init__(self, birthday):
        self.birthday = birthday

    def one(self, sql, args=()):
        return {"birthday": self.birthday} if "FROM people" in sql else None

    def __getattr__(self, name):  # hit counting and the like
        return lambda *a, **k: None


@pytest.mark.parametrize("said,reply", [
    ("how many days until my birthday", "19 days until your birthday, Friday, January 1."),
    ("when is my birthday", "Your birthday is Friday, January 1."),
])
async def test_birthday(said, reply):
    assert await Instant(Clock(), DB("01-01")).answer(said, person=True) == reply


async def test_no_birthday_saved_goes_to_the_model():
    assert await Instant(Clock(), DB("")).answer("when is my birthday", person=True) is None


async def test_bare_spell():
    inst = Instant(Clock())
    assert await inst.answer("spell Wednesday", person=True) == "Wednesday: W, E, D, N, E, S, D, A, Y."
    assert await inst.answer("spell check", person=True) is None
