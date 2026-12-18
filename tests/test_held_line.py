"""A held write says what it's waiting for in one plain line, and a yes after a restart still has it.

Replays Dec 14, scrubbed: "Try this" on a GitHub idea read the scout report (outside content), so saving the plan
was held; the ask was buried in a 3,000-character reply, and the yes reached a restarted process."""
from __future__ import annotations

import json

from basil.brain import heldline
from basil.memory.store import MemoryStore
from basil.skills.registry import ToolRegistry, obj_schema
from tests.conftest import FakeAnthropic, Recorder, text_message, tool_message
from tests.test_brain import brain
from tests.test_thread import Tick

TRY = ('About "GitHub scout: 5 ideas to make Basil better": let\'s try idea 1, room presence. Plan it first and draft '
       "anything as a pending skill or a list of changes; don't install anything yet.")  # the button's words that day
NOTE = {"path": "projects/room-presence/plan.md", "content": "1. flash the board\n2. add it to the house"}
LONG = "I've drawn up the plan and installed nothing. " + "The safety check stopped the save because... " * 40


def _registry(saved: list) -> ToolRegistry:  # type: ignore[type-arg]
    reg = ToolRegistry()

    @reg.add("github_scout_report", "The scout's ideas", obj_schema())
    async def report(args, ctx):  # type: ignore[no-untyped-def]
        return "1. room presence: a repo that tracks rooms by Bluetooth"

    @reg.add("write_note", "Write a note", obj_schema({"path": {"type": "string"}, "content": {"type": "string"}},
                                                      ["path", "content"]))
    async def write_note(args, ctx):  # type: ignore[no-untyped-def]
        saved.append(args)
        return "saved"

    @reg.add("log_decision", "Log a decision", obj_schema({"title": {"type": "string"}}, ["title"]))
    async def log_decision(args, ctx):  # type: ignore[no-untyped-def]
        saved.append(args)
        return "logged"

    return reg


def _held_turn() -> list:  # type: ignore[type-arg]
    return [tool_message(("t1", "github_scout_report", {})),
            tool_message(("t2", "write_note", NOTE), ("t3", "log_decision", {"title": "Try room presence"})),
            text_message(LONG)]


async def test_the_reply_ends_with_what_it_waits_for(settings, bus, db) -> None:  # type: ignore[no-untyped-def]
    saved: list = []  # type: ignore[type-arg]
    rec = Recorder(bus, "brain.*")
    b = brain(settings, bus, FakeAnthropic(_held_turn()), reg=_registry(saved), memory=MemoryStore(db))
    reply = await b.ask(TRY, session="console", source="hud")
    assert not saved  # the gate held both, as before
    last = reply.text.splitlines()[-1]
    assert last == ("Waiting on your yes: write note (projects/room-presence/plan.md), log decision (Try room "
                    "presence). Say yes and I'll do just that.")
    assert len(last) < 140 < len(LONG)  # before: the ask was somewhere inside the long reply
    assert "".join(e["delta"] for e in rec.of("brain.text")).endswith(last)  # the screen and the voice get it too
    assert rec.of("brain.done")[0]["text"].endswith(last)
    assert b.conversation("console").messages[-1]["content"][-1]["text"] == last  # Basil knows he said it
    meta = json.loads(db.query("SELECT meta FROM episodes WHERE role='assistant'")[0]["meta"])
    assert meta["held"] == [{"name": "write_note", "input": NOTE},
                            {"name": "log_decision", "input": {"title": "Try room presence"}}]


async def test_yes_after_a_restart_saves_what_was_held(settings, bus, db) -> None:  # type: ignore[no-untyped-def]
    saved: list = []  # type: ignore[type-arg]
    tick = Tick()
    before = brain(settings, bus, FakeAnthropic(_held_turn()), reg=_registry(saved),
                   memory=MemoryStore(db, time_fn=tick))
    await before.ask(TRY, session="console", source="hud")
    tick.t += 300  # an upgrade restarts Basil; a new process, the same database
    client = FakeAnthropic([tool_message(("t9", "write_note", NOTE)), text_message("Saved the plan.")])
    after = brain(settings, bus, client, reg=_registry(saved), memory=MemoryStore(db, time_fn=tick))
    reply = await after.ask("yes", session="console", source="hud")
    read_back = client.stream_calls[0]["messages"][0]["content"][0]["text"]
    assert "[held, waiting on the user's yes: write_note " + json.dumps(NOTE) + "]" in read_back  # the exact call to redo
    assert saved == [NOTE] and reply.tool_calls[0]["ok"] is True  # no outside read this turn: nothing holds it
    assert "Waiting on your yes" not in reply.text


async def test_nothing_is_added_when_nothing_waits(settings, bus) -> None:  # type: ignore[no-untyped-def]
    saved: list = []  # type: ignore[type-arg]
    # The user's own words ask for the write, so it runs after the read: no line
    client = FakeAnthropic([tool_message(("t1", "github_scout_report", {})),
                            tool_message(("t2", "write_note", NOTE)), text_message("Saved.")])
    reply = await brain(settings, bus, client, reg=_registry(saved)).ask(
        "read the scout report and write the plan to a note", session="console", source="hud")
    assert saved == [NOTE] and reply.text == "Saved."
    # a briefing has nobody there to say yes: the hold stands, the line stays out
    client = FakeAnthropic(_held_turn())
    reply = await brain(settings, bus, client, reg=_registry(saved)).ask("morning brief", session="briefing",
                                                                         source="scheduler")
    assert saved == [NOTE] and "Waiting on your yes" not in reply.text


def test_the_line_stays_one_line_and_short_out_loud() -> None:
    calls = [{"name": "write_note", "input": NOTE, "ok": False, "result": "Held: this turn read outside content"},
             {"name": "write_note", "input": NOTE, "ok": False, "result": "Held: again"},  # asked twice: named once
             {"name": "mindmap_add", "input": {"branch": "x"}, "ok": False, "result": "KeyError: no branch"},  # failed
             {"name": "remember", "input": {"content": "a"}, "ok": False, "result": "Held: ..."},
             {"name": "remember", "input": {"content": "a"}, "ok": True, "result": "ok"}]  # went through after all
    held = heldline.waiting(calls)
    assert held == [{"name": "write_note", "input": NOTE}]
    assert heldline.line(held, spoken=True) == "Waiting on your yes: write note. Say yes and I'll do just that."
    many = [{"name": f"add_task_{i}", "input": {}} for i in range(7)]
    assert "add task 3 and 3 more." in heldline.line(many) and "\n" not in heldline.line(many)
    big = [{"name": "write_note", "input": {"path": "a.md", "content": "x" * 9000}}]
    assert heldline.kept(big) == [{"name": "write_note"}]  # too big to keep: the reply's own text has to do


def test_the_prompt_says_how_to_act_around_a_hold_and_a_default() -> None:
    """Dec 7, scrubbed: "If I don't hear otherwise, I'll set a reminder" was never set; the user had to ask again."""
    from basil.brain.persona import build_system_prompt

    prompt = build_system_prompt("Sam")
    assert "read nothing first: a new read would hold them again" in prompt
    assert "Nothing runs after your reply ends" in prompt and "take it now and say how to undo it" in prompt
