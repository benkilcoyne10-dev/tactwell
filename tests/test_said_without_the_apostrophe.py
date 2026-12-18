""""whats the time in London", "who's birthday is next" and "what's my latest note" are answered without the model."""
from basil.cos.braindump import LAST_NOTE
from basil.cos.instant import _THEIR_BIRTHDAY, _TIME_IN


def test_wordings() -> None:
    assert _TIME_IN.match("whats the time in london")
    assert _THEIR_BIRTHDAY.match("who's birthday is next").group("next")
    assert LAST_NOTE.fullmatch("what's my latest note")
