"""Readiness and quality belong to one exact model: a look-alike name is not ready, and after a model switch the
choices stay and a local turn uses the new model."""
from __future__ import annotations

import json
from typing import Any

import pytest

from basil.brain.backup import BackupBrain
from basil.brain.local_engine import LocalEngine
from basil.skills.registry import ToolRegistry
from tests.conftest import FakeAnthropic, text_message
from tests.test_backup_brain import fake_streamer
from tests.test_brain_choice_rules import _api
from tests.test_local_engine import FakeModelServer, make_brain, words


@pytest.mark.parametrize("with_backup", [False, True])
async def test_look_alike_model_is_not_ready_and_a_saved_local_choice_never_pays(settings, bus, with_backup) -> None:  # type: ignore[no-untyped-def]
    claude = FakeAnthropic(script=[text_message("Claude must not run.")], create_replies=[text_message("nor this")])
    async with FakeModelServer([words("x")], model="basil-preview") as fake:
        local = LocalEngine(bus, ToolRegistry(), fake.url, "basil", lambda: "S")
        assert await local.ready() is False
        b = make_brain(settings, bus, claude, local, "local")
        b.backup = BackupBrain(bus, streamer=fake_streamer("From the backup.")[0]) if with_backup else None
        if with_backup:
            assert (await b.ask("hi", session="s", source="chat")).engine == "backup"
        else:
            with pytest.raises(Exception):
                await b.ask("hi", session="s", source="chat")
        assert b.first_mind("chat", None, None) == "local"  # still the saved choice
    assert fake.requests == [] and claude.stream_calls == [] and claude.create_calls == []


async def test_readiness_gates_both_choices_then_each_saves_on_its_own(settings, clock) -> None:  # type: ignore[no-untyped-def]
    async with FakeModelServer([], model="basil-preview") as fake:
        basil, client = await _api(settings, clock, fake.url)
        try:
            state = await (await client.get("/api/brain")).json()
            assert state["local"]["ready"] is False  # the HUD disables both unpicked Local buttons on this
            fake.model = "basil"
            basil.local_mind._health = (0.0, False)  # the one-minute cache has expired
            assert (await (await client.get("/api/brain")).json())["local"]["ready"] is True
            for body, want in (({"mode": "local"}, ("local", "claude")), ({"background": "local"}, ("local", "local"))):
                assert (await client.post("/api/brain", json=body)).status == 200
                got = await (await client.get("/api/brain")).json()
                assert (got["mode"], got["background"]) == want
        finally:
            await client.close()
            await basil.stop()


async def test_after_a_model_switch_choices_stay_and_a_local_turn_uses_the_new_model(settings, clock) -> None:  # type: ignore[no-untyped-def]
    async with FakeModelServer([words("From B.")], model="model-b") as fake:
        basil, client = await _api(settings, clock, fake.url)
        try:
            (basil.settings.data_dir / "local_eval.json").write_text(json.dumps(
                {"ran": True, "model": "basil", "ready": True, "verdict": "ready", "at": "2026-12-01T02:00", "n": 10,
                 "passed": 9}), encoding="utf-8")
            assert (await client.post("/api/brain", json={"mode": "local", "background": "local"})).status == 200

            async def models() -> list[dict[str, Any]]:
                return [{"name": "model-b"}]

            async def context_length(model: str) -> int:
                return 100_000

            async def bench(model: str) -> dict[str, Any]:
                return {"model": model, "write_tps": 5.0}

            local = basil.local_mind
            local.models, local.context_length, local.bench = models, context_length, bench
            assert (await client.post("/api/brain/local/model", json={"model": "model-b"})).status == 200
            state = await (await client.get("/api/brain")).json()
            assert (state["mode"], state["background"], state["local"]["model"]) == ("local", "local", "model-b")
            assert (await (await client.get("/api/localeval")).json())["last"]["model"] == "basil"  # the HUD says so
            out = await (await client.post("/api/brain/try", json={"text": "hi", "engine": "local"})).json()
            assert out["engine"] == "local" and fake.requests[-1]["model"] == "model-b"
        finally:
            await client.close()
            await basil.stop()


async def test_a_switch_during_the_readiness_check_never_labels_it_with_the_old_model(settings, clock) -> None:  # type: ignore[no-untyped-def]
    async with FakeModelServer([], model="model-b") as fake:
        basil, client = await _api(settings, clock, fake.url)
        try:
            async def ready() -> bool:  # the switch lands while the model list is being read
                basil.local_mind.use("model-b")
                return True

            basil.local_mind.ready = ready
            local = (await (await client.get("/api/brain")).json())["local"]
            assert (local["model"], local["ready"]) == ("model-b", True)
        finally:
            await client.close()
            await basil.stop()
