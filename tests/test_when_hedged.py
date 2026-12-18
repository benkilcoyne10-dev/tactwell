"""'In about 20 minutes', 'an hour or so', 'a fortnight' and 'the first of January'."""
from datetime import datetime

import pytest

from basil.cos.instant import _REMIND
from basil.tools.reminders import parse_when

NOW = datetime(2026, 12, 11, 10, 0)


@pytest.mark.parametrize("said,due", [
    ("in about 20 minutes", datetime(2026, 12, 11, 10, 20)),
    ("in around an hour", datetime(2026, 12, 11, 11, 0)),
    ("in an hour or so", datetime(2026, 12, 11, 11, 0)),
    ("in roughly half an hour", datetime(2026, 12, 11, 10, 30)),
    ("in a fortnight", datetime(2026, 12, 25, 10, 0)),
    ("first of january", datetime(2027, 1, 1, 9, 0)),
    ("on the first of january at 5pm", datetime(2027, 1, 1, 17, 0)),
    ("on the first", datetime(2027, 1, 1, 9, 0)),
    ("tomorrow around 4", datetime(2026, 12, 12, 16, 0)),  # a clock time, not a length
])
def test_parse(said: str, due: datetime) -> None:
    assert parse_when(said, NOW) == due


@pytest.mark.parametrize("said,when", [
    ("remind me in about 20 minutes to call mom", "in about 20 minutes"),
    ("remind me to stretch in an hour or so", "in an hour or so"),
    ("remind me in a fortnight to renew the plates", "in a fortnight"),
    ("remind me on the first of january to file", "on the first of january"),
])
def test_instant_hears_them(said: str, when: str) -> None:
    match = next(m for rx in _REMIND if (m := rx.match(said)))
    assert match.group("when") == when
    assert parse_when(when, NOW) > NOW


def test_first_task_is_not_a_date() -> None:
    assert not any(rx.match("remind me the first thing to check") for rx in _REMIND)
