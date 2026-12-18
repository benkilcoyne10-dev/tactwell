"""'2 to the power of 10', '3 to the 4th power'."""
from basil.cos.instant import _ONE_NUMBER, _one_number
from tests.test_instant import make


async def test_spoken_powers(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    for said, want in (("what is 2 to the power of 10", "That's 1,024."), ("3 to the 4th power", "That's 81."),
                       ("what's 1.5 to the 2nd power", "That's 2.25."), ("5 to the power of 0", "That's 1.")):
        assert await inst.answer(said, person=True) == want, said


def test_huge_powers_are_left_to_the_model() -> None:
    assert _one_number(_ONE_NUMBER.match("9999999 to the power of 99")) is None
