"""Garlic sweeps at 03:30, inside quiet hours, and raises a finding once: the phone gets it when quiet ends."""

from types import SimpleNamespace

from basil.db import Database
from basil.push import PushService


async def test_a_night_security_finding_reaches_the_phone_when_quiet_ends(tmp_path) -> None:  # type: ignore[no-untyped-def]
    push = PushService(Database(tmp_path / "basil.db"), tmp_path)
    sent: list[tuple[str, str]] = []

    async def send(title: str, body: str, **_: object) -> int:
        sent.append((title, body))
        return 1

    push.send = send  # type: ignore[method-assign]
    push.subscriptions = lambda: [{}]  # type: ignore[method-assign]  # one phone listens
    quiet = True
    push.quiet_fn = lambda: quiet
    await push.on_notification(SimpleNamespace(data={"kind": "security", "text": "Funnel is on",
                                                     "held_for_quiet": True}))
    await push.flush_quiet()
    assert sent == []  # no 3:30 AM buzz
    quiet = False
    await push.flush_quiet()
    await push.flush_quiet()
    assert sent == [("Security", "Funnel is on")]
