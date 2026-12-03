"""The inbox walk takes a bare yes only as the turn right after its own question."""
from __future__ import annotations

from typing import Any

from basil.cos.inboxwalk import InboxWalk


class Inbox:
    def __init__(self) -> None:
        self.decided: list[tuple[str, int, bool]] = []
        self.item: dict[str, Any] = {"msg_id": "m1", "sender": "Pat", "summary": "hello",
                                     "proposals": [{"id": 0, "type": "reminder", "title": "call", "status": "pending"}]}

    def pending(self) -> list[dict[str, Any]]:
        return [self.item]

    def get(self, msg_id: str) -> dict[str, Any]:
        return self.item

    async def decide(self, msg_id: str, pid: int, yes: bool) -> dict[str, Any]:
        self.decided.append((msg_id, pid, yes))
        self.item["proposals"][0]["status"] = "approved"
        return {"proposal": {}}


async def test_a_later_sure_approves_nothing() -> None:
    inbox = Inbox()
    walk = InboxWalk(inbox)
    await walk.answer("walk me through my inbox", "voice")
    assert await walk.answer("what's the weather", "voice") is None
    for words in ("sure", "yes", "no"):
        assert await walk.answer(words, "voice") is None
    assert inbox.decided == [] and walk.active
    assert "approve" in (await walk.answer("repeat", "voice") or "").lower()
    await walk.answer("yes", "voice")
    assert inbox.decided == [("m1", 0, True)]
