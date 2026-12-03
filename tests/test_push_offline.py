"""Offline mode: phone notices are held while the internet is down and sent when it's back."""
from __future__ import annotations

import json
from typing import Any

from basil.events import Event
from basil.netwatch import NetWatch
from basil.push import OFFLINE_KEY, PushService

SUB = {"sub": {"endpoint": "https://push.example/abc", "keys": {"p256dh": "x", "auth": "y"}}, "label": "phone"}


def make(db: Any, tmp_path: Any, offline: dict[str, bool]) -> tuple[PushService, list[dict[str, Any]]]:
    db.set_setting("push.subscriptions", json.dumps([SUB]))
    push = PushService(db, tmp_path)
    push.offline_fn = lambda: offline["down"]
    push.time_fn = lambda: 1_000_000.0
    sent: list[dict[str, Any]] = []

    async def fake_send(title: str, body: str, tag: str = "basil", url: str = "/", **kw: Any) -> int:
        sent.append({"title": title, "body": body, "tag": tag, "url": url, **kw})
        return 1

    push.send = fake_send  # type: ignore[method-assign]
    return push, sent


async def test_held_while_down_then_one_as_it_was(db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    state = {"down": True}
    push, sent = make(db, tmp_path, state)
    await push.on_notification(Event("notification", {"kind": "reminder", "text": "Call Xcel about the meter"}))
    assert sent == [] and len(push.held()) == 1
    assert push.held_line() == "One phone notice is waiting; I'll send it when we're back online."
    state["down"] = False
    await push.on_net_back(Event("net.back", {"minutes": 9}))
    assert sent == [{"title": "Reminder", "body": "Call Xcel about the meter", "tag": "basil-reminder",
                     "url": "/?tab=Open%20loops"}]
    assert push.held() == [] and push.held_line() == ""


async def test_several_fold_into_one_quiet_line_and_duplicates_are_held_once(db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    push, sent = make(db, tmp_path, {"down": True})
    for text in ("AA 4482 boards at 5:33 PM", "Your package is out for delivery", "AA 4482 boards at 5:33 PM"):
        await push.on_notification(Event("notification", {"kind": "heads_up", "text": text}))
    await push.on_notification(Event("notification", {"kind": "simulator", "text": "Simulator: motion."}))  # never pushed
    assert len(push.held()) == 2
    assert push.held_line().startswith("2 phone notices are waiting")
    assert await push.flush_held() == 1
    assert sent[0]["title"] == "While the internet was out (2)" and sent[0]["silent"] is True
    assert sent[0]["body"] == "Your package is out for delivery · AA 4482 boards at 5:33 PM"
    assert await push.flush_held() == 0 and len(sent) == 1  # never sent twice


async def test_stale_notices_are_dropped_and_no_phone_means_nothing_held(db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    push, sent = make(db, tmp_path, {"down": True})
    db.set_setting(OFFLINE_KEY, json.dumps([{"title": "Basil", "text": "old news", "kind": "note", "at": 1.0}]))
    assert await push.flush_held() == 0 and sent == []
    db.set_setting("push.subscriptions", "[]")
    await push.on_notification(Event("notification", {"kind": "note", "text": "nobody to tell"}))
    assert push.held() == []


async def test_online_and_a_broken_check_send_right_away(db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    push, sent = make(db, tmp_path, {"down": False})
    await push.on_notification(Event("notification", {"kind": "note", "text": "Prices held."}))
    assert len(sent) == 1 and push.held() == []

    def boom() -> bool:
        raise RuntimeError("netwatch broke")

    push.offline_fn = boom
    await push.on_notification(Event("notification", {"kind": "note", "text": "Still sent."}))
    assert len(sent) == 2


async def test_is_the_internet_down_says_whats_waiting() -> None:
    net = NetWatch(time_fn=lambda: 1000.0)
    net.online, net.down_since = False, 400.0
    net.pending_fn = lambda: "One phone notice is waiting; I'll send it when we're back online."
    assert net.summary().endswith("I'll tell you when it's back. One phone notice is waiting; I'll send it when "
                                  "we're back online.")
    net.pending_fn = lambda: (_ for _ in ()).throw(RuntimeError("x"))
    assert net.summary().endswith("I'll tell you when it's back.")


def test_the_app_wires_it_behind_the_flag() -> None:
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent / "basil" / "app.py").read_text(encoding="utf-8")
    assert 'self.push.offline_fn = lambda: self.netwatch.online is False and self.flags.is_on("23-offline-mode")' in src
    assert 'self.bus.subscribe("net.back", self.push.on_net_back)' in src
