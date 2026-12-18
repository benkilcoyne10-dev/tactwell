"""'12 an hour for 40 hours', 'how long to drive 200 miles at 70'."""
import pytest

from basil.cos import quicksums


@pytest.mark.parametrize("said, reply", [
    ("how much is 12 an hour for 40 hours", "$480.00 before tax."),
    ("What's $18.50 an hour times 32 hours?", "$592.00 before tax."),
    ("how long to drive 200 miles at 70", "About 2 hours 51 minutes."),
    ("what's 100 miles at 65 miles an hour", "About 1 hour 32 minutes."),
    ("how long does it take to drive 30 miles at 60 mph", "About 30 minutes."),
    ("average of 7 8 and 12", "That's 9."),
    ("what's 8 minute miles for 3 miles", "That's 24:00 total."),
    ("what is 7:30 minute miles for 2 miles", "That's 15:00 total."),
])
def test_rates(said: str, reply: str) -> None:
    assert quicksums.answer(said) == reply


@pytest.mark.parametrize("said", ["how long to drive 200 miles", "what's 12 an hour", "what's 5 miles at 0"])
def test_others_go_to_the_model(said: str) -> None:
    assert quicksums.answer(said) is None
