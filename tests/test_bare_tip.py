"""A tip asked without "what's" in front."""
from tests.test_instant import make


async def test_bare_tip(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    asked = await inst.answer("what's a 15% tip on 48 dollars", person=True)
    assert asked
    for said in ("15% tip on 48 dollars", "a 15 percent tip on $48"):
        assert await inst.answer(said, person=True) == asked
    assert await inst.answer("that's a good tip on parking", person=True) is None
    assert await inst.answer("tip on 64 dollars", person=True) == "18 percent is $11.52, 20 percent is $12.80."
