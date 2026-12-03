"""Chief-of-staff mode: the task board, open loops, quiet hours, check-ins and the learning tools."""
from __future__ import annotations

import asyncio
from datetime import date, datetime
from typing import Any

import pytest

from basil.cos.board import OpenLoops, TaskBoard
from basil.cos.checkins import CheckinService, Notifier, in_quiet_hours
from basil.cos.tools import register_cos_tools
from basil.memory.learning import LearningMemory
from basil.memory.store import MemoryStore
from basil.skills.registry import ToolContext, ToolRegistry
from tests.conftest import CHICAGO, Recorder


async def test_task_board_states_and_rules(db, bus) -> None:  # type: ignore[no-untyped-def]
    rec = Recorder(bus, "tasks.changed")
    board = TaskBoard(db, bus)
    with pytest.raises(ValueError):
        await board.add("  ")
    with pytest.raises(ValueError):
        await board.add("Pick a move day", state="waiting_on_you", question="Which day?")  # no default
    with pytest.raises(ValueError):
        await board.add("U-Haul reply", state="blocked")  # no reason
    with pytest.raises(ValueError):
        await board.add("x", state="later")
    working = await board.add("Draft the NASE grant", next_action="Open the draft page", due="2026-12-31")
    ask = await board.add("Pick a move day", state="waiting_on_you", question="Which day?", default_answer="Mon Nov 30")
    blocked = await board.add("U-Haul dispute", state="blocked", blocked_reason="waiting on the advocate")
    await board.add("Old thing", state="done")
    assert [t["title"] for t in board.list()] == ["Pick a move day", "U-Haul dispute", "Draft the NASE grant"]
    assert len(board.list(include_done=True)) == 4 and board.needs_you()[0]["id"] == ask["id"]
    assert board.counts() == {"working": 1, "waiting_on_you": 1, "blocked": 1, "done": 1, "parked": 0}

    moved = await board.update(ask["id"], state="working")
    assert moved["question"] == "" and moved["default_answer"] == ""
    freed = await board.update(blocked["id"], state="done")
    assert freed["blocked_reason"] == "" and freed["done_at"] is not None
    reopened = await board.update(freed["id"], state="working")
    assert reopened["done_at"] is None
    with pytest.raises(ValueError):
        await board.update(working["id"], state="waiting_on_you")  # still needs a question
    with pytest.raises(KeyError):
        await board.update(999, title="x")
    assert await board.delete(working["id"]) and not await board.delete(working["id"])
    changes = [e["change"] for e in rec.of("tasks.changed")]
    assert changes.count("added") == 4 and changes[-1] == "deleted"
    assert rec.of("tasks.changed")[-1] == {"id": working["id"], "change": "deleted"}


async def test_open_loops(db, bus) -> None:  # type: ignore[no-untyped-def]
    loops = OpenLoops(db, bus, time_fn=lambda: 1_000_000.0)
    with pytest.raises(ValueError):
        await loops.add(" ")
    with pytest.raises(ValueError):
        await loops.add("Call", direction="sideways")
    with pytest.raises(ValueError):
        await loops.add("Call", due="next week")
    late = await loops.add("Send Bobby times", "Bobby", due="2026-11-20")
    soon = await loops.add("Reply from DVS", "DVS", direction="owed_to_me", due="2026-11-27")
    idle = await loops.add("Fence quote", "Countryside")
    today = date(2026, 11, 26)
    assert [x["id"] for x in loops.overdue(today)] == [late["id"]]
    assert [x["id"] for x in loops.due_soon(today)] == [soon["id"]]
    assert [x["id"] for x in loops.stale(1_000_000.0 + 8 * 86400)] == [idle["id"]]
    assert (await loops.close(idle["id"], "dropped"))["status"] == "dropped"
    with pytest.raises(ValueError):
        await loops.close(late["id"], "maybe")
    with pytest.raises(KeyError):
        await loops.close(999)
    assert [x["id"] for x in loops.list("dropped")] == [idle["id"]] and len(loops.list()) == 2


@pytest.mark.parametrize("hm,start,end,quiet", [
    ("23:30", "22:00", "08:00", True), ("07:59", "22:00", "08:00", True), ("08:00", "22:00", "08:00", False),
    ("13:00", "12:00", "14:00", True), ("14:00", "12:00", "14:00", False), ("03:00", "", "", False),
    ("03:00", "05:00", "05:00", False),
])
def test_quiet_hours(hm: str, start: str, end: str, quiet: bool) -> None:
    h, m = map(int, hm.split(":"))
    assert in_quiet_hours(datetime(2026, 11, 26, h, m), start, end) is quiet


