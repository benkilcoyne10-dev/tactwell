"""'Cancel my last reminder' is answered in code."""
from tests.test_instant import make


async def test_cancels_the_newest_never_an_alarm(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    for said in ("remind me to call mom in 3 hours", "remind me to stretch in 1 hour", "set an alarm for 7 am"):
        assert await inst.answer(said, person=True)
    assert await inst.answer("cancel my last reminder", person=True) == "Cancelled your reminder: Stretch."
    assert await inst.answer("delete the latest reminder", person=True) == "Cancelled your reminder: Call mom."
    assert await inst.answer("cancel my last reminder", person=True) is None
