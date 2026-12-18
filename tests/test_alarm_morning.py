"""'Set an alarm for 7 tomorrow morning' has already said AM."""
from basil.cos.instant import _norm
from tests.test_instant import make


async def test_morning_means_am(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    for said in ("set an alarm for 7 tomorrow morning", "wake me up at 6:30 in the morning",
                 "set an alarm for tomorrow morning at 7"):
        assert (await inst.answer(said, person=True)).startswith("Alarm set for "), said


def test_what_stays_unread() -> None:
    # no AM or PM said, and 12 could be either
    for said in ("set an alarm for 7", "set an alarm for 7 tomorrow", "set an alarm for 12 tomorrow morning",
                 "remind me to run at 7 in the morning"):
        assert "am" not in _norm(said).split(), said
