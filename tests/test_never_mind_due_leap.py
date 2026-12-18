""""Never mind the trash reminder", "is there anything due today", "is next year a leap year"."""
from basil.cos.instant import _DUE, _LEAP, _REMIND_CANCEL


def test_wordings():
    for said in ("never mind the trash reminder", "nevermind my trash reminder", "forget about the trash reminder"):
        assert _REMIND_CANCEL.match(said)["name"] == "trash", said
    assert _REMIND_CANCEL.match("never mind") is None
    assert _DUE.match("is there anything due today")["when"] == "today"
    assert _LEAP.match("is next year a leap year")["next"]
