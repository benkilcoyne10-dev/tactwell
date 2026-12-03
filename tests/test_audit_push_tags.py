"""Second audit pass, Nov 30: a phone keeps one notification per tag, so two reminders or alerts must differ."""
from __future__ import annotations

from basil.events import Event
from basil.push import PushService


async def test_each_reminder_and_alert_keeps_its_own_notification(db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    push = PushService(db, tmp_path)
    tags: list[str] = []

    async def fake_send(title, body, tag="basil", url="/", **kw):  # type: ignore[no-untyped-def]
        tags.append(tag)
        return 1

    push.send = fake_send  # type: ignore[method-assign]
    for nid, kind in ((11, "reminder"), (12, "reminder"), (13, "anomaly"), (14, "security"), (15, "checkin"),
                      (16, "checkin")):
        await push.on_notification(Event("notification", {"id": nid, "kind": kind, "text": f"n{nid}", "urgent": True}))
    assert tags == ["basil-reminder-11", "basil-reminder-12", "basil-anomaly-13", "basil-security-14",
                    "basil-checkin", "basil-checkin"]  # a newer check-in still replaces the older one
