"""A dropped plural or a swapped "it is" answers like the clean wording."""
import pytest

from test_instant_near_and_ago import ask


@pytest.mark.parametrize("slip,clean", [
    ("how many day until friday", "how many days until friday"),
    ("how many sleep until christmas", "how many sleeps until christmas"),
    ("how many second in an hour", "how many seconds in an hour"),
    ("what time it is", "what time is it"),
    ("what day it is", "what day is it"),
])
async def test_slip_matches_clean(slip, clean):
    said = await ask(clean)
    assert said is not None and await ask(slip) == said
