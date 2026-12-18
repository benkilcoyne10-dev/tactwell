"""The whole of Basil wired together, with a fake Anthropic client and the simulator."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from typing import Any

import pytest

from basil.app import BasilApp
from basil.skills.registry import ToolContext
from tests.conftest import CHICAGO, FakeAnthropic, Recorder, text_message, tool_message


class FakeMCP:
    server_info = {"serverInfo": {"name": "notes"}}

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def initialize(self) -> dict[str, Any]:
        return self.server_info

    async def list_tools(self) -> list[dict[str, Any]]:
        return [{"name": "search_notes"}, {"name": "create_note"}]

    async def call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((name, args))
        return {"content": [{"type": "text", "text": f"{name} done"}]}

    async def close(self) -> None:
        return None


@pytest.fixture
async def app(settings, clock):  # type: ignore[no-untyped-def]
    mcp = FakeMCP()
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False,
                     mcp_config={"notes": {"url": "https://notes.invalid", "writes": "approval"}},
                     mcp_client_factory=lambda name, cfg: mcp)
    basil.fake_mcp = mcp  # type: ignore[attr-defined]
    await basil.start()
    yield basil
    await basil.stop()


async def test_start_seeds_the_mind_map_and_reports_state(app) -> None:  # type: ignore[no-untyped-def]
    state = await app.state()
    assert state["hardware"] == "simulator" and state["brain_available"] and state["model"] == "claude-opus-5-5"
    assert state["mindmap_counts"]["active"] == 9  # centre plus the eight default branches
    assert app.mindmap.root()["label"] == "Me"
    assert state["mcp"][0]["read_tools"] == ["mcp_notes_search_notes"]
    assert state["mcp"][0]["write_tools"] == ["mcp_notes_create_note"]
    assert not app.health.is_empty()  # demo data in the simulator
    assert {"mindmap_view", "add_task", "set_lock", "note_guess", "mcp_notes_search_notes"} <= set(app.registry.names())
    await app.start()  # starting twice is a no-op


async def test_chat_runs_tools_and_gates_unlocking(app) -> None:  # type: ignore[no-untyped-def]
    client: FakeAnthropic = app.brain._client
    client.script = [tool_message(("t1", "set_lock", {"door": "front", "locked": False})),
                     text_message("Ready to unlock the front door. Confirm when you're ready.")]
    reply = await app.chat("Basil, unlock the front door", session="s1")
    assert "Confirm" in reply["text"]
    pending = app.confirmations.list_pending()
    assert len(pending) == 1 and (await app.hardware.home.get_state())["locks"]["front"]["locked"] is True
    context = client.stream_calls[0]["messages"]
    assert any("pending confirmations" in str(m) or "source: chat" in str(m) for m in context)
    await app.confirmations.confirm(pending[0].id, source="hud_button")
    assert (await app.hardware.home.get_state())["locks"]["front"]["locked"] is False


async def test_a_voice_turn_says_where_owner_is_in_his_words(app) -> None:  # type: ignore[no-untyped-def]
    """At his desk upstairs, Basil said he was "coming through clearly on the living room speaker"."""
    from basil.hal.simulator import PC_MIC_CLIENT
    from basil.voice.pipeline import CURRENT_CLIENT

    token = CURRENT_CLIENT.set(PC_MIC_CLIENT)
    try:
        text = await app._context("how do I sound?", "voice", "living_room")
    finally:
        CURRENT_CLIENT.reset(token)
    first = text.splitlines()[0]
    assert first.startswith("source: voice, heard at the user's desk upstairs") and "living_room" not in first
    assert "downstairs living room" in (await app._context("what time is it", "voice", "tablet")).splitlines()[0]


async def test_context_lists_rules_tasks_gym_and_quiet_hours(app, clock) -> None:  # type: ignore[no-untyped-def]
    await app.board.add("Pick a move day", state="waiting_on_you", question="Which?", default_answer="Mon")
    text = await app._context("From now on, keep briefings under a minute", "chat", "gym")
    assert "saved this as a standing rule" in text and "tasks waiting on the user: 1" in text and "room: gym" in text
    forgot = await app._context("Forget about the canoe trip", "chat", None)
    assert "deleted 0 memories" in forgot
    clock.freeze(datetime(2026, 11, 26, 23, 0, tzinfo=CHICAGO))
    assert "quiet hours" in await app._context("hi", "chat", None)


async def test_offline_chat_still_learns(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, None, clock=clock, background=False, mcp_config={})
    basil.brain.local = basil.brain.backup = None  # no other mind either
    try:
        rec = Recorder(basil.bus, "brain.done")
        reply = await basil.chat("Never call me sir")
        assert reply == {"text": 'Saved as a rule: "Never call me sir".', "offline": True}
        assert (await basil.chat("Forget the fence"))["text"].startswith("Forgotten: 0 item(s)")
        assert "API key" in (await basil.chat("What's up?"))["text"] and len(rec.of("brain.done")) == 3
    finally:
        await basil.stop()


@pytest.mark.parametrize("mind", ["local", "backup"])
async def test_chat_without_a_key_reaches_the_other_mind(settings, clock, mind) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, None, clock=clock, background=False, mcp_config={})

    async def ready() -> bool:
        return True

    async def ask(text: str, **_: Any) -> Any:
        return SimpleNamespace(to_dict=lambda: {"text": f"answered: {text}"})

    basil.brain.local = SimpleNamespace(ready=ready) if mind == "local" else None
    basil.brain.backup = SimpleNamespace(ready=True) if mind == "backup" else None
    basil.brain.ask = ask  # type: ignore[method-assign]
    try:
        assert (await basil.chat("What's up?"))["text"] == "answered: What's up?"
        if mind == "local":  # a photo needs Claude, so the key message still shows
            assert "API key" in (await basil.chat("What is this?", images=[(b"x", "image/png")]))["text"]
    finally:
        await basil.stop()


async def test_mcp_writes_need_confirmation(app) -> None:  # type: ignore[no-untyped-def]
    result = await app.registry.execute("mcp_notes_create_note", {"title": "Mats"}, ToolContext(source="chat"))
    assert result.data["status"] == "pending_confirmation" and app.fake_mcp.calls == []
    action = app.confirmations.list_pending()[0]
    assert "create_note on notes" in action.description
    await app.confirmations.confirm(action.id, source="hud_button")
    assert app.fake_mcp.calls == [("create_note", {"title": "Mats"})]
    refused = await app.registry.execute("mcp_notes_create_note", {}, ToolContext(source="autonomous"))
    assert refused.data["status"] == "refused"


async def test_reminders_gym_and_mind_map_events(app, clock) -> None:  # type: ignore[no-untyped-def]
    await app._reminder_fired({"kind": "timer", "text": "Sauna", "room": None})
    await app._reminder_fired({"kind": "reminder", "text": "Call Dana"})
    texts = [n["text"] for n in app.notifier.list()]
    assert "Timer's done: Sauna" in texts and "Reminder: Call Dana" in texts
    await app.bus.publish("gym.session_started", {"session": {"client": "Brady"}})
    await app.bus.publish("gym.session_ended", {"session": {"client": "Brady", "duration_min": 58.4}})
    await app.bus.publish("gym.session_ended", {})
    texts = [n["text"] for n in app.notifier.list()]
    assert "Session started with Brady." in texts and "Session with Brady logged, 58 minutes." in texts
    assert "Session with your client logged." in texts
    task = await app.board.add("Hypertrophy lift plan for next week")
    node = app.mindmap.by_ref(f"task:{task['id']}")
    assert app.mindmap.get(node["parent_id"])["label"] == "Health"


async def test_background_services_start_and_stop(settings, clock, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import sys

    settings.local_mic = True
    # no sound device: tests never open a real mic, even on the PC whose desk mic Basil listens through
    monkeypatch.setitem(sys.modules, "sounddevice", None)
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=True, mcp_config={})
    await basil.start()
    assert basil.started and basil.mic is None  # no sound device in tests, so the mic stays off
    await basil.stop()
    assert not basil.started


async def test_what_did_you_just_do(app) -> None:  # type: ignore[no-untyped-def]
    client: FakeAnthropic = app.brain._client
    client.script = [tool_message(("t1", "set_light", {"room": "office", "on": True})), text_message("Done.")]
    await app.chat("Basil, light up the desk area for me", session="s1", source="chat")
    said = (await app.chat("what did you just do?", session="s1"))["text"]
    assert 'I heard: "Basil, light up the desk area for me". Set light' in said
    assert len(client.stream_calls) == 2  # the question itself asked no model


async def test_no_i_meant_redoes_the_reminder(app) -> None:  # type: ignore[no-untyped-def]
    await app.chat("remind me on Friday at 5 pm to call Dave", source="chat")
    said = (await app.chat("no, Saturday", source="chat"))["text"]
    assert said.startswith("Changed Friday to Saturday.")
    again = (await app.chat("no, I meant Irma", source="chat"))["text"]
    assert again.startswith("Changed Dave to Irma.")
    live = [r["text"] for r in app.db.query("SELECT text FROM reminders WHERE status='pending'")]
    assert len([x for x in live if "Irma" in x or "Dave" in x]) == 1 and not app.brain._client.stream_calls
