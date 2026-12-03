"""Gate audit trail (slice 1): every unlock/open request, confirmation, refusal, cancel and expiry is recorded,
and recording never changes what the gate decides."""
from __future__ import annotations

import pytest

from basil.db import Database
from basil.gatelog import GateLog
from basil.security import ConfirmationError, ConfirmationManager, hash_pin


class T:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


async def _done() -> str:
    return "opened"


def _gate(pin: str = "", ttl: float = 120) -> tuple[ConfirmationManager, list[dict], T]:
    t = T()
    gate = ConfirmationManager(hash_pin(pin) if pin else "", ttl_s=ttl, time_fn=t)
    seen: list[dict] = []
    gate.on_audit = seen.append
    return gate, seen, t


async def test_request_and_confirm_are_recorded() -> None:
    gate, seen, _ = _gate()
    a = gate.request("unlock", "Unlock the front door", {"door": "front"}, _done, turn_id=1, session="chat")
    assert await gate.confirm(a.id, source="chat", turn_id=2) == "opened"
    assert [e["event"] for e in seen] == ["requested", "confirmed"]
    assert seen[1]["kind"] == "unlock" and seen[1]["source"] == "chat" and seen[1]["description"] == "Unlock the front door"


async def test_confirming_words_are_kept_without_the_pin() -> None:
    from basil.security import mask_words

    assert mask_words("yes   unlock it,\n PIN 2468") == "yes unlock it, PIN ••••"
    assert len(mask_words("y" * 500)) == 100
    gate, seen, _ = _gate(pin="2468")
    a = gate.request("unlock", "Unlock front", {}, _done)
    assert await gate.confirm(a.id, pin="2468", source="voice", words="yes, 2468, open it") == "opened"
    assert seen[-1]["event"] == "confirmed" and seen[-1]["reason"] == "yes, ••••, open it"
    assert "2468" not in str(seen)


async def test_refusals_carry_the_reason_and_still_refuse() -> None:
    gate, seen, _ = _gate()
    a = gate.request("open_garage", "Open the garage", {}, _done, turn_id=5)
    for kwargs, reason in [({"source": "autonomous"}, "automated"), ({"source": "chat", "turn_id": 5}, "same turn")]:
        with pytest.raises(ConfirmationError):
            await gate.confirm(a.id, **kwargs)
        assert seen[-1]["event"] == "refused" and reason in seen[-1]["reason"]
    with pytest.raises(ConfirmationError):
        await gate.confirm("nope", source="chat", turn_id=9)
    assert seen[-1] == {"event": "refused", "id": "nope", "kind": "", "description": "", "session": "",
                        "source": "chat", "reason": "no such pending action (expired?)"}
    assert [p.id for p in gate.list_pending()] == [a.id]  # still waiting for the user


async def test_wrong_pin_lockout_cancel_and_expiry() -> None:
    gate, seen, t = _gate(pin="2468")
    gate.max_failures = 2
    a = gate.request("unlock", "Unlock back door", {}, _done)
    for _ in range(2):
        with pytest.raises(ConfirmationError):
            await gate.confirm(a.id, pin="0000", source="hud_button")
    with pytest.raises(ConfirmationError):
        await gate.confirm(a.id, pin="2468", source="hud_button")
    assert [e["reason"] for e in seen if e["event"] == "refused"] == ["wrong PIN", "wrong PIN", "PIN locked out"]
    assert gate.cancel(a.id) and seen[-1]["event"] == "cancelled"
    b = gate.request("unlock", "Unlock side door", {}, _done)
    t.now += 500
    assert gate.list_pending() == [] and seen[-1]["event"] == "expired" and seen[-1]["id"] == b.id


async def test_a_broken_recorder_never_blocks_or_allows() -> None:
    gate, _, _ = _gate()
    gate.on_audit = lambda e: 1 / 0
    a = gate.request("unlock", "Unlock", {}, _done, turn_id=1)
    with pytest.raises(ConfirmationError):
        await gate.confirm(a.id, source="autonomous")
    assert await gate.confirm(a.id, source="chat", turn_id=2) == "opened"


def test_gatelog_stores_filters_and_prunes(tmp_path) -> None:  # type: ignore[no-untyped-def]
    t = T()
    log = GateLog(Database(tmp_path / "g.db"), time_fn=t)
    log.add({"event": "requested", "id": "a1", "kind": "unlock", "description": "Unlock front", "source": "chat"})
    log.add({"event": "bogus"})
    t.now += 40 * 86400
    log.add({"event": "refused", "id": "a1", "kind": "unlock", "source": "autonomous", "reason": "automated"})
    assert [r["event"] for r in log.recent(30)] == ["refused"]
    assert [r["event"] for r in log.recent(60)] == ["refused", "requested"]
    assert log.summary(60) == {"requested": 1, "confirmed": 0, "refused": 1, "cancelled": 0, "expired": 0}
    t.now += 100 * 86400
    log.add({"event": "expired", "id": "b2"})
    assert [r["action_id"] for r in log.recent(90)] == ["b2"]  # older than 90 days pruned


async def test_app_wires_the_trail(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    try:
        assert basil.confirmations.on_audit == basil.gatelog.add
        a = basil.confirmations.request("unlock", "zz-test unlock", {}, _done)
        basil.confirmations.cancel(a.id)
        assert [r["event"] for r in basil.gatelog.recent(1)][:2] == ["cancelled", "requested"]
    finally:
        await basil.stop()


def test_every_confirm_path_passes_the_words() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent / "basil"
    assert "words=ctx.user_text" in (root / "tools" / "house.py").read_text(encoding="utf-8")
    assert "words=text)" in (root / "voice" / "pipeline.py").read_text(encoding="utf-8")
    assert 'words="tapped Confirm in the HUD"' in (root / "server.py").read_text(encoding="utf-8")


def test_systems_shows_the_trail_read_only() -> None:
    from pathlib import Path

    src = (Path(__file__).resolve().parent.parent / "hud" / "src" / "components" / "Systems.tsx").read_text(encoding="utf-8")
    assert "<GateTrail version={basil.version} />" in src
    assert '"/api/security/gate-log?days=30"' in src
    block = src.split("function GateTrail", 1)[1]
    assert "post(" not in block and "confirm" not in block.replace("confirmed", "")  # nothing here can act


async def test_gate_log_api_is_read_only(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        basil.confirmations.request("unlock", "zz-test unlock", {}, _done)
        body = await (await client.get("/api/security/gate-log?days=7")).json()
        assert body["days"] == 7 and body["summary"]["requested"] >= 1 and body["events"][0]["kind"] == "unlock"
        assert (await (await client.get("/api/security/gate-log?days=x")).json())["days"] == 30
        assert (await client.post("/api/security/gate-log", json={})).status in (404, 405)
    finally:
        await client.close()
        await basil.stop()
