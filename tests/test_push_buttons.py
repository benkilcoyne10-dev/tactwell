"""Buttons on phone notifications, end to end: the payload, the one-time route and the auth exemption."""
from __future__ import annotations

from typing import Any

from basil.events import Event
from basil.push import PushService, push_payload
from basil.push_actions import ACT_PATH, ActionTokens, buttons_for, perform

SUB = {"sub": {"endpoint": "https://push.example/abc", "keys": {"p256dh": "x", "auth": "y"}}, "label": "phone"}


def test_buttons_only_for_notices_about_one_thing(db) -> None:  # type: ignore[no-untyped-def]
    tokens = ActionTokens(db)
    snooze = buttons_for("reminder", {"reminder_id": 7}, tokens)
    assert [b["title"] for b in snooze] == ["✓ Done", "Not now (1 h)"]
    assert all(b["url"].startswith(ACT_PATH) for b in snooze)
    assert tokens.use(snooze[1]["url"][len(ACT_PATH):]) == {"kind": "reminder_snooze", "ref": "7", "minutes": 60}
    done = buttons_for("fresh_start", {"plan_key": "utilities"}, tokens)
    assert [b["title"] for b in done] == ["✓ Done", "Not now"]
    shown = push_payload("Next step", "Call Xcel", buttons=done)  # Not now closes the notification and calls nothing
    assert [a["action"] for a in shown["actions"]] == ["done", "later"] and list(shown["acts"]) == ["done"]
    assert buttons_for("loop", {"loop_id": 3}, tokens)[0]["action"] == "close"
    # a heads-up, a check-in or a reminder with no id gets no buttons: tapping just opens the HUD
    assert buttons_for("heads_up", {}, tokens) == [] and buttons_for("reminder", None, tokens) == []
    assert buttons_for("checkin", {"plan_key": "x"}, tokens) == []


def test_payload_only_accepts_the_one_time_route() -> None:
    good = [{"action": "done", "title": "✓ Done", "url": ACT_PATH + "tok"}]
    p = push_payload("Next step", "Call Xcel", buttons=good)
    assert p["actions"] == [{"action": "done", "title": "✓ Done"}] and p["acts"] == {"done": ACT_PATH + "tok"}
    for bad in ("/api/confirmations/1/confirm", "https://evil.example/api/push/act/x", "/api/house/unlock"):
        p = push_payload("x", "y", buttons=[{"action": "done", "title": "Done", "url": bad}])
        assert "acts" not in p and "actions" not in p
    # the briefing's Play button keeps working beside them, two buttons max
    p = push_payload("Briefing", "…", play_url="/?play=1", buttons=good * 3)
    assert [a["action"] for a in p["actions"]] == ["play", "done"]


