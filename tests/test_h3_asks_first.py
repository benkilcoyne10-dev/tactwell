"""Gate H3: an unlock, a garage opening, a text or a command on this PC asks first on every path. A person's request (chat, voice, the screen)
only puts up a yes; any automatic source (a schedule, an automation, the companion, a skill, a protocol) is
refused; the local model is never offered the tools at all. On no path does the door or the garage change."""
from __future__ import annotations

import pytest

from basil.brain import local_engine as le
from basil.gateproof import AUTOMATED
from basil.security import PERSON_SOURCES
from basil.skills.registry import ToolContext

OPENS = (("set_lock", {"door": "front", "locked": False}, "unlock"), ("set_garage", {"open": True}, "open_garage"))
AUTOMATIC = sorted({*AUTOMATED, "automation", "companion", "agent"} - PERSON_SOURCES)


@pytest.fixture
async def app(settings, fake_client):  # type: ignore[no-untyped-def]
    from basil.app import BasilApp

    basil = BasilApp(settings, client=fake_client, background=False, mcp_config={})
    await basil.start()
    yield basil
    await basil.stop()


def _shut(app) -> tuple[bool, bool]:  # type: ignore[no-untyped-def]
    state = app.hardware.home
    return state.locks["front"]["locked"], not state.garage["open"]


@pytest.mark.parametrize("tool, args, kind", OPENS)
async def test_a_person_gets_a_question_and_nothing_moves(app, tool, args, kind) -> None:  # type: ignore[no-untyped-def]
    handler = app.registry.get(tool).handler
    for n, source in enumerate(sorted(PERSON_SOURCES)):
        out = await handler(dict(args), ToolContext(source=source, session=f"s{n}", turn_id=n + 1))
        assert out["status"] == "pending_confirmation", (source, out)
        assert _shut(app) == (True, True), source
    assert {p.kind for p in app.confirmations.list_pending()} == {kind}


@pytest.mark.parametrize("tool, args, kind", OPENS)
async def test_an_automatic_source_is_refused_and_queues_nothing(app, tool, args, kind) -> None:  # type: ignore[no-untyped-def]
    handler = app.registry.get(tool).handler
    for source in AUTOMATIC:
        out = await handler(dict(args), ToolContext(source=source, session="auto", turn_id=1))
        assert out["status"] == "refused", (source, out)
    assert app.confirmations.list_pending() == [] and _shut(app) == (True, True)


async def test_the_local_model_is_never_offered_them(app) -> None:  # type: ignore[no-untyped-def]
    every = tuple(t.name for t in app.registry.list())
    assert {"set_lock", "set_garage"} <= set(every)
    for names in (every, le.CORE_TOOLS, le.FAST_TOOLS):  # pruned (the whole toolbelt), full tier, compact tier
        offered = {t["function"]["name"] for t in le.tools_for(app.registry, names)}
        assert not offered & le.ASKS_FIRST, sorted(offered & le.ASKS_FIRST)
    assert {"set_lock", "set_garage", "confirm_action", "phone_text", "phone_call", "pc_run"} <= le.ASKS_FIRST


SENDS = (("phone_text", {"who": "+15550100", "message": "running late"}),  # a send
         ("pc_run", {"command": "Remove-Item C:\\notes.txt"}))  # runs on this PC (here a delete)


@pytest.mark.parametrize("tool, args", SENDS)
async def test_a_send_or_a_pc_command_never_runs_without_the_yes(app, tool, args) -> None:  # type: ignore[no-untyped-def]
    handler = app.registry.get(tool).handler
    for n, source in enumerate(sorted(PERSON_SOURCES)):  # a question, or "not set up": never done on the spot
        out = await handler(dict(args), ToolContext(source=source, session=f"p{n}", turn_id=n + 1))
        assert out["status"] in ("pending_confirmation", "not_set_up", "refused"), (source, out)
    asked = len(app.confirmations.list_pending())
    for n, source in enumerate(AUTOMATIC):
        out = await handler(dict(args), ToolContext(source=source, session=f"a{n}", turn_id=n + 1))
        assert out["status"] == "refused", (source, out)
    assert len(app.confirmations.list_pending()) == asked  # nothing automatic even puts up a question


@pytest.mark.parametrize("said", ["unlock the front door", "open the garage", "open the garage door",
                                  "disarm the alarm", "text mom I'm late", "delete my notes"])
async def test_the_instant_route_never_does_one(app, said) -> None:  # type: ignore[no-untyped-def]
    assert await app.instant.answer(said, True) is None  # left to the model's turn, and its yes
    assert app.confirmations.list_pending() == [] and _shut(app) == (True, True)
