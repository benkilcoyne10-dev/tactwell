"""Autonomy ladder: per category ask / do-and-tell / just-do, set only by the user; the unlock, open, disarm, money and
send gates never move; the reactor's safe house steps follow the ladder once the user sets it. Fakes only."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest

from basil.autonomy.ladder import FIXED, AutonomyLadder
from basil.autonomy.reactor import Reactor
from basil.autonomy.rules import is_safe_action
from basil.clock import Clock
from basil.undo import UndoJournal
from tests.conftest import CHICAGO


def _ladder(db, policy: str = "suggest") -> AutonomyLadder:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 2, 8, tzinfo=CHICAGO))
    return AutonomyLadder(db, clock, policy)


def test_defaults_and_only_owner_moves_it(db) -> None:  # type: ignore[no-untyped-def]
    lad = _ladder(db)
    assert lad.level("calendar_holds") == "ask" and lad.level("reminders") == "tell"
    assert lad.level("safe_house_steps") == "ask"  # follows the config policy ("suggest") until the user sets it
    assert _ladder(db, "act").level("safe_house_steps") == "tell"
    for source in ("autonomous", "scheduler", "skill", "staff", "unknown"):
        with pytest.raises(PermissionError):
            lad.set_level("reminders", "do", source)
    lad.set_level("reminders", "do", "voice")
    assert lad.level("reminders") == "do" and not lad.should_tell("reminders") and lad.may_act("reminders")


def test_fixed_gates_never_move(db) -> None:  # type: ignore[no-untyped-def]
    lad = _ladder(db)
    for key in FIXED:
        with pytest.raises(ValueError, match="doesn't move"):
            lad.set_level(key, "do", "chat")
        assert lad.level(key) == "ask"
    assert lad.level("anything else") == "ask"
    db.set_setting("autonomy.ladder", '{"unlock": "do", "reminders": "yolo"}')  # a hand-edited setting can't either
    assert lad.level("unlock") == "ask" and lad.level("reminders") == "tell"
    for said in ("unlock the front door without asking", "open the garage on your own",
                 "Basil, disarm the alarm without asking", "autonomy: spend money without asking"):
        assert "doesn't move" in (lad.answer(said, "voice") or ""), said
    assert lad.explicit("safe_house_steps") is None


def test_voice_sets_and_reads_without_hijacking(db) -> None:  # type: ignore[no-untyped-def]
    lad = _ladder(db)
    assert lad.answer("Reminders: just do it", "voice") == "Done: for reminders, Basil now just does it."
    assert lad.answer("for calendar holds, ask me first", "chat") == "Done: for calendar holds, Basil now asks first."
    assert lad.answer("staff work: do and tell", "voice") == "Done: for staff work, Basil now does it and tells you."
    assert lad.answer("can you check with me about the calendar tomorrow?", "voice") is None
    assert lad.answer("just do the dishes reminder thing", "voice") is None
    assert lad.answer("reminders: just do it", "autonomous") is None and lad.level("reminders") == "do"
    said = lad.answer("what can you do on your own?", "voice") or ""
    assert said.startswith("My autonomy ladder: calendar holds: asks first; reminders: just does it")
    assert said.endswith("always wait for your yes.")
    assert (lad.answer("what did you do on your own?", "voice") or "").startswith("Nothing done on my own yet")


class _Home:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []

    async def set_garage(self, open_: bool, source: str = "") -> Any:
        self.calls.append(("garage", open_, source))

    async def set_lock(self, door: str, locked: bool, source: str = "") -> Any:
        self.calls.append(("lock", door, locked, source))

    async def set_light(self, room: str, on: bool, source: str = "") -> Any:
        self.calls.append(("light", room, on, source))


class _Notifier:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def notify(self, kind: str, text: str, urgent: bool = False, speak: bool = True,
                     push: bool = True) -> dict[str, Any]:
        self.sent.append({"kind": kind, "text": text, "urgent": urgent, "speak": speak, "push": push})
        return {}


class _Bus:
    async def publish(self, *_: Any) -> None:
        return None


GARAGE = {"kind": "garage_open", "text": "The garage has been open 40 minutes.", "time": "22:10",
          "severity": "warn", "action": {"tool": "set_garage", "args": {"open": False}}}


async def test_reactor_follows_the_ladder_for_safe_steps(db) -> None:  # type: ignore[no-untyped-def]
    lad = _ladder(db)
    home, note = _Home(), _Notifier()
    reactor = Reactor(_Bus(), home, note, "suggest")  # type: ignore[arg-type]
    reactor.ladder = lad
    out = await reactor.handle(dict(GARAGE))
    assert not out["acted"] and home.calls == [] and "Want me to close the garage?" in out["text"]
    lad.set_level("safe_house_steps", "tell", "hud")
    out = await reactor.handle(dict(GARAGE))
    assert out["acted"] and home.calls[-1] == ("garage", False, "autonomous") and note.sent[-1]["speak"] is True
    lad.set_level("safe_house_steps", "do", "hud")
    out = await reactor.handle(dict(GARAGE))
    assert out["acted"] and note.sent[-1]["speak"] is False  # quietly, but on the HUD and in the log
    assert note.sent[-1]["push"] is False  # and never on the phone
    assert len(lad.done()) == 2 and lad.done()[0]["category"] == "safe_house_steps"
    assert "closed the garage" in (lad.answer("what did you do on your own?", "voice") or "")
    # config "off" still silences everything, whatever the ladder says
    reactor.policy = "off"
    n = len(home.calls)
    assert not (await reactor.handle(dict(GARAGE)))["acted"] and len(home.calls) == n


async def test_ladder_at_do_never_makes_unlock_or_open_a_step(db) -> None:  # type: ignore[no-untyped-def]
    lad = _ladder(db)
    lad.set_level("safe_house_steps", "do", "chat")
    home, note = _Home(), _Notifier()
    reactor = Reactor(_Bus(), home, note, "act")  # type: ignore[arg-type]
    reactor.ladder = lad
    for bad in ({"tool": "set_lock", "args": {"door": "front", "locked": False}},
                {"tool": "set_garage", "args": {"open": True}}):
        assert not is_safe_action(bad)
        out = await reactor.handle({**GARAGE, "action": bad})
        assert not out["acted"]
    assert home.calls == []


def test_weekly_trust_review_groups_the_week_with_ask_me_first(db) -> None:  # type: ignore[no-untyped-def]
    ladder = _ladder(db)
    ladder.db.set_setting("autonomy.ladder.done", __import__("json").dumps([
        {"at": "2026-12-01T21:00", "category": "reminders", "text": "Set a reminder for the clerk call."},
        {"at": "2026-11-30T07:00", "category": "staff_work", "text": "Cayenne drafted the venue list."},
        {"at": "2026-11-29T09:00", "category": "reminders", "text": "Moved the lift reminder to 6 PM."},
        {"at": "2026-11-20T09:00", "category": "reminders", "text": "Old one, outside the week."},
    ]))
    ladder.set_level("staff_work", "ask", "hud")
    r = ladder.week_review()
    assert r["total"] == 3 and r["since"] == "2026-11-25"
    assert [(g["key"], g["count"]) for g in r["categories"]] == [("reminders", 2), ("staff_work", 1)]
    assert r["categories"][0]["tighten"] == {"category": "reminders", "level": "ask", "label": "Ask me first"}
    assert "tighten" not in r["categories"][1]  # already asks first
    assert r["line"] == "On my own this week: 3 things (2 reminders, 1 staff work)."
    said = ladder.answer("what did you do on your own this week?", "voice")
    assert said and said.startswith("On my own this week: 3 things") and "Reminders: Set a reminder" in said
    assert ladder.level("reminders") == "tell"  # reading the review never moves a level
    db.set_setting("autonomy.ladder.done", "[]")
    assert ladder.week_review()["line"].startswith("Nothing done on my own this week")


async def test_hud_endpoint_and_app_wiring(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app

    app = BasilApp(settings, client=fake_client, background=False)
    assert app.reactor.ladder is app.ladder and "autonomy_ladder" in app.registry.names()
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    try:
        got = await (await client.get("/api/autonomy/ladder")).json()
        assert {r["key"] for r in got["fixed"]} == set(FIXED)
        r = await client.post("/api/autonomy/ladder", json={"category": "drafts", "level": "ask"})
        assert r.status == 200 and next(x for x in (await r.json())["levels"] if x["key"] == "drafts")["level"] == "ask"
        assert (await client.post("/api/autonomy/ladder", json={"category": "unlock", "level": "do"})).status == 400
        assert (await client.get("/api/programradar")).status == 200
        review = await (await client.get("/api/autonomy/review")).json()
        assert review["total"] == 0 and "always wait for your yes" in review["fixed"]
    finally:
        await client.close()
        app.db.close()


async def test_staff_work_at_just_do_skips_the_paid_review(settings, fake_client, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from types import SimpleNamespace

    from basil.app import BasilApp

    app = BasilApp(settings, client=fake_client, background=False)

    emp = SimpleNamespace(key="sage", name="Sage", title="Researcher", tools=["add_task"])
    calls: list[str] = []

    async def review(*_: Any, **__: Any) -> tuple[bool, str]:
        calls.append("review")
        return False, "No."

    monkeypatch.setattr(app.staff, "_approve", review)
    state: dict[str, Any] = {"steps": [], "cost": 0.0}
    block = {"name": "add_task", "input": {"title": "zz-test ladder task"}}
    await app.staff._use(emp, "zz-test", block, state)
    assert calls == ["review"]  # default "tell": Basil still reviews, as the user's staff rule says
    app.ladder.set_level("staff_work", "do", "hud")
    await app.staff._use(emp, "zz-test", block, state)
    assert calls == ["review"] and state["steps"][-1]["verdict"]["approved"] is True
    assert app.ladder.done()[0]["category"] == "staff_work"


def test_brain_context_line_carries_levels_and_fixed_gates(db) -> None:  # type: ignore[no-untyped-def]
    lad = _ladder(db)
    lad.set_level("calendar_holds", "tell", "voice")
    line = lad.context_line()
    assert "calendar_holds=tell" in line and "reminders=tell" in line and "safe_house_steps=ask" in line
    assert line.endswith("always the user's yes: unlocking a door, opening the garage or a door, disarming an alarm, "
                         "spending or moving money, sending anything on your behalf")


def test_hud_ladder_card_shows_the_week_and_ask_me_first_only_tightens() -> None:
    """The Autonomy ladder card (Mission Control) reads the weekly review and its one tap only ever posts "ask"."""
    from pathlib import Path

    src = (Path(__file__).resolve().parent.parent / "hud" / "src" / "components" / "AutonomyLadder.tsx").read_text(
        encoding="utf-8")
    assert '"/api/autonomy/review"' in src and "Ask me first" in src
    tap = src[src.index("g.tighten &&"):src.index("Ask me first")]
    assert 'set({ ...g, level: "do" }, "ask")' in tap  # the review's button can tighten, never loosen


def test_negated_and_asked_phrases_never_raise_the_level():
    ladder = AutonomyLadder(db=None)
    for said in ("Don't add calendar events without asking me", "don't lock up without asking me first",
                 "never do reminders on your own", "don't just do it with reminders: on your own"):
        change = ladder.parse(said)
        assert change is None or change[1] == "ask", said
    assert ladder.parse("Don't add calendar events without asking me")[1] == "ask"
    for said in ("what can you do on your own with my reminders", "can you do my reminders without asking?"):
        assert ladder.parse(said) is None, said
    assert ladder.parse("reminders: don't ask, just do it")[1] == "do"


async def test_the_backup_brains_words_never_replace_what_was_done(db) -> None:  # type: ignore[no-untyped-def]
    class _Backup:
        available = True

        async def ask(self, *a: Any, **k: Any) -> Any:
            return SimpleNamespace(backup=True, text="zz-test: I can't do things for you.", tool_calls=[])

    home, note = _Home(), _Notifier()
    out = await Reactor(_Bus(), home, note, "act", brain=_Backup()).handle(dict(GARAGE))  # type: ignore[arg-type]
    assert out["acted"] and "I went ahead and closed the garage" in note.sent[-1]["text"]
    assert "can't do things" not in note.sent[-1]["text"]


async def test_two_undos_of_something_unasked_make_him_ask_first(db) -> None:  # type: ignore[no-untyped-def]
    lad = _ladder(db)
    lad.set_level("house_scenes", "tell", "hud")
    journal = UndoJournal(db)
    journal.after_undo = lad.undone

    async def unasked() -> str:
        entry = await journal.record("setting", "a scene", {"key": "protein_target_g", "old": None, "new": None})
        lad.record("house_scenes", "I set a scene. Undo?", entry["id"])
        return (await journal.undo())["text"]

    lad.record("house_scenes", "something not undone", 999)
    assert "ask first" not in await unasked()
    assert lad.level("house_scenes") == "tell"
    assert "ask first" in await unasked() and lad.level("house_scenes") == "ask"
    assert lad.answer("Basil, go ahead on your own again.", "autonomous") is None
    assert "house scenes" in str(lad.answer("Basil, go ahead on your own again.", "voice"))
    assert lad.level("house_scenes") == "tell"
    assert lad.answer("go ahead on your own again", "voice") is None  # nothing held: not ours to answer
    assert "ask first" not in await unasked()  # the count starts over


def test_an_old_undo_or_one_of_his_own_commands_never_counts(db) -> None:  # type: ignore[no-untyped-def]
    lad = _ladder(db)
    lad.record("reminders", "I moved it. Undo?", 1)
    lad.record("reminders", "I moved it again. Undo?", 2)
    assert lad.undone(1) is None and lad.undone(77) is None  # 77: not something Basil did unasked
    lad.clock.freeze(lad.clock.now() + timedelta(days=31))
    assert lad.undone(2) is None and lad.level("reminders") == "tell"
    assert "ask first" in str(lad.undone(1))
    assert lad.answer("go ahead on your own again", "hud") and lad.explicit("reminders") is None


async def test_the_app_wires_undo_and_the_phrase(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp

    app = BasilApp(settings, client=fake_client, background=False)
    try:
        assert app.undo.after_undo == app.ladder.undone
        for n in (1, 2):
            app.ladder.record("reminders", "I moved it. Undo?", n)
            app.ladder.undone(n)
        assert app.ladder.level("reminders") == "ask"
        reply = await app.chat("Basil, go ahead on your own again", session="zz-test", source="voice")
        assert "on my own again with reminders" in reply["text"] and app.ladder.level("reminders") == "tell"
    finally:
        app.db.close()
