"""'Not useful' stretches the cooldown: two dismissals of a kind in a week double the wait before raising it again."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

from basil.clock import Clock
from basil.cos.checkins import Notifier
from basil.cos.cooldown import CAP_S, Cooldowns, span, wait_for
from basil.push import PushService
from tests.conftest import CHICAGO


class Now:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def setup(db):
    db.execute("CREATE TABLE IF NOT EXISTS notice_feedback(id INTEGER PRIMARY KEY, ts REAL NOT NULL, "
               "notification_id INTEGER, kind TEXT NOT NULL, outcome TEXT NOT NULL)")
    now = Now()
    return Cooldowns(db, now), now


def tap(db, cd, now, kind, outcome):
    now.t += 60  # a minute between taps
    db.execute("INSERT INTO notice_feedback(ts, notification_id, kind, outcome) VALUES(?,?,?,?)",
               (now.t, None, kind, outcome))
    return cd.record(kind, outcome)


def test_waits_double_and_cap():
    assert [wait_for(n) for n in range(4)] == [0, 7200, 14400, 28800]
    assert wait_for(20) == CAP_S and span(7200) == "2 h" and span(CAP_S) == "2 days"


def test_two_dismissals_in_a_week_step_up_and_useful_resets(db):
    cd, now = setup(db)
    assert tap(db, cd, now, "heads_up", "dismissed")["level"] == 0  # one isn't a pattern
    out = tap(db, cd, now, "heads_up", "dismissed")
    assert out["changed"] and out["level"] == 1 and out["wait_s"] == 7200
    assert tap(db, cd, now, "heads_up", "dismissed")["level"] == 1  # counting starts over after a step
    assert tap(db, cd, now, "heads_up", "dismissed")["level"] == 2
    assert cd.level("checkin") == 0  # per kind
    assert tap(db, cd, now, "heads_up", "acted")["level"] == 0 and cd.listing() == []


def test_dismissals_a_week_apart_dont_count(db):
    cd, now = setup(db)
    tap(db, cd, now, "note", "dismissed")
    now.t += 8 * 86400
    assert tap(db, cd, now, "note", "dismissed")["level"] == 0


def test_listing_and_undo(db):
    cd, now = setup(db)
    for _ in range(2):
        tap(db, cd, now, "heads_up", "dismissed")
    [row] = cd.listing()
    assert row["name"] == "Heads-ups" and row["wait"] == "2 h" and row["level"] == 1
    assert cd.reset("heads_up") is True and cd.reset("heads_up") is False and cd.listing() == []


def notifier(db, cd):
    c = Clock("America/Chicago")
    c.freeze(datetime(2026, 12, 2, 14, 0, tzinfo=CHICAGO))
    said = []

    async def speak(text, room):
        said.append(text)

    n = Notifier(db, None, c, speak)

    class Bus:
        events = []

        async def publish(self, topic, data):
            self.events.append(data)

    n.bus = Bus()
    n.cooldowns = cd
    return n, said


async def test_notifier_holds_a_stretched_kind_inside_its_wait(db):
    cd, now = setup(db)
    for _ in range(2):
        tap(db, cd, now, "heads_up", "dismissed")
    n, said = notifier(db, cd)
    first = await n.notify("heads_up", "Light snow at 3 PM")
    assert first["spoken"] and "cooled" not in first
    now.t += 3600  # an hour later: still inside the 2 h wait
    second = await n.notify("heads_up", "Wind picking up to 25 mph")
    assert second["cooled"] is True and second["spoken"] is False
    assert n.list()[0]["text"] == "Wind picking up to 25 mph"  # still in the console
    other = await n.notify("checkin", "Email from Dana: VBOC")  # other kinds aren't touched
    urgent = await n.notify("heads_up", "AA 4482 leaves in 90 min", urgent=True)  # urgent never waits
    assert other["spoken"] and urgent["spoken"]
    now.t += 3601
    assert (await n.notify("heads_up", "Freezing rain tonight"))["spoken"] is True
    assert said == ["Light snow at 3 PM", "Email from Dana: VBOC", "AA 4482 leaves in 90 min", "Freezing rain tonight"]


async def test_cooled_notices_are_not_pushed():
    sent = []
    push = PushService.__new__(PushService)
    push.subscriptions = lambda: []

    async def send(title, body, **kw):
        sent.append(body)

    push.send = send
    await push.on_notification(SimpleNamespace(data={"kind": "heads_up", "text": "x", "cooled": True}))
    await push.on_notification(SimpleNamespace(data={"kind": "heads_up", "text": "y"}))
    assert sent == ["y"]


def test_a_useful_tap_or_undo_forgets_earlier_not_useful_taps(db):
    clock = [1_000_000.0]
    cool = Cooldowns(db, now=lambda: clock[0])
    db.execute("CREATE TABLE IF NOT EXISTS notice_feedback(kind TEXT, outcome TEXT, ts REAL)")

    def tap(outcome):
        clock[0] += 60
        db.execute("INSERT INTO notice_feedback(kind, outcome, ts) VALUES(?,?,?)", ("note", outcome, clock[0]))
        return cool.record("note", outcome)["level"]

    assert [tap("dismissed"), tap("dismissed")] == [0, 1]
    assert [tap("acted"), tap("dismissed")] == [0, 0]
    assert tap("dismissed") == 1
    assert cool.reset("note") is True and cool.reset("note") is False
    assert tap("dismissed") == 0 and cool.listing() == []
