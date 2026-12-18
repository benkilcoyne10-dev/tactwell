"""Plain thanks is answered at once; anything that carries more goes on to the model."""
import asyncio

import pytest

from basil.clock import Clock
from basil.cos.instant import Instant, is_thanks


@pytest.mark.parametrize("said", ["Thank you.", "thanks", "That was fantastic. Thank you.", "Hey Basil, thank you so much!",
                                  "Great, thanks Basil.", "That’s perfect, thank you."])
def test_plain_thanks_is_instant(said):
    assert asyncio.run(Instant(Clock("America/Chicago")).answer(said, True)) == "Anytime."


@pytest.mark.parametrize("said", ["Yes, thank you.", "No thank you.", "Thanks for nothing, try again.",
                                  "Thank you, also add milk to the list.", "That was fantastic.", "great",
                                  "Been awesome."])
def test_more_than_thanks_goes_on(said):
    assert not is_thanks(said)


def test_automated_text_is_left_alone():
    assert asyncio.run(Instant(Clock("America/Chicago")).answer("thank you", False)) is None
