"""'How many pounds is 100 kilos', answered in code."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("how many pounds is 100 kilos", "100 kilos is 220.46 pounds."),
    ("convert 225 pounds to kilograms", "225 pounds is 102.06 kilograms."),
    ("what's 100 degrees Fahrenheit in Celsius", "100 degrees Fahrenheit is 37.78 degrees Celsius."),
    ("what is -40 celsius in fahrenheit", "-40 degrees Celsius is -40 degrees Fahrenheit."),
    ("how many cups in a gallon", "1 gallon is 16 cups."),
    ("how many ounces are in a cup", "1 cup is 8 ounces."),
    ("how many feet in a mile", "1 mile is 5,280 feet."),
])
async def test_convert(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=False) == reply


@pytest.mark.parametrize("said", ["how many ounces in a mile", "what's 5 pounds in dollars",
                                  "how many days in a year", "convert this to a pdf"])
async def test_left_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None
