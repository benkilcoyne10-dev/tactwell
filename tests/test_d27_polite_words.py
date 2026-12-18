"""D27-3: a request that names one clear device and room acts; it doesn't ask or refuse."""
import pytest

from basil.brain.taint import CONTEXT_ACTS


@pytest.mark.parametrize("said", ["kettle on please", "fan off, thanks", "porch light on now", "lights off please"])
def test_a_polite_word_after_on_or_off_is_still_their_own_ask(said) -> None:  # type: ignore[no-untyped-def]
    assert CONTEXT_ACTS["set_switch"].search(said) and CONTEXT_ACTS["set_light"].search(said)


@pytest.mark.parametrize("said", ["is the kettle on please", "good morning", "what's on today please"])
def test_questions_and_greetings_still_are_not(said) -> None:  # type: ignore[no-untyped-def]
    assert not CONTEXT_ACTS["set_switch"].search(said)
