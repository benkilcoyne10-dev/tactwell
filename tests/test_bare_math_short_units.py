"""Sums said without "what's", and unit conversions said with short names."""
from tests.test_instant import make


async def test_bare_math(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    for said, asked in (("7 times 8", "what's 7 times 8"), ("100 divided by 7", "what is 100 divided by 7"),
                        ("20% of 80", "what's 20% of 80"), ("12 plus 30", "what's 12 plus 30")):
        full = await inst.answer(asked, person=True)
        assert full and await inst.answer(said, person=True) == full
    # a bare "x" can be lumber, and words around the sum are not a sum
    for said in ("2 x 4", "7 times 8 is wrong", "meet me 5 times 2 weeks"):
        assert await inst.answer(said, person=True) is None


async def test_short_unit_names(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    for short, long in (("convert 5 miles to km", "convert 5 miles to kilometers"),
                        ("72 f to c", "72 fahrenheit to celsius"), ("180 lbs in kg", "180 pounds in kilos"),
                        ("6 ft in cm", "6 feet in centimeters")):
        full = await inst.answer(long, person=True)
        assert full
        said = await inst.answer(short, person=True)
        assert said and said.split(" is ")[1] == full.split(" is ")[1]
