"""Confirm from the phone: a pending unlock/open sends a push with Confirm and Cancel. Confirm only opens the
HUD's confirm sheet (the gate and PIN apply there); Cancel cancels right from the notification; nothing in a
push can ever confirm. The push lives only as long as the confirmation window."""
from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

from basil.push import PushService, push_payload
from basil.push_actions import ACT_PATH, ActionTokens, perform
from basil.security import ConfirmationManager

SUB = {"endpoint": "https://push.example/abc", "keys": {"p256dh": "x", "auth": "y"}}


def test_confirm_button_may_only_open_a_confirm_sheet():
    p = push_payload("Confirm?", "Unlock the front door", buttons=[
        {"action": "confirm", "title": "Confirm…", "url": "/?confirm=a1b2c3"},
        {"action": "cancel", "title": "Cancel", "url": ACT_PATH + "tok"}])
    assert p["opens"] == {"confirm": "/?confirm=a1b2c3"} and p["acts"] == {"cancel": ACT_PATH + "tok"}
    assert [a["action"] for a in p["actions"]] == ["confirm", "cancel"]
    for bad in ("/api/confirmations/a1b2c3/confirm", "/?confirm=a1b2c3&pin=1234", "https://evil.example/?confirm=1",
                "/?tab=Home", "/?confirm=../x"):
        p = push_payload("x", "y", buttons=[{"action": "confirm", "title": "Confirm", "url": bad}])
        assert "opens" not in p and "actions" not in p


def test_no_token_can_ever_confirm(db):
    tokens = ActionTokens(db)
    for kind in ("confirm", "confirm_action", "unlock", "open_garage"):
        with pytest.raises(ValueError):
            tokens.mint(kind, "a1b2c3")
    # a forged row in settings with a confirm kind is refused when used
    db.set_setting("push.action_tokens", json.dumps({"forged": {"kind": "confirm", "ref": "a1b2c3", "exp": 9e12}}))
    assert tokens.use("forged") is None


async def test_cancel_from_the_notification(db) -> None:  # type: ignore[no-untyped-def]
    cm = ConfirmationManager("", 120)
    ran: list[str] = []

    async def run() -> str:
        ran.append("unlocked")
        return "unlocked"

    action = cm.request("unlock", "Unlock the front door", {"door": "front"}, run, session="console")
    basil = SimpleNamespace(confirmations=cm)
    tokens = ActionTokens(db)
    tok = tokens.mint("confirm_cancel", action.id, ttl_s=120)
    said = await perform(basil, tokens.use(tok))  # type: ignore[arg-type]
    assert said == "Cancelled: Unlock the front door. Nothing changed." and cm.list_pending() == [] and ran == []
    assert tokens.use(tok) is None  # single use
    again = await perform(basil, {"kind": "confirm_cancel", "ref": action.id})
    assert again.startswith("Nothing to cancel")


async def test_confirm_request_push_expires_with_the_window(db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    push = PushService(db, tmp_path)
    sent: list[dict[str, Any]] = []

    async def fake_send(title: str, body: str, tag: str = "basil", url: str = "/", **kw: Any) -> int:
        sent.append({"title": title, "body": body, "tag": tag, "url": url, **kw})
        return 1

    push.send = fake_send  # type: ignore[method-assign]
    await push.confirm_request({"id": "a1b2c3", "description": "Unlock the front door"}, 118, "tok")
    s = sent[0]
    assert s["title"] == "Confirm?" and s["url"] == "/?confirm=a1b2c3" and s["tag"] == "basil-confirm-a1b2c3"
    assert s["ttl"] == 118 and s["expires_in"] == 118
    assert [b["action"] for b in s["buttons"]] == ["confirm", "cancel"]
    assert "nothing happens until you confirm" in s["body"]
    assert await push.confirm_request({"id": "a1b2c3", "description": "x"}, 3, "tok") == 0  # too late to bother
    assert await push.confirm_request({"id": "not hex!", "description": "x"}, 100, "tok") == 0
    assert len(sent) == 1


async def test_send_passes_ttl_and_expiry_to_the_phone(db, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    push = PushService(db, tmp_path)
    db.set_setting("push.subscriptions", json.dumps([{"sub": SUB}]))
    got: list[tuple[str, int]] = []
    monkeypatch.setattr(push, "_send_one", lambda sub, payload, ttl=3600: got.append((payload, ttl)) or 201)
    await push.send("Confirm?", "x", ttl=90, expires_in=90)
    payload, ttl = got[0]
    assert ttl == 90 and json.loads(payload)["expires_in"] == 90


async def test_app_pushes_new_requests_but_not_ones_made_in_the_hud(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from basil.skills.registry import ToolContext
    from tests.conftest import FakeAnthropic

    app = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await app.start()
    try:
        calls: list[tuple[dict[str, Any], float, str]] = []

        async def fake_confirm(action: dict[str, Any], ttl_left: float, cancel_token: str = "") -> int:
            calls.append((action, ttl_left, cancel_token))
            return 1

        app.push.confirm_request = fake_confirm  # type: ignore[method-assign]
        app.db.set_setting("push.subscriptions", json.dumps([{"sub": SUB}]))
        await app.registry.execute("set_lock", {"door": "front", "locked": False},
                                   ToolContext(session="zz-test-voice", source="voice", turn_id=1))
        await app.registry.execute("set_garage", {"open": True}, ToolContext(session="hud", source="hud", turn_id=1))
        for _ in range(5):
            await __import__("asyncio").sleep(0)
        assert len(calls) == 1
        action, left, token = calls[0]
        assert action["description"] == "Unlock the front door" and 0 < left <= app.confirmations.ttl_s
        # the cancel token cancels; the door stays locked and nothing in the push confirmed it
        said = await perform(app, app.push.tokens.use(token))  # type: ignore[arg-type]
        assert said.startswith("Cancelled: Unlock the front door")
        assert app.hardware.home.locks["front"]["locked"] is True
        app.confirmations._changed()  # another change doesn't push the same request twice
        assert len(calls) == 1
    finally:
        await app.stop()
