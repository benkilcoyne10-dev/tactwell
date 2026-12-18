"""'70 degrees in Celsius' converts from the other scale."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said,reply", [
    ("what's 212 degrees in celsius", "212 degrees Fahrenheit is 100 degrees Celsius."),
    ("100 degrees to Fahrenheit", "100 degrees Celsius is 212 degrees Fahrenheit."),
    ("-40 degrees in celsius", "-40 degrees Fahrenheit is -40 degrees Celsius."),
    ("what's 100 degrees Fahrenheit in Celsius", "100 degrees Fahrenheit is 37.78 degrees Celsius."),
])
async def test_degrees(db, clock, said, reply):  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == reply
