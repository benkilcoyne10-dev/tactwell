"""'How long until Friday?' counts days, like 'how many days until Friday'."""
from tests.test_instant import make


async def test_how_long_until_a_day(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    for said, want in (("how long until Friday", "1 day until Friday, November 27."),
                       ("how long is it till Christmas", "29 days until Friday, December 25.")):
        assert await inst.answer(said, person=True) == want, said
    # a clock time still gets hours
    assert (await inst.answer("how long until 5 pm", person=True)).startswith("7 hours until")
