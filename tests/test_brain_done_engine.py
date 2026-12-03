"""The brain.done wire contract: a model turn always names its engine (claude, local or backup), and every reader
of it treats an explicit "claude" as before. A local turn that fails with fallback off never pays Claude."""
from __future__ import annotations

from typing import Any

import pytest

from basil.brain.backup import BackupBrain
from basil.brain.local_engine import LocalEngine
from basil.skills.registry import ToolRegistry
from tests.conftest import FakeAnthropic, text_message
from tests.test_backup_brain import fake_streamer
from tests.test_brain_choice_rules import _api
from tests.test_local_engine import FakeModelServer, make_brain, words


def _watch(bus, topic: str) -> list[dict[str, Any]]:  # type: ignore[no-untyped-def]
    seen: list[dict[str, Any]] = []

    async def keep(event: Any) -> None:
        seen.append(event.data)

    bus.subscribe(topic, keep)
    return seen


@pytest.mark.parametrize("with_backup", [False, True])
async def test_local_fails_with_fallback_off_zero_paid_calls_error_or_backup(settings, bus, with_backup) -> None:  # type: ignore[no-untyped-def]
    claude = FakeAnthropic(script=[text_message("Claude must not run.")], create_replies=[text_message("nor this")])
    async with FakeModelServer([500], model="basil") as fake:
        b = make_brain(settings, bus, claude, LocalEngine(bus, ToolRegistry(), fake.url, "basil", lambda: "S"), "local")
        b.backup = BackupBrain(bus, streamer=fake_streamer("From the backup.")[0]) if with_backup else None
        done, errors = _watch(bus, "brain.done"), _watch(bus, "brain.error")
        if with_backup:
            reply = await b.ask("hi", session="s", source="chat")
            assert reply.engine == "backup" and reply.backup
            assert [(d["engine"], d.get("backup")) for d in done] == [("backup", True)] and not errors
        else:
            with pytest.raises(Exception):
                await b.ask("hi", session="s", source="chat")
            assert errors and not done  # an error is shown, never a success
    assert len(fake.requests) == 1
    assert claude.stream_calls == [] and claude.create_calls == []  # zero paid calls


@pytest.mark.parametrize("engine", ["claude", "local"])
async def test_brain_try_reports_the_engine_that_answered(settings, clock, engine) -> None:  # type: ignore[no-untyped-def]
    async with FakeModelServer([words("Local.")], model="basil") as fake:
        basil, client = await _api(settings, clock, fake.url)
        try:
            basil.brain.client.script = [text_message("Claude.")]
            out = await (await client.post("/api/brain/try", json={"text": "hi", "engine": engine})).json()
            assert (out["engine"], out["asked"]) == (engine, engine)
        finally:
            await client.close()
            await basil.stop()
