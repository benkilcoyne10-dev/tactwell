"""'What's 4 cubed' is arithmetic."""
import pytest

from basil.cos.instant import _ONE_NUMBER, _one_number


@pytest.mark.parametrize("said, reply", [
    ("what's 4 cubed", "That's 64."),
    ("10 cubed", "That's 1,000."),
    ("what's 4 squared", "That's 16."),
])
def test_powers(said: str, reply: str) -> None:
    m = _ONE_NUMBER.match(said)
    assert m and _one_number(m) == reply
