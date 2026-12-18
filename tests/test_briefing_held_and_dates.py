"""Held notes are only marked seen once said; the plain brief dates old sleep and
all-day events; a launch-list name matches whole words; mail previews are plain text and "last hour" means it."""
from __future__ import annotations

import time
from typing import Any

from basil.cos.checkins import Notifier
from basil.cos.launchlist import LaunchList
from basil.integrations.google import GoogleWorkspace
from basil.tools.briefing import BriefingService


def _hold(db: Any, text: str) -> None:
    db.execute("INSERT INTO notifications(ts, kind, text, held_for_quiet, seen) VALUES(?,?,?,1,0)", (0, "x", text))


async def test_the_plain_brief_keeps_what_it_did_not_say(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    for i in range(1, 6):
        _hold(db, f"note {i}")
    notifier = Notifier.__new__(Notifier)
    notifier.db = db
    out = await BriefingService(clock, bus, db, notifier=notifier).run(speak=False)
    assert "5 notes: note 1. note 2. note 3. 2 more are still held." in out["text"]
    assert [n["text"] for n in notifier.held()] == ["note 4", "note 5"]


async def test_a_note_held_while_the_brief_is_written_stays(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    _hold(db, "gathered")
    notifier = Notifier.__new__(Notifier)
    notifier.db = db

    class Writer:
        available = True

        def reset(self, session: str) -> None:
            pass

        async def ask(self, prompt: str, **kw: Any) -> Any:
            _hold(db, "late")
            return type("R", (), {"text": "Morning."})()

    await BriefingService(clock, bus, db, notifier=notifier, brain=Writer()).run(speak=False)
    assert [n["text"] for n in notifier.held()] == ["late"]


def _plain(db: Any, bus: Any, clock: Any, **data: Any) -> str:
    return BriefingService(clock, bus, db).plain_text({"now": "2026-12-01T07:00-06:00", **data})


def test_old_sleep_is_dated_or_left_out(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    def health(day: str) -> dict:
        return {"readiness": {"score": 70, "label": "fair"}, "latest": {"date": day, "sleep_hours": 6.1}}

    assert "6.1 hours of sleep, readiness" in _plain(db, bus, clock, health=health("2026-12-01"))
    assert "6.1 hours of sleep yesterday, readiness" in _plain(db, bus, clock, health=health("2026-11-30"))
    assert "sleep" not in _plain(db, bus, clock, health=health("2026-11-27"))


def test_a_lock_is_named_in_words(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    text = _plain(db, bus, clock, house={"locks": {"front_door": "UNLOCKED", "garage_entry": "unknown"}})
    assert "House: the front door is unlocked, I can't read the garage entry door." in text


def test_an_all_day_event_has_no_clock_time(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    event = {"title": "Birthday", "start": "2026-12-01T00:00:00-06:00", "end": "2026-12-02T00:00:00-06:00",
             "all_day": True}
    text = _plain(db, bus, clock, calendar=[event])
    assert "Birthday, all day." in text and "12:00" not in text


def test_a_launch_name_matches_whole_words(db, clock) -> None:  # type: ignore[no-untyped-def]
    ll = LaunchList(db, clock, None)
    ll.add("Samantha Reed")
    ll.add("Sal Ortiz")
    assert ll.find("Sam") is None and ll.find("Al") is None
    assert ll.find("sal")["name"] == "Sal Ortiz"
    ll.add("Sal Brandt")
    assert ll.find("Sal") is None and [r["name"] for r in ll.matches("Sal")] == ["Sal Ortiz", "Sal Brandt"]
    assert ll.find("sal brandt")["name"] == "Sal Brandt"


class _Gmail:
    def __init__(self) -> None:
        self.q = ""
        self._reply: Any = None

    def users(self) -> "_Gmail":
        return self

    def messages(self) -> "_Gmail":
        return self

    def list(self, **kw: Any) -> "_Gmail":
        self.q, self._reply = kw["q"], {"messages": [{"id": "m1"}]}
        return self

    def get(self, **kw: Any) -> "_Gmail":
        self._reply = {"id": "m1", "snippet": "You&#39;re &quot;in&quot;", "payload": {"headers": []}}
        return self

    def execute(self) -> Any:
        return self._reply


def test_mail_is_plain_text_and_the_window_is_in_hours() -> None:
    google = GoogleWorkspace("none.json", "none-token.json")
    google._gmail = gmail = _Gmail()
    mails = google._emails_sync(1, 5, "")
    assert mails[0]["snippet"] == "You're \"in\""
    after = int(gmail.q.split()[0].removeprefix("after:"))
    assert abs(time.time() - 3600 - after) < 5