async def test_on_notification_mints_buttons_only_with_a_phone(db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    push = PushService(db, tmp_path)
    sent: list[dict[str, Any]] = []

    async def fake_send(title: str, body: str, tag: str = "basil", url: str = "/", **kw: Any) -> int:
        sent.append({"title": title, "tag": tag, **kw})
        return 1

    push.send = fake_send  # type: ignore[method-assign]
    ev = Event("notification", {"kind": "reminder", "text": "Reminder: stretch", "ref": {"reminder_id": 4}})
    await push.on_notification(ev)
    assert "buttons" not in sent[-1]  # nobody subscribed: no tokens minted for nothing
    db.set_setting("push.subscriptions", __import__("json").dumps([SUB]))
    await push.on_notification(ev)
    assert [b["title"] for b in sent[-1]["buttons"]] == ["✓ Done", "Not now (1 h)"]
    await push.on_notification(Event("notification", {"kind": "fresh_start", "text": "Next step: call Xcel.",
                                                      "ref": {"plan_key": "utilities"}}))
    assert sent[-1]["title"] == "Next step" and sent[-1]["buttons"][0]["action"] == "done"


async def test_snooze_brings_a_reminder_back(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.tools.reminders import ReminderService

    rem = ReminderService(db, bus, clock)
    first = rem.add("Stretch", "in 5 minutes", repeat="daily")
    again = rem.snooze(first["id"], 60)
    assert again["text"] == "Stretch" and again["repeat"] == "" and 59 <= again["due_in_min"] <= 60
    assert rem.get(first["id"])["repeat"] == "daily"  # the repeating one keeps its schedule


async def test_done_on_a_reminder_stops_only_that_one(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.tools.reminders import ReminderService

    rem = ReminderService(db, bus, clock)
    rang, daily, waiting = rem.add("Bins", "in 1 minute"), rem.add("Pills", "in 1 minute", repeat="daily"), rem.add("Tea", "in 9 minutes")
    db.execute("UPDATE reminders SET status='fired', fired_at=1 WHERE id=?", (rang["id"],))
    db.execute("UPDATE reminders SET fired_at=1 WHERE id=?", (daily["id"],))
    for r in (rang, daily, waiting):
        assert rem.settle(r["id"])["text"] == r["text"]
    assert [rem.get(r["id"])["status"] for r in (rang, daily, waiting)] == ["cancelled", "pending", "pending"]
    rem.until_done(waiting["id"])
    db.execute("UPDATE reminders SET fired_at=1 WHERE id=?", (waiting["id"],))
    rem.settle(waiting["id"])
    assert rem.get(waiting["id"])["status"] == "cancelled" and rem.done() == []


async def test_perform_runs_each_action(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.board import OpenLoops
    from basil.tools.reminders import ReminderService

    class Fresh:
        marked: list[tuple[str, str]] = []

        async def mark(self, key: str, status: str) -> dict[str, Any]:
            self.marked.append((key, status))
            return {"title": "Set up Xcel"}

        def next(self) -> dict[str, Any]:
            return {"title": "Internet install"}

    class B:
        fresh = Fresh()
        reminders = ReminderService(db, bus, clock)
        loops = OpenLoops(db, bus)

    b = B()
    assert await perform(b, {"kind": "plan_done", "ref": "utilities"}) == "Done: Set up Xcel. Next: Internet install."
    assert b.fresh.marked == [("utilities", "done")]
    r = b.reminders.add("Call Mom", "in 1 minute")
    said = await perform(b, {"kind": "reminder_snooze", "ref": str(r["id"]), "minutes": 10})
    assert said.startswith("Snoozed: Call Mom at ")
    loop = await b.loops.add("Send Dana the brief", "Dana", "i_owe", "")
    assert await perform(b, {"kind": "loop_close", "ref": str(loop["id"])}) == "Closed: Send Dana the brief."
    import pytest

    with pytest.raises(ValueError):
        await perform(b, {"kind": "unlock", "ref": "front"})


async def test_act_route_works_without_the_api_token_and_nothing_else_does(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    settings.api_token = "zz-test-token"
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    remote = {"X-Forwarded-For": "100.64.0.9"}  # as if from the phone over Tailscale
    try:
        rem = basil.reminders.add("zz-test stretch", "in 2 minutes")
        tok = basil.push.tokens.mint("reminder_snooze", rem["id"], minutes=10)
        # the rest of the API still needs the token from off the PC
        assert (await client.get("/api/reminders", headers=remote)).status == 401
        assert (await client.get(f"/api/push/act/{tok}", headers=remote)).status in (401, 405)
        assert (await client.post("/api/push/act/", headers=remote)).status == 401
        r = await client.post(f"/api/push/act/{tok}", headers=remote)
        body = await r.json()
        assert r.status == 200 and body["text"].startswith("Snoozed: zz-test stretch at ")
        assert len([x for x in basil.reminders.list() if x["text"] == "zz-test stretch"]) == 2
        again = await client.post(f"/api/push/act/{tok}", headers=remote)
        assert again.status == 410  # single use
        assert (await client.post("/api/push/act/made-up", headers=remote)).status == 410
    finally:
        await client.close()
        await basil.stop()
