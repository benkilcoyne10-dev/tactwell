"""Second audit pass, Nov 30: an urgent heads-up already said is never said again after a failure or restart."""
from __future__ import annotations

from typing import Any

import pytest

from basil.cos.headsup import HeadsUp


async def test_a_failure_on_the_second_never_repeats_the_first(db, clock) -> None:  # type: ignore[no-untyped-def]
    said: list[str] = []

    class Notifier:
        async def notify(self, kind: str, text: str) -> None:
            said.append(text)
            if len(said) == 2:
                raise RuntimeError("the speaker went away")  # or a restart cancelling the turn

    headsup = HeadsUp(clock, db)
    headsup.notifier = Notifier()
    a = {"key": "cal:flight:1", "kind": "flight", "text": "UA 12 at 6 PM", "urgent": True}
    b = {"key": "house:garage", "kind": "house", "text": "Garage open", "urgent": True}

    async def items(include_snoozed: bool = False) -> list[dict[str, Any]]:
        return [a, b]

    headsup.items = items  # type: ignore[method-assign]
    with pytest.raises(RuntimeError):
        await headsup.tick()
    assert await headsup.tick() == [] and len(said) == 2  # neither is said a second time
