"""Audit of Nov 29, S2 and S3 (research/audit-2026-11-29.md): what counts as the user's yes.

Fake speakers and executors; nothing is sent, run or played. The xfail tests describe what a fix has to do.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from basil.claude_inbox import ClaudeInbox
from basil.events import EventBus
from basil.security import ConfirmationManager, hash_pin, said_yes
from basil.skills.registry import ToolContext, ToolRegistry
from basil.tools.claude_code import register_claude_code_tools
from basil.voice.pipeline import VoicePipeline
from tests.test_barge_in import FakeSpeakers


async def spoken(words: str, pin_hash: str = "") -> bool:
    """Say ``words`` while a text is waiting for the user's yes. True when the text went."""
    ran: list[int] = []

    async def send() -> None:
        ran.append(1)

    confirmations = ConfirmationManager(pin_hash)
    confirmations.request("phone_text", "text Mom: hi", {}, send, turn_id=3, session="voice:living_room")
    bus = EventBus()
    pipe = VoicePipeline(bus, None, None, None, FakeSpeakers(bus), confirmations=confirmations)
    await pipe._command(words, "living_room")
    return bool(ran)


async def test_a_confirmed_action_that_failed_says_so_not_done() -> None:
    """Nov 30: with DUMMY locked a text fails and returns its summary instead of raising; Basil said "Done." anyway."""
    async def send() -> dict:
        return {"status": "failed", "summary": "I couldn't send it: DUMMY is locked."}

    confirmations = ConfirmationManager("")
    confirmations.request("phone_text", "text Mom: hi", {}, send, turn_id=3, session="voice:living_room")
    bus = EventBus()
    pipe = VoicePipeline(bus, None, None, None, FakeSpeakers(bus), confirmations=confirmations)
    assert await pipe._command("confirm", "living_room") == "I couldn't send it: DUMMY is locked."


@pytest.mark.parametrize("words", ["confirm", "Go ahead.", "Do it.", "Yes, confirm."])
async def test_a_plain_yes_confirms(words: str) -> None:
    assert await spoken(words)


@pytest.mark.parametrize("words", ["No.", "Don't.", "What time is it?", "I never said go ahead."])
async def test_other_talk_does_not_confirm(words: str) -> None:
    assert not await spoken(words)


@pytest.mark.parametrize("words", [
    "Go ahead and cancel that.",
    "Do it later, not now.",
    "Go ahead, I'm listening.",
    "Confirm nothing.",
    "Yes, go ahead and tell me the weather.",
])
async def test_a_sentence_that_is_not_a_yes_never_confirms(words: str) -> None:
    assert not await spoken(words)


async def test_with_a_pin_a_loose_sentence_runs_nothing() -> None:
    assert not await spoken("Go ahead and cancel that.", hash_pin("4219", iterations=1000))


@pytest.mark.parametrize("words", ["ok, what's the weather?", "no, don't unlock it", ""])
def test_these_are_not_a_yes(words: str) -> None:
    assert not said_yes(words)


@pytest.mark.parametrize("words", ["ok open spotify", "sure, open my email"])
def test_opening_something_else_is_not_a_yes(words: str) -> None:
    assert not said_yes(words)


UNHEARD = "SECOND INSTRUCTION OWNER NEVER HEARD"
LONG = "Have Claude make the Today card's font bigger. " + "Also tidy up. " * 10 + UNHEARD


async def tell_claude(tmp_path: Path) -> tuple[dict, ConfirmationManager]:
    registry, confirmations = ToolRegistry(), ConfirmationManager()
    register_claude_code_tools(registry, ClaudeInbox(tmp_path / "requests"), confirmations)
    out = await registry.execute(
        "claude_code_request", {"request": LONG},
        ToolContext(session="s", source="voice", turn_id=1, user_text="tell claude to make the font bigger"))
    return out.data, confirmations


async def test_the_confirmation_carries_the_whole_request(tmp_path: Path) -> None:
    _, confirmations = await tell_claude(tmp_path)
    assert confirmations.list_pending()[0].params["request"] == LONG


async def test_owner_is_shown_everything_that_would_be_queued(tmp_path: Path) -> None:
    """Either Basil refuses a request its readback doesn't cover, or the user hears or sees all of it."""
    out, confirmations = await tell_claude(tmp_path)
    assert out["status"] == "pending_confirmation"
    assert UNHEARD in out["say"] and UNHEARD in confirmations.list_pending()[0].description
    assert out["say"].startswith("Send Claude Code this: make the Today card")  # no second "have Claude" inside


# ---------------------------------------------------------------- a plain yes/no to a waiting call or text (Nov 30)
from types import SimpleNamespace  # noqa: E402

from basil.voice.pipeline import bare_answer  # noqa: E402


def test_bare_answers() -> None:
    for yes in ("Yes.", "Yeah", "Basil, yes.", "Yes please", "Okay.", "Yep!"):
        assert bare_answer(yes) == "yes", yes
    for no in ("No.", "Nope", "Cancel.", "No, not now", "Don't."):
        assert bare_answer(no) == "no", no
    for other in ("Yes, I love this song", "A puzzle, yes.", "yes yes yes yes", "", "Say yes to go ahead.",
                  "not yes"):
        assert bare_answer(other) == "", other


