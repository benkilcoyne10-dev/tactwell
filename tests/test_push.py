"""Which notices reach the phone, and where a tap on them lands."""
from __future__ import annotations

from basil.events import Event
from basil.push import PushService


async def test_one_failing_phone_never_stops_the_others_and_held_notices_wait(db, tmp_path):
    push = PushService(db, tmp_path)
    for name in ("down", "up"):
        push.subscribe({"endpoint": f"https://push.example/{name}", "keys": {"p256dh": "k", "auth": "a"}})
    line_up, got = False, []

    def send_one(sub, payload, ttl=3600):
        if sub["endpoint"].endswith("down") or not line_up:
            raise OSError("no route")
        got.append(payload)
        return 201

    push._send_one = send_one
    push._hold("Basil", "zz-test notice", "note")
    assert await push.flush_held() == 0 and len(push.held()) == 1  # not accepted: still waiting
    line_up = True
    assert await push.flush_held() == 1 and push.held() == [] and len(got) == 1
    assert await push.flush_held() == 0 and len(got) == 1  # never sent twice


async def test_pushes_go_to_the_right_screen_and_simulator_never_pushes(db, tmp_path):
    push = PushService(db, tmp_path)
    sent: list[tuple[str, str, str, str]] = []

    async def fake_send(title, body, tag="basil", url="/"):
        sent.append((title, body, tag, url))
        return 1

    push.send = fake_send  # type: ignore[method-assign]
    await push.on_notification(Event("notification", {"kind": "heads_up", "text": "AA 4482 at 5:33 PM"}))
    await push.on_notification(Event("notification", {"kind": "checkin", "text": "One thing needs you."}))
    await push.on_notification(Event("notification", {"kind": "reminder", "text": "Stretch"}))
    await push.on_notification(Event("notification", {"kind": "simulator", "text": "Simulator: motion."}))
    await push.on_notification(Event("notification", {"kind": "evening", "text": "Tomorrow: …",
                                                      "held_for_quiet": True}))
    # a check-in the user ran himself is answered on the screen he pressed it on, not pushed to his phone too
    await push.on_notification(Event("notification", {"kind": "checkin", "text": "One thing needs you.", "manual": True}))
    await push.on_notification(Event("notification", {"kind": "note", "text": "Black Friday check: prices held."}))
    assert sent.pop() == ("Basil", "Black Friday check: prices held.", "basil-note", "/?tab=Today")  # a script's note
    assert sent[:1] == [("Heads up", "AA 4482 at 5:33 PM", "basil-heads_up", "/?tab=Today")]
    assert sent == [("Heads up", "AA 4482 at 5:33 PM", "basil-heads_up", "/?tab=Today"),
                    ("Check-in", "One thing needs you.", "basil-checkin", "/?tab=Inbox"),
                    ("Reminder", "Stretch", "basil-reminder", "/?tab=Open%20loops")]


async def test_liberty_lines_reach_the_phone_and_just_do_it_stays_off_it(db, tmp_path):
    push = PushService(db, tmp_path)
    sent: list[tuple[str, str]] = []

    async def fake_send(title, body, tag="basil", url="/"):
        sent.append((title, url))
        return 1

    push.send = fake_send  # type: ignore[method-assign]
    await push.on_notification(Event("notification", {"kind": "liberty", "text": "zz-test: light on. Undo?"}))
    await push.on_notification(Event("notification", {"kind": "suggestion", "text": "zz-test: want me to?"}))
    await push.on_notification(Event("notification", {"kind": "anomaly", "text": "zz-test: done", "no_push": True}))
    assert sent == [("Basil did this", "/?tab=Today"), ("Basil asks", "/?tab=Today")]


async def test_a_deal_found_in_quiet_hours_reaches_the_phone_afterwards(db, tmp_path, monkeypatch):
    from basil.events import Event

    push = PushService(db, tmp_path)
    sent: list[tuple[str, str]] = []

    async def send(title, body, **kw):
        sent.append((title, body))
        return 1

    monkeypatch.setattr(push, "send", send)
    monkeypatch.setattr(push, "subscriptions", lambda: [{"sub": {}}])
    quiet = [True]
    push.quiet_fn = lambda: quiet[0]
    for kind, text in (("deal", "Price watch: rack for $300"), ("heads_up", "Snow tonight")):
        await push.on_notification(Event("notification", {"kind": kind, "text": text, "held_for_quiet": True}))
    await push.send_waiting()
    assert sent == []  # nothing buzzes while it is quiet
    quiet[0] = False
    await push.send_waiting()
    await push.send_waiting()
    assert sent == [("Deal found", "Price watch: rack for $300")]  # once; other held kinds stay on the screen
