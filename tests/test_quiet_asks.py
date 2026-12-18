"""'Is quiet mode on', 'turn off quiet mode' and 'how long have I been focusing' are answered in code."""
from datetime import timedelta

from basil.cos.focus import FocusMode


async def test_ask_elapsed_and_turn_off(db, clock) -> None:  # type: ignore[no-untyped-def]
    focus = FocusMode(db, clock)

    async def say(text: str, person: bool = True) -> str | None:
        out = await focus.instant(text, person)
        return out[0] if out else None

    assert await say("is quiet mode on") == "No, I'm not holding notices."
    assert await say("turn off do not disturb") == "It's already off."
    assert await say("be quiet for an hour")
    assert (await say("is quiet mode on?")).startswith("Yes, holding notices until ")
    clock.advance(timedelta(minutes=20))
    assert await say("how long have I been focusing") == "20 min so far."
    assert await say("turn quiet mode off", person=False) is None
    assert await say("turn quiet mode off") == "Quiet mode is off."
    assert not focus.active()
