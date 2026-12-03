"""A yes and a cancel mean the thing that is waiting (security review, Nov 30, SR28)."""
from __future__ import annotations

from typing import Any

import pytest

from basil.cos.inboxwalk import InboxWalk
from basil.security import ConfirmationError, ConfirmationManager, said_yes


def test_asking_to_lock_is_not_a_yes_to_unlock() -> None:
    assert not said_yes("ok lock the door") and not said_yes("okay, lock the garage")
    assert said_yes("yes, unlock the front door") and said_yes("yes, open the garage")


@pytest.mark.parametrize("kind,words", [("unlock", "yes, open the garage"), ("open_garage", "yes unlock the front door"),
                                        ("pc_command", "ok open the garage")])
async def test_a_yes_naming_something_else_runs_nothing(kind: str, words: str) -> None:
    gate = ConfirmationManager()
    ran: list[str] = []

    async def run() -> str:
        ran.append(kind)
        return "done"

    action = gate.request(kind, "the waiting thing", {}, run, turn_id=1)
    with pytest.raises(ConfirmationError):
        await gate.confirm(action.id, source="voice", turn_id=2, words=words)
    assert ran == [] and gate.list_pending()
    await gate.confirm(action.id, source="voice", turn_id=3, words="yes")
    assert ran == [kind]


async def test_a_walk_leaves_cancel_to_the_waiting_action() -> None:
    pending: list[Any] = [object()]
    walk = InboxWalk(inbox=None, busy_fn=lambda: bool(pending))
    walk.active, walk._last = True, walk._time()
    for words in ("cancel", "never mind", "cancel that"):
        assert await walk.answer(words, "voice") is None and walk.active
