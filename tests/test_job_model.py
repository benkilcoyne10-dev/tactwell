"""The Haiku switch: scheduled write-ups use it; conversations and asked-for refreshes keep the chat model."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from basil.brain.jobs import HAIKU, JOB_MODEL_KEY, job_model
from basil.cos.rewind import Rewind
from basil.usage import UsageLedger

FACTS = {"date": "2026-11-26", "weekday": "Thursday", "steps_done": ["x"]}


async def test_only_the_scheduled_entry_uses_haiku(db, clock) -> None:
    asked: list[str] = []

    async def create(**kw: Any) -> Any:
        asked.append(kw["model"])
        return SimpleNamespace(content=[SimpleNamespace(text="Entry.")], usage=None)

    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    brain = SimpleNamespace(client=client, available=True, settings=SimpleNamespace(model="claude-opus-5-5"),
                            ledger=UsageLedger(db))
    rewind = Rewind(db, clock, brain=brain)
    await rewind._write(FACTS, batched=True)
    db.set_setting(JOB_MODEL_KEY, "haiku")
    await rewind._write(FACTS, batched=True)
    await rewind._write(FACTS)
    assert asked == ["claude-opus-5-5", HAIKU, "claude-opus-5-5"]
    assert job_model(SimpleNamespace(ledger=None), "m") == "m"
