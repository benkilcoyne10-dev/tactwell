"""'How many weeks until spring' and 'when does winter start', answered in code."""
from datetime import date

import pytest

from basil.cos import datequestions

TODAY = date(2026, 12, 13)


@pytest.mark.parametrize("said,start", [
    ("how many weeks until spring", "13 weeks and 6 days until spring, "),
    ("how many days until the first day of winter", "8 days until winter, "),
    ("when does winter start", "Winter starts "),
])
def test_season_countdown(said, start):
    reply = datequestions.answer(said, TODAY, None)
    assert reply and reply.startswith(start), reply


@pytest.mark.parametrize("said", ["when does spring break start", "how many days until spring break"])
def test_school_breaks_are_the_models(said):
    assert datequestions.answer(said, TODAY, None) is None
