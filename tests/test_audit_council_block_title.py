"""Screen check, Nov 30: a war council block for 8 AM was titled "Train at 5:12 PM; you're free until 9 PM"."""
from __future__ import annotations

from basil.cos.warcouncil import TODAYS_TIME


def test_a_block_keeps_what_to_do_not_todays_free_time() -> None:
    assert TODAYS_TIME.sub("", "Train at 5:12 PM; you're free until 9 PM") == "Train"
    assert TODAYS_TIME.sub("", "Train at 9 AM; you're free until noon") == "Train"
    assert TODAYS_TIME.sub("", "Get ready for move-in day (Tue Dec 1)") == "Get ready for move-in day (Tue Dec 1)"
    assert TODAYS_TIME.sub("", "Get the signature range from the district clerk") == \
        "Get the signature range from the district clerk"


def test_a_time_in_owners_own_title_stays() -> None:
    from basil.cos.warcouncil import TODAYS_TIME

    said = "Finish the VR&E task: Meet counselor at 2 PM and bring transcript"
    assert TODAYS_TIME.sub("", said) == said
    assert TODAYS_TIME.sub("", "Train at 5:12 PM; you're free until 9 PM") == "Train"
