"""'How many days since January 1st?'"""
from tests.test_instant import make


async def test_days_since(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)  # the test clock is Thursday, November 26, 2026
    for said, want in (("how many days since January 1st", "329 days since Thursday, January 1."),
                       ("how many days has it been since November 25th", "1 day since Wednesday, November 25."),
                       ("how many days ago was December 25th", "336 days since Thursday, December 25."),
                       ("how many days since November 26th", "That's today, Thursday, November 26.")):
        assert await inst.answer(said, person=True) == want, said
    assert await inst.answer("how many days since February 30th", person=True) is None
