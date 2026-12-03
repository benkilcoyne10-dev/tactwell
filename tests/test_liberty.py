""" "I've taken the liberty": a do-and-tell action reported in one line with an Undo that works from the phone,
the HUD or voice; ask asks, just-do stays quiet; an undo never unlocks or opens. Fakes only."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from basil.autonomy.ladder import AutonomyLadder
from basil.autonomy.liberty import Liberty, liberty_line
from basil.autonomy.reactor import Reactor
from basil.clock import Clock
from basil.push_actions import ActionTokens, buttons_for, perform
from basil.undo import UndoJournal
from tests.conftest import CHICAGO


class _Notifier:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def notify(self, kind: str, text: str, urgent: bool = False, speak: bool = True,
                     ref: dict[str, Any] | None = None) -> dict[str, Any]:
        self.sent.append({"kind": kind, "text": text, "speak": speak, "ref": ref})
        return {}


class _Home:
    """Just enough house: lights, a garage, a lock, and get_state for the undo journal."""

    def __init__(self) -> None:
        self.state: dict[str, Any] = {"rooms": {"porch": {"light": {"on": False, "brightness": None, "color": None}}},
                                      "garage": {"open": True}, "locks": {"front": {"locked": False}}, "mode": "home"}
        self.calls: list[tuple[Any, ...]] = []

    async def get_state(self) -> dict[str, Any]:
        import copy
        return copy.deepcopy(self.state)

    async def set_light(self, room: str, on: bool, brightness: Any = None, color: Any = None, source: str = "") -> Any:
        self.calls.append(("light", room, on, source))
        self.state["rooms"][room]["light"]["on"] = on

    async def set_garage(self, open_: bool, source: str = "") -> Any:
        self.calls.append(("garage", open_, source))
        self.state["garage"]["open"] = open_

    async def set_lock(self, door: str, locked: bool, source: str = "") -> Any:
        self.calls.append(("lock", door, locked, source))
        self.state["locks"][door]["locked"] = locked


class _Bus:
    async def publish(self, *_: Any) -> None:
        return None


def _ladder(db) -> AutonomyLadder:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 2, 21, tzinfo=CHICAGO))
    return AutonomyLadder(db, clock, "suggest")


def test_the_line() -> None:
    assert liberty_line("moved the training block to 4 PM", "The clerk call ran long.", True) == \
        "I moved the training block to 4 PM since the clerk call ran long. Undo?"
    assert liberty_line("closed the garage", "", False) == "I closed the garage."


async def test_take_follows_the_ladder(db) -> None:  # type: ignore[no-untyped-def]
    lad, note = _ladder(db), _Notifier()
    lib = Liberty(lad, note)
    done: list[int] = []

    async def act() -> dict[str, Any]:
        done.append(1)
        return {"id": 7, "kind": "reminder_cancel"}

    out = await lib.take("calendar_holds", ask="hold 4 PM for training", past="held 4 PM for training",
                         because="the clerk call ran long", act=act)
    assert not out["acted"] and done == [] and note.sent[-1]["text"] == \
        "Want me to hold 4 PM for training? (the clerk call ran long)"
    lad.set_level("calendar_holds", "tell", "voice")
    out = await lib.take("calendar_holds", ask="hold 4 PM for training", past="held 4 PM for training",
                         because="the clerk call ran long", act=act)
    assert out["acted"] and note.sent[-1] == {"kind": "liberty", "speak": True, "ref": {"undo_id": 7},
                                              "text": "I held 4 PM for training since the clerk call ran long. Undo?"}
    lad.set_level("calendar_holds", "do", "voice")
    n = len(note.sent)
    out = await lib.take("calendar_holds", ask="x", past="held 5 PM", because="", act=act)
    assert out["acted"] and len(note.sent) == n and lad.done()[0]["text"] == "I held 5 PM. Undo?"


async def test_reactor_light_gets_undo_button_and_garage_close_does_not(db) -> None:  # type: ignore[no-untyped-def]
    lad, note, home = _ladder(db), _Notifier(), _Home()
    lad.set_level("safe_house_steps", "tell", "hud")
    journal = UndoJournal(db, home=home)
    reactor = Reactor(_Bus(), home, note, "suggest")  # type: ignore[arg-type]
    reactor.ladder, reactor.journal = lad, journal
    light = {"kind": "motion_dark", "text": "Motion at the front door after dark.", "time": "21:00",
             "severity": "info", "action": {"tool": "set_light", "args": {"room": "porch", "on": True}}}
    out = await reactor.handle(light)
    assert out["acted"] and out["text"].endswith("I went ahead and turned on the porch light. Undo?")
    undo_id = note.sent[-1]["ref"]["undo_id"]
    tokens = ActionTokens(db)
    buttons = buttons_for("anomaly", note.sent[-1]["ref"], tokens)
    assert [b["title"] for b in buttons] == ["Undo"]
    action = tokens.use(buttons[0]["url"].rsplit("/", 1)[-1])
    basil = type("B", (), {"undo": journal})()
    said = await perform(basil, action)  # type: ignore[arg-type]
    assert said.startswith("Done. I put the porch light back off") and home.state["rooms"]["porch"]["light"]["on"] is False
    assert (await journal.undo(undo_id))["undone"] is False  # once only
    garage = {"kind": "garage_open", "text": "The garage has been open 40 minutes.", "time": "21:05",
              "severity": "warn", "action": {"tool": "set_garage", "args": {"open": False}}}
    out = await reactor.handle(garage)
    assert out["acted"] and not out["text"].endswith("Undo?") and note.sent[-1]["ref"] is None
    assert buttons_for("anomaly", None, tokens) == []
    # whatever happens, "undo" never re-opens the garage
    said = (await journal.undo())["text"]
    assert "never happens on an undo" in said and home.state["garage"]["open"] is False


async def test_took_liberty_tool_is_basils_own_and_follows_the_ladder(db) -> None:  # type: ignore[no-untyped-def]
    from types import SimpleNamespace

    from basil.autonomy.liberty import register_liberty_tools
    from basil.skills.registry import ToolRegistry

    lad, note, home = _ladder(db), _Notifier(), _Home()
    journal = UndoJournal(db, home=home)
    reg = ToolRegistry()
    register_liberty_tools(reg, Liberty(lad, note), journal)
    tool = reg.get("took_liberty")
    assert "because" in tool.input_schema["required"]  # nothing is done or proposed without its why
    args = {"category": "reminders", "past": "moved the stretch reminder to 9 PM", "because": "you got home late"}
    assert "error" in await tool.handler(args, SimpleNamespace(source="voice"))  # with the user, he just answers
    assert "set to ask" in (await tool.handler({**args, "category": "calendar_holds"},
                                               SimpleNamespace(source="autonomous")))["error"]
    entry = await journal.record("reminder_cancel", "moved the stretch reminder", {"id": 3}, "autonomous")
    out = await tool.handler(args, SimpleNamespace(source="autonomous"))
    assert out["acted"] and out["undo_id"] == entry["id"]
    assert note.sent[-1]["text"] == "I moved the stretch reminder to 9 PM since you got home late. Undo?"
