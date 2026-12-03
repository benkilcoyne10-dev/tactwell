"""The app icon's number: real emails waiting, questions waiting on the user, confirmations; never the demo inbox."""
from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

from basil.cos.badge import badge_count, current
from basil.push import PushService


def test_the_count() -> None:
    mail = [{"source": "gmail"}, {"source": "google"}, {"source": "fixture"}, {"source": "demo"}]
    tasks = [{"title": "Which bank for the LLC?"}]
    assert badge_count(mail, tasks, 1) == {"count": 4, "mail": 2, "tasks": 1, "confirm": 1}
    assert badge_count([], [], 0)["count"] == 0  # zero clears the badge
    assert badge_count([{"source": "gmail"}] * 150, [], 0)["count"] == 99


def test_a_part_that_fails_counts_as_nothing() -> None:
    class Broken:
        def pending(self) -> list[Any]:
            raise RuntimeError("db locked")

    app = SimpleNamespace(inbox=Broken(), board=SimpleNamespace(needs_you=lambda: [{"title": "x"}]),
                          confirmations=SimpleNamespace(list_pending=lambda: [1, 2]))
    assert current(app)["count"] == 3


async def test_every_push_carries_the_badge(db, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    push = PushService(db, str(tmp_path))
    push.subscribe({"endpoint": "https://push.example/abc", "keys": {"p256dh": "k", "auth": "a"}})
    sent: list[dict[str, Any]] = []
    monkeypatch.setattr(push, "_send_one", lambda sub, payload, ttl=3600: sent.append(json.loads(payload)) or 201)
    push.badge_fn = lambda: 3  # type: ignore[attr-defined]
    await push.send("Basil", "Dana replied about the deposit")
    assert sent[0]["badge"] == 3
