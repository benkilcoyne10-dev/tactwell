""" "How long ago was November 2nd" counts the days, with no model call."""
from tests.test_instant import make


async def test_how_long_ago_was_a_date(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)  # Thursday, November 26
    for said in ("how long ago was November 2nd", "how long since November 2",
                 "how long has it been since November 2nd", "how many days since November 2"):
        assert str(await inst.answer(said, person=True)).startswith("24 days since"), said
