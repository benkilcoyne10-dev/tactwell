"""'A third of 90', 'three quarters of 200'."""
from basil.cos.instant import _ONE_NUMBER
from tests.test_instant import make


async def test_spoken_fractions(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    for said, want in (("what's half of 90", "That's 45."), ("a half of 90", "That's 45."),
                       ("a third of 90", "That's 30."), ("what is a quarter of 80", "That's 20."),
                       ("one fourth of 80", "That's 20."), ("two thirds of 90", "That's 60."),
                       ("what's three quarters of 200", "That's 150."), ("a third of 100", "About 33.3333.")):
        assert await inst.answer(said, person=True) == want, said
    # "quarter of 5" is a clock time, and these aren't sums
    for said in ("quarter of 5", "a quarter of an hour", "a third of 90 people came"):
        assert not _ONE_NUMBER.match(said), said