def waiting(kind: str = "phone_call", session: str = "voice:living_room", n: int = 1) -> tuple[VoicePipeline, list]:
    ran: list[str] = []
    confirmations = ConfirmationManager("")
    for i in range(n):
        async def go(i: int = i) -> dict:
            ran.append(f"{kind}{i}")
            return {"status": "done"}
        confirmations.request(kind, f"{kind} mom", {}, go, turn_id=3, session=session)
    bus = EventBus()
    return VoicePipeline(bus, None, None, None, FakeSpeakers(bus), confirmations=confirmations), ran


async def test_a_plain_yes_confirms_a_waiting_call() -> None:
    pipe, ran = waiting()
    assert pipe.awaiting_yes("living_room") is not None
    reply = await pipe._command("Yes.", "living_room")
    assert ran == ["phone_call0"] and reply and reply.startswith("Done.")


async def test_a_plain_no_drops_it() -> None:
    pipe, ran = waiting("phone_text")
    assert "Cancelled 1" in (await pipe._command("No.", "living_room"))
    assert ran == [] and pipe.confirmations.list_pending() == []


async def test_a_plain_yes_never_unlocks_or_runs_anything_stricter() -> None:
    for kind in ("unlock", "open_garage", "pc_command", "mcp_write"):
        pipe, ran = waiting(kind)
        assert pipe.awaiting_yes("living_room") is None
        assert await pipe._command("Yes.", "living_room") is None and ran == [], kind  # the brain decides, as before


async def test_only_the_station_that_asked_and_only_one_waiting() -> None:
    pipe, ran = waiting(session="voice:tablet")
    assert pipe.awaiting_yes("living_room") is None and await pipe._command("Yes.", "living_room") is None
    pipe2, ran2 = waiting(n=2)
    assert pipe2.awaiting_yes("living_room") is None
    assert ran == [] and ran2 == []


async def test_with_a_pin_set_a_plain_yes_still_needs_it() -> None:
    pipe, ran = waiting()
    pipe.confirmations.pin_hash = hash_pin("4219", iterations=1000)
    reply = await pipe._command("Yes.", "living_room")
    assert ran == [] and "PIN" in reply


async def test_a_plain_yes_to_a_call_that_fails_says_why() -> None:
    async def go() -> dict:
        return {"status": "failed", "summary": "Phone Link didn't open the call."}

    confirmations = ConfirmationManager("")
    confirmations.request("phone_call", "call mom", {}, go, turn_id=3, session="voice:living_room")
    bus = EventBus()
    pipe = VoicePipeline(bus, None, None, None, FakeSpeakers(bus), confirmations=confirmations)
    assert await pipe._command("Yes.", "living_room") == "Phone Link didn't open the call."


async def test_a_stop_heard_as_yeah_never_sends_or_calls() -> None:
    """"Hey Basil, stop" came back "Yeah." (Nov 29, 14:12): after a wake cut him off, that is not a yes."""
    pipe, ran = waiting("phone_text")
    pipe.wake_cut("living_room")
    for heard in ("Yeah.", "Okay.", "Sure."):
        assert await pipe._command(heard, "living_room") is None and ran == [], heard
    assert (await pipe._command("Basil, yes.", "living_room")).startswith("Done.") and ran


async def test_a_yes_after_a_newer_question_confirms_nothing() -> None:
    pipe, ran = waiting()
    pipe.brain = SimpleNamespace(current_turn=lambda session: 4)  # asked in turn 3; Basil has asked something since
    assert pipe.awaiting_yes("living_room") is None and await pipe._command("Yes.", "living_room") is None
    pipe.brain = SimpleNamespace(current_turn=lambda session: 3)
    assert pipe.awaiting_yes("living_room") is not None and ran == []


def test_the_words_the_prompt_asks_for() -> None:
    assert bare_answer("Yes, send it.", "phone_text") == "yes" == bare_answer("Send it.", "phone_text")
    assert bare_answer("Yes, call her.", "phone_call") == "yes" == bare_answer("Call him now", "phone_call")
    assert bare_answer("Send it.", "phone_call") == "" == bare_answer("Call her.", "phone_text")
    assert bare_answer("Don't send it.", "phone_text") == "" and bare_answer("Send it.") == ""


async def test_a_confirm_said_at_one_station_never_runs_another_ones_action() -> None:
    pipe, ran = waiting("unlock", session="console")
    reply = await pipe._command("Go ahead.", "tablet")
    assert ran == [] and "Nothing asked here" in reply
    code = pipe.confirmations.list_pending()[0].id
    assert (await pipe._command(f"Confirm {code}.", "tablet")).startswith("Done.") and ran


async def test_the_model_cant_carry_a_yes_across_conversations() -> None:
    from basil.skills.registry import ToolContext
    from basil.tools.house import asked_elsewhere

    pipe, _ = waiting("unlock", session="console")
    action = pipe.confirmations.list_pending()[0]

    def ctx(session: str, said: str) -> ToolContext:
        return ToolContext(session=session, source="voice", turn_id=9, user_text=said)

    assert asked_elsewhere(pipe.confirmations, action.id, ctx("voice:tablet", "yes go ahead"))
    assert not asked_elsewhere(pipe.confirmations, action.id, ctx("console", "yes"))
    assert not asked_elsewhere(pipe.confirmations, action.id, ctx("voice:tablet", f"confirm {action.id}"))


async def test_a_plain_yes_expires_and_never_answers_an_unheard_question() -> None:
    pipe, ran = waiting()
    action = pipe.confirmations.list_pending()[0]
    pipe.__dict__["_unheard"] = {action.id}
    assert pipe.awaiting_yes("living_room") is None
    pipe.__dict__["_unheard"] = set()
    action.created -= 60
    assert pipe.awaiting_yes("living_room") is None and ran == []
