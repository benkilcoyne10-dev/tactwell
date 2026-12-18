"""The ears often write "3 quarters" for "three quarters"."""
import datetime as dt

import pytest

from basil.cos.instant import Instant


class Clock:
    def now(self):
        return dt.datetime(2026, 12, 13, 9, 0).astimezone()


@pytest.mark.parametrize("said,answer", [("what's 3 quarters of 200", "150"), ("what's 2 thirds of 90", "60")])
async def test_digit_fractions(said, answer):
    reply = await Instant(Clock()).answer(said, person=True)
    assert reply and answer in reply
