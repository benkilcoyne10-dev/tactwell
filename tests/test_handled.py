"""Handled for you: replies drafted, prep notes and follow-ups, each once, nothing ever sent."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from basil.autonomy.ladder import AutonomyLadder
from basil.cos.handled import Handled
from basil.db import Database

CHI = ZoneInfo("America/Chicago")
NOW = datetime(2026, 12, 22, 9, 0, tzinfo=CHI)


class Google:
    name, can_write = "google", True

    def __init__(self, events=()):  # type: ignore[no-untyped-def]
        self.rows, self.drafts, self.broken = list(events), [], set()

    async def events(self, start, end):  # type: ignore[no-untyped-def]
        return self.rows

    async def create_draft(self, to, subject, body, reply_to_id=""):  # type: ignore[no-untyped-def]
        if reply_to_id in self.broken:
            raise RuntimeError("gone")
        self.drafts.append((to, subject, body, reply_to_id))


class Inbox:
    def __init__(self, items):  # type: ignore[no-untyped-def]
        self.rows = {i["msg_id"]: i for i in items}

    def get(self, msg_id):  # type: ignore[no-untyped-def]
        return self.rows.get(msg_id)

    def _known(self, item):  # type: ignore[no-untyped-def]
        return item["sender"].startswith("Dana")

    def answered_before(self, item):  # type: ignore[no-untyped-def]
        return True

    async def reply_to(self, msg_id):  # type: ignore[no-untyped-def]
        return self.rows[msg_id]["sender"]

    def gmail_link(self, item):  # type: ignore[no-untyped-def]
        return f"https://mail.google.com/mail/u/0/#all/{item['msg_id']}"


def _mail(msg_id, sender="Dana Reyes <dana@x.example>", draft="Tuesday works.", **more):  # type: ignore[no-untyped-def]
    return {"msg_id": msg_id, "sender": sender, "subject": "Lunch", "replied": "",
            "proposals": [{"type": "draft_reply", "status": "pending", "draft": draft}], **more}


def _make(tmp_path, *, google=None, mails=(), level="tell", gmail=False, **parts):  # type: ignore[no-untyped-def]
    db = Database(tmp_path / "t.db")
    db.conn.executescript("CREATE TABLE IF NOT EXISTS inbox_items(msg_id TEXT PRIMARY KEY, status TEXT, replied TEXT, "
                          "kind TEXT, created_at REAL)")
    clock = SimpleNamespace(now=lambda: NOW)
    for n, m in enumerate(mails):
        db.execute("INSERT INTO inbox_items(msg_id, status, replied, kind, created_at) VALUES(?,?,?,?,?)",
                   (m["msg_id"], "open", "", "reply_needed", NOW.timestamp() - 60 * (n + 1)))
    ladder = AutonomyLadder(db, clock)
    ladder.set_level("drafts", level, "hud")
    if gmail:
        ladder.set_level("mail_drafts", "tell", "hud")
    return Handled(db, clock, google=google or Google(), inbox=Inbox(mails), ladder=ladder,
                   time_fn=lambda: NOW.timestamp(), **parts)


async def test_a_reply_is_written_once_for_known_people_and_stays_here(tmp_path) -> None:  # type: ignore[no-untyped-def]
    mails = [_mail("a"), _mail("b", sender="Sales <s@y.example>"), _mail("c", draft="See you at [time].")]
    google = Google()
    h = _make(tmp_path, google=google, mails=mails)
    assert await h.run() == 2 and await h.run() == 0  # a restart or a second round adds nothing
    assert google.drafts == []  # nothing goes to their Gmail until they turn that on
    items = {i["body"]: i for i in h.view()["items"]}
    assert items["Tuesday works."]["title"] == "Wrote your reply to Dana Reyes" and items["Tuesday works."]["copy"]
    assert items["See you at [time]."]["left"] == "Fill in time, then send"
    mails[0]["replied"] = "2026-12-22T09:05"
    await h.run()
    assert [i["body"] for i in h.view()["items"]] == ["See you at [time]."]  # answered: off the list


async def test_gmail_drafts_only_when_turned_on(tmp_path) -> None:  # type: ignore[no-untyped-def]
    google = Google()
    google.broken = {"d"}
    h = _make(tmp_path, google=google, mails=[_mail("a"), _mail("d")], gmail=True)
    assert await h.run() == 2 and [d[3] for d in google.drafts] == ["a"]
    assert sorted(i["copy"] for i in h.view()["items"]) == [False, True]  # the one Gmail refused is copied by hand
    assert not any(hasattr(google, name) for name in ("send", "send_message"))


async def test_quiet_without_mail_or_calendar_when_off_or_when_drafts_ask(tmp_path) -> None:  # type: ignore[no-untyped-def]
    for n, google in enumerate((None, SimpleNamespace(name="fixture"))):
        h = _make(tmp_path / str(n), mails=[_mail("a")], prep=SimpleNamespace())
        h.google = google
        assert await h.run() == 0 and h.view() == {"items": [], "more": 0, "own": []} and h.brief_fact() is None
    assert await _make(tmp_path / "ask", mails=[_mail("a")], level="ask").run() == 0
    off = SimpleNamespace(is_on=lambda _f: False)
    h = _make(tmp_path / "off", mails=[_mail("a")], flags=off)
    assert await h.run() == 0 and h.answer("What's left for me?") is None


async def test_prep_notes_need_real_records_and_fall_back_to_plain_facts(tmp_path) -> None:  # type: ignore[no-untyped-def]
    start = NOW + timedelta(hours=5)
    ev = {"id": "e1", "title": "Call with Dana", "start": start.isoformat(), "end": (start + timedelta(hours=1)).isoformat()}
    known = {"threads": [{"from": "Dana", "gist": "Wants the lease copy", "subject": ""}],
             "loops": [{"direction": "i_owe", "what": "Send the lease"}]}
    prep = SimpleNamespace(who=lambda e: [{"term": "Dana"}], gather=lambda p, e: known)
    h = _make(tmp_path, google=Google([ev]), prep=prep)
    assert await h.run() == 1  # no model here: the records themselves are the brief
    item = h.view()["items"][0]
    assert item["title"] == "Prep notes for Call with Dana, today at 2 PM"
    assert item["body"] == "- Dana: Wants the lease copy\n- You owe: Send the lease"
    prep.gather = lambda p, e: {}
    h2 = _make(tmp_path / "two", google=Google([ev]), prep=prep)
    assert await h2.run() == 0  # nothing the calendar doesn't already say


async def test_two_meetings_with_the_same_title_each_get_their_own_person(tmp_path) -> None:  # type: ignore[no-untyped-def]
    def event(who, hours):  # type: ignore[no-untyped-def]
        start = NOW + timedelta(hours=hours)
        return {"id": who, "title": "1:1", "start": start.isoformat(), "end": (start + timedelta(hours=1)).isoformat()}

    prep = SimpleNamespace(who=lambda e: [{"term": e["id"]}],
                           gather=lambda p, e: {"loops": [{"direction": "i_owe", "what": f"a call to {p[0]['term']}"}]})
    h = _make(tmp_path, google=Google([event("Dana", 2), event("Lee", 5)]), prep=prep)
    assert await h.run() == 2
    assert {i["title"]: i["body"] for i in h.view()["items"]} == {
        "Prep notes for 1:1, today at 11 AM": "- You owe: a call to Dana",
        "Prep notes for 1:1, today at 2 PM": "- You owe: a call to Lee"}


async def test_the_spoken_answer_and_done(tmp_path) -> None:  # type: ignore[no-untyped-def]
    h = _make(tmp_path, mails=[_mail("a")])
    assert h.answer("What did you handle for me today?").startswith("Nothing waiting on you")
    await h.run()
    assert h.answer("What did you handle for me today?") == "Wrote your reply to Dana Reyes. Left for you: read it and send."
    assert h.answer("What did you handle the mail with?") is None
    assert h.close(1) and not h.close(1) and h.view()["items"] == []


async def test_one_broken_job_never_stops_the_rest(tmp_path) -> None:  # type: ignore[no-untyped-def]
    h = _make(tmp_path, mails=[_mail("a")],
              loops=SimpleNamespace(list=lambda: []), watch=SimpleNamespace(meta=lambda: 1 / 0))
    assert await h.run() == 1


async def test_the_loop_outlives_a_failed_round(monkeypatch):
    from basil.cos import handled as mod

    rounds: list[int] = []
    h = mod.Handled.__new__(mod.Handled)
    h._task = None

    async def run() -> int:
        rounds.append(1)
        raise RuntimeError("the database was busy")

    real = asyncio.sleep
    monkeypatch.setattr(h, "run", run)
    monkeypatch.setattr(mod.asyncio, "sleep", lambda _s: real(0))
    h.start()
    for _ in range(20):
        await real(0)
    await h.stop()
    assert len(rounds) > 1


def test_only_a_card_with_a_link_is_cut_short() -> None:
    """Prep notes open nowhere else, so all of them have to be on the card."""
    card = (Path(__file__).resolve().parent.parent / "hud/src/components/HandledCard.tsx").read_text(encoding="utf-8")
    assert card.count("line-clamp-") == 1 and 'first.link ? "line-clamp-6" : ""' in card
