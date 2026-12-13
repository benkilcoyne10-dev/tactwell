"""D15-10: a long notice reaches the phone whole enough: cut at a word with "…", and small enough for the push
service (4 KB) even in emoji or other scripts. Made-up text only."""
from __future__ import annotations

import json

from basil.push import push_payload

LIMIT = 3800  # bytes of JSON; push services take about 4 KB once encrypted


def test_long_body_is_cut_at_a_word_with_an_ellipsis() -> None:
    body = " ".join(["groceries"] * 60)  # 599 characters
    shown = push_payload("Reminder", body)["body"]
    assert shown.endswith("…") and len(shown) <= 400
    assert shown[:-1].rstrip().endswith("groceries")  # no half word


def test_held_batch_keeps_its_ellipsis() -> None:
    body = ("Back door opened · " * 40)[:477].rstrip() + "…"  # what _send_held makes from many held notices
    assert push_payload("While the internet was out (40)", body)["body"].endswith("…")


async def test_payload_fits_the_push_service_in_any_script(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from basil.db import Database
    from basil.push import PushService

    push = PushService(Database(tmp_path / "t.db"), tmp_path)
    push.subscribe({"endpoint": "https://push.example.invalid/abc", "keys": {"p256dh": "x", "auth": "y"}})
    sent: list[bytes] = []
    monkeypatch.setattr(push, "_send_one", lambda sub, payload, ttl=3600: sent.append(payload.encode()) or 201)
    for unit in ("🙂", "日本語のメモ", "تذكير"):
        await push.send("Reminder", unit * 400, tag="basil-reminder-12", url="/?tab=Today")
        assert len(sent[-1]) <= LIMIT, (unit, len(sent[-1]))
        assert json.loads(sent[-1])["body"].startswith(unit)