async def test_notifier_holds_for_quiet_hours(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    said: list[tuple[str, str | None]] = []

    async def speak(text: str, room: str | None) -> None:
        if text == "boom":
            raise RuntimeError("speaker gone")
        said.append((text, room))

    notifier = Notifier(db, bus, clock, speak)
    first = await notifier.notify("checkin", "Hello", room="kitchen")
    assert first["spoken"] and said == [("Hello", "kitchen")]
    assert not (await notifier.notify("checkin", "boom"))["spoken"]
    clock.freeze(datetime(2026, 11, 26, 23, 0, tzinfo=CHICAGO))
    held = await notifier.notify("checkin", "Quiet one")
    urgent = await notifier.notify("alarm", "Smoke in the garage", urgent=True)
    assert held["held_for_quiet"] and not held["spoken"] and urgent["spoken"]
    assert [n["text"] for n in notifier.held()] == ["Quiet one"]
    assert notifier.mark_seen([held["id"]]) == 1 and notifier.held() == []
    assert notifier.mark_seen() == 3 and notifier.list(unseen_only=True) == []
    assert len(notifier.list()) == 4 and notifier.mark_seen([]) == 0


class FakeReminders:
    def upcoming(self, hours: float = 1) -> list[dict[str, Any]]:
        return [{"id": 1, "text": "Take the Jetta in", "due": "2026-11-26T10:30:00-06:00"}, {"id": 2, "text": "Stretch"}]


class FakeGoogle:
    def __init__(self) -> None:
        self.fail = False

    async def events(self, start: Any, end: Any) -> list[dict[str, Any]]:
        if self.fail:
            raise RuntimeError("offline")
        return [{"id": "g1", "title": "Training session: Brady", "start": "2026-11-26T11:00:00-06:00"},
                {"id": "g2", "title": "Dentist", "start": "2026-11-26T11:30:00-06:00"},
                {"id": "g3", "title": "Client training week", "start": "2026-11-26T00:00:00-06:00", "all_day": True}]

    async def emails(self, hours: float = 6, limit: int = 10) -> list[dict[str, Any]]:
        if self.fail:  # Google offline: calendar and mail both fail
            raise RuntimeError("offline")
        return [{"id": "m1", "from": "Avenue Title", "subject": "Title policy", "important": True, "unread": True},
                {"id": "m2", "from": "Promo", "subject": "Sale", "important": False}]


async def test_checkins_speak_once_and_quiet_when_nothing_is_new(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    said: list[str] = []

    async def speak(text: str, room: str | None) -> None:
        said.append(text)

    notifier = Notifier(db, bus, clock, speak)
    tasks, loops = TaskBoard(db), OpenLoops(db)
    google = FakeGoogle()
    service = CheckinService(db, bus, clock, notifier, tasks, loops, FakeReminders(), google)
    await tasks.add("Pick a move day", state="waiting_on_you", question="Which day?", default_answer="Mon Nov 30")
    await loops.add("Send Bobby times", "Bobby", due="2026-11-20")
    await loops.add("Hear from DVS", "DVS", direction="owed_to_me", due="2026-11-20")
    await loops.add("Pay deposit", due="2026-11-26")
    result = await service.run()
    kinds = sorted(i["kind"] for i in result["items"])
    assert kinds == ["calendar", "email", "loop", "loop", "loop", "reminder", "reminder", "task"]
    text = said[0]
    assert text.startswith("8 things need you.") and "Plus 5 more" in text and "default: Mon Nov 30" in text
    texts = " ".join(i["text"] for i in result["items"])
    assert "for Bobby" in texts and "from DVS" in texts and "Due today: Pay deposit" in texts
    assert "at 10:30" in texts and "Training session: Brady at 11:00." in texts and "Dentist" not in texts
    assert "Promo" not in texts and "Gym's yours" not in texts  # the session, not a chore
    # only the three that were said count as raised: the other five come three, then two
    assert [len((await service.run())["items"]) for _ in range(2)] == [5, 2]
    again = await service.run()
    assert again["items"] == [] and again["notified"] is None and len(said) == 3
    forced = await service.run(force=True)
    assert len(forced["items"]) == 8
    google.fail = True
    single = CheckinService(db, bus, clock, notifier, TaskBoard(db), OpenLoops(db), None, google)
    db.execute("DELETE FROM open_loops")
    db.execute("DELETE FROM tasks")
    assert (await single.run(force=True))["items"] == []
    await TaskBoard(db).add("One", state="waiting_on_you", question="Q?", default_answer="A")
    one = await single.run(force=True)
    assert one["notified"]["text"].startswith("One thing needs you.")


async def test_a_pulse_speaks_again_only_when_a_time_moved(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    class Daily:
        due = "2026-11-26T10:30:00-06:00"

        def upcoming(self, hours: float = 1) -> list[dict[str, Any]]:
            return [{"id": 1, "text": "Stretch", "due": self.due}]

    class Moving(FakeGoogle):
        start = "2026-11-26T11:00:00-06:00"

        async def events(self, start: Any, end: Any) -> list[dict[str, Any]]:
            return [{"id": "g1", "title": "Training session: Brady", "start": self.start}]

        async def emails(self, hours: float = 6, limit: int = 10) -> list[dict[str, Any]]:
            return []

    daily, google = Daily(), Moving()
    service = CheckinService(db, bus, clock, Notifier(db, bus, clock), TaskBoard(db), OpenLoops(db), daily, google)
    assert len((await service.run())["items"]) == 2
    assert (await service.run())["items"] == []  # nothing changed: silence
    daily.due, google.start = "2026-11-27T10:30:00-06:00", "2026-11-26T11:30:00-06:00"
    assert [i["kind"] for i in (await service.run())["items"]] == ["reminder", "calendar"]


class QuietGoogle:
    def __init__(self, fail: str = "") -> None:
        self.fail = fail

    async def events(self, start: Any, end: Any) -> list[dict[str, Any]]:
        if self.fail in ("calendar", "both"):
            raise RuntimeError("offline")
        return []

    async def emails(self, hours: float = 6, limit: int = 10) -> list[dict[str, Any]]:
        if self.fail in ("email", "both"):
            raise RuntimeError("offline")
        return [{"id": "m9", "from": "Promo", "subject": "Sale", "important": False}]


async def test_a_manual_checkin_always_answers_and_never_talks_over_the_screen(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    said: list[str] = []

    async def speak(text: str, room: str | None) -> None:
        said.append(text)

    notifier, tasks = Notifier(db, bus, clock, speak), TaskBoard(db)
    service = CheckinService(db, bus, clock, notifier, tasks, OpenLoops(db), None, QuietGoogle())
    clear = await service.run(force=True, manual=True)
    assert clear["items"] == [] and clear["notified"] is None and clear["unavailable"] == []
    assert clear["summary"] == ("All clear: nothing's waiting on you, no loops due, no reminders in the next hour "
                                "and no important unread email.")
    await tasks.add("Pick a move day", state="waiting_on_you", question="Which day?", default_answer="Tue Dec 1")
    found = await service.run(force=True, manual=True)
    assert found["summary"].startswith("One thing needs you.") and found["notified"]["manual"]
    assert not found["notified"]["spoken"] and said == []  # on screen, not out loud
    assert (await service.run())["summary"] == "Nothing new: everything that needs you was already flagged."
    assert said == []  # the scheduled run found nothing new, so it stayed quiet too
    service.google = QuietGoogle(fail="email")
    db.execute("DELETE FROM tasks")
    partial = await service.run(force=True, manual=True)
    assert partial["unavailable"] == ["email"] and partial["summary"].endswith("I couldn't reach your email just now.")
    assert "no important unread email" not in partial["summary"]
    service.google = None
    assert (await service.run(force=True, manual=True))["summary"].endswith("Google isn't connected, so email wasn't checked.")


async def test_checkin_slots_and_loop(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    notifier = Notifier(db, bus, clock, None)
    service = CheckinService(db, bus, clock, notifier, TaskBoard(db), OpenLoops(db), times=("09:50", "13:00"))
    assert service.due_slot() == "09:50"
    assert (await service.tick()) is not None
    assert service.due_slot() is None and await service.tick() is None
    clock.freeze(datetime(2026, 11, 26, 13, 45, tzinfo=CHICAGO))
    assert service.due_slot() is None  # more than half an hour late
    clock.freeze(datetime(2026, 11, 26, 23, 0, tzinfo=CHICAGO))
    service.times = ("23:00",)
    assert service.due_slot() is None  # quiet hours
    rec = Recorder(bus, "checkin.done")
    clock.freeze(datetime(2026, 11, 27, 13, 5, tzinfo=CHICAGO))
    service.times = ("13:00",)
    service.start(interval=3600)
    await asyncio.sleep(0.01)
    await service.stop()
    assert rec.of("checkin.done") == [{"count": 0}]
    await CheckinService(db, bus, clock, notifier, TaskBoard(db), OpenLoops(db)).stop()  # never started


async def test_cos_tools_and_learning_gates(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    reg = ToolRegistry()
    tasks, loops = TaskBoard(db), OpenLoops(db)
    learning = LearningMemory(MemoryStore(db), bus)
    service = CheckinService(db, bus, clock, Notifier(db, bus, clock), tasks, loops)
    register_cos_tools(reg, tasks, loops, service, learning)
    user, auto = ToolContext(source="chat"), ToolContext(source="autonomous")
    added = await reg.execute("add_task", {"title": "Book Dana", "state": "waiting_on_you", "question": "Share 6407?",
                                           "default_answer": "yes"}, user)
    assert added.data["state"] == "waiting_on_you"
    bad = await reg.execute("add_task", {"title": "Thing", "state": "blocked"}, user)
    assert bad.is_error and "reason" in bad.content
    upd = await reg.execute("update_task", {"id": added.data["id"], "state": "done"}, user)
    assert upd.data["state"] == "done"
    listed = await reg.execute("list_tasks", {"include_done": True}, user)
    assert listed.data["counts"]["done"] == 1
    loop = await reg.execute("add_open_loop", {"what": "Bobby to pick a time", "who": "Bobby",
                                               "direction": "owed_to_me"}, user)
    assert (await reg.execute("list_open_loops", {}, user)).data[0]["who"] == "Bobby"
    assert (await reg.execute("close_open_loop", {"id": loop.data["id"]}, user)).data["status"] == "closed"
    assert (await reg.execute("run_checkin", {"force": True}, user)).data["items"] == []

    guess = await reg.execute("note_guess", {"guess": "Prefers morning lifts", "evidence": "three 6 AM sessions"}, auto)
    assert guess.data["status"] == "proposed"
    assert [g["id"] for g in (await reg.execute("list_guesses", {}, user)).data] == [guess.data["id"]]
    for name, args in (("answer_guess", {"id": guess.data["id"], "answer": "yes"}),
                       ("save_rule", {"words": "Never book me before 10"}), ("forget_about", {"what": "lifts"})):
        assert (await reg.execute(name, args, auto)).data["status"] == "refused"
    assert (await reg.execute("answer_guess", {"id": guess.data["id"], "answer": "yes"}, user)).data["outcome"] == "confirmed"
    assert (await reg.execute("save_rule", {"words": "Never book me before 10"}, user)).data["saved"]
    gone = await reg.execute("forget_about", {"what": "morning lifts"}, user)
    assert gone.data["deleted"] == 1
    again = await reg.execute("note_guess", {"guess": "Likes morning lifts a lot", "evidence": "pattern"}, auto)
    assert again.data == {"saved": False, "reason": "the user asked Basil to forget this"}

    bare = ToolRegistry()
    register_cos_tools(bare, tasks, loops)
    assert "run_checkin" not in bare.names() and "save_rule" not in bare.names()


@pytest.mark.parametrize("fold", [0.0, 60.0])
async def test_a_notice_nobody_heard_is_not_marked_spoken(db, bus, clock, fold) -> None:  # type: ignore[no-untyped-def]
    async def speak(text: str, room: str | None) -> dict[str, Any]:
        if text == "empty":
            return {}  # nothing was rendered
        return {"spoken": text == "heard"}

    notifier = Notifier(db, bus, clock, speak)
    notifier.fold_window_s = fold
    for text in ("heard", "dead speaker", "empty"):
        await notifier.notify("checkin", text)
        await notifier.flush()
    assert {n["text"]: n["spoken"] for n in notifier.list()} == {"heard": 1, "dead speaker": 0, "empty": 0}


@pytest.mark.parametrize("played, screens, heard", [
    ({}, 0, False), ({}, 1, True), ({"local": True}, 0, True), ({"url": "http://pc/a.wav"}, 0, True),
])
async def test_a_notice_only_a_screen_could_play_needs_a_screen(settings, clock, played, screens, heard) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp

    app = BasilApp(settings, None, clock=clock, background=False, mcp_config={})
    app.notifier.fold_window_s = 0

    async def say(text: str, room: str | None = None, urgent: bool = False) -> dict[str, Any]:
        return {"spoken": True, **played}

    app.voice.say = say
    app.screens_fn = lambda: screens
    await app.start()
    try:
        assert (await app.notifier.notify("alarm", "Smoke in the garage", urgent=True))["spoken"] is heard
    finally:
        await app.stop()
