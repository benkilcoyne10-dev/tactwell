"""One mail the model can't answer for never stops the rest being sorted. Fakes only."""
from __future__ import annotations

from typing import Any

from basil.cos.inbox import InboxAgent
from basil.events import EventBus


class Brain:
    available = True

    def over_budget(self) -> bool:
        return False


def _inbox(db, clock, poison: set[str], outage: bool = False) -> tuple[Any, list[list[str]]]:  # type: ignore[no-untyped-def]
    inbox = InboxAgent(db, EventBus(), clock, brain=Brain())
    asked: list[list[str]] = []

    async def ask(batch):  # type: ignore[no-untyped-def]
        ids = [i["msg_id"] for i in batch]
        asked.append(ids)
        if outage:
            raise OSError("offline")
        if poison & set(ids):
            raise ValueError("reply cut off")
        return {i: {"id": i, "kind": "fyi", "summary": "sorted", "proposals": []} for i in ids}

    inbox._ask = ask
    inbox.ingest([{"id": f"m{n:02}", "from": "a@example.com", "subject": "s", "snippet": "t"} for n in range(15)], "gmail")
    return inbox, asked


def _left(db) -> int:  # type: ignore[no-untyped-def]
    return len(db.query("SELECT 1 FROM inbox_items WHERE status='new'"))


async def test_a_bad_mail_is_set_aside_after_two_failures(db, clock) -> None:  # type: ignore[no-untyped-def]
    inbox, asked = _inbox(db, clock, {"m00"})
    for _ in range(2):
        await inbox._triage_new()
    assert _left(db) == 15
    await inbox._triage_new()
    assert _left(db) == 0 and [len(a) for a in asked] == [12, 12, 1, 1, 12, 1]
    rows = {r["msg_id"]: r["summary"] for r in db.query("SELECT msg_id, summary FROM inbox_items")}
    assert rows["m00"] == "(not triaged)" and rows["m01"] == "sorted"


async def test_a_model_that_refuses_everything_sets_aside_one_per_scan(db, clock) -> None:  # type: ignore[no-untyped-def]
    inbox, asked = _inbox(db, clock, {f"m{n:02}" for n in range(15)})
    for _ in range(3):
        await inbox._triage_new()
    assert _left(db) == 14 and len(asked) == 4


async def test_an_outage_counts_against_no_mail(db, clock) -> None:  # type: ignore[no-untyped-def]
    inbox, asked = _inbox(db, clock, set(), outage=True)
    for _ in range(4):
        out = await inbox._triage_new()
    assert _left(db) == 15 and out["triaged"] == 0 and all(len(a) == 12 for a in asked)
