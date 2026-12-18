""""What time did I get home?" answers from the saved arrivals and departures, never from a guess."""

from types import SimpleNamespace

import pytest

from basil.clock import Clock
from basil.cos.instant import Instant


def _instant(changes: list) -> Instant:
    out = Instant(Clock(), mode_fn=lambda: "live")
    out.presence = SimpleNamespace(changes=lambda: changes)
    return out


def _now() -> float:
    return Clock().now().timestamp()


@pytest.mark.parametrize("said", ["what time did I get home?", "when did I come back home",
                                  "when did I get back today", "what time did I arrive home",
                                  "when did I get to the house"])
async def test_arrival(said: str) -> None:
    reply = await _instant([{"state": "home", "at": _now(), "restarted": False}]).answer(said, True)
    assert reply is not None and reply.startswith("I saw you get home at "), reply


async def test_departure_old_day_and_none_seen() -> None:
    old = [{"state": "away", "at": _now() - 3 * 86400, "restarted": False}]
    assert " on " in await _instant(old).answer("when did I leave", True)
    assert await _instant(old).answer("when did I leave today", True) == "I haven't seen you leave today."
    assert await _instant([]).answer("what time did I get home", True) == "I haven't seen you get home."


async def test_change_during_a_restart_is_not_given_as_the_time() -> None:
    reply = await _instant([{"state": "home", "at": _now(), "restarted": True}]).answer("when did I get home", True)
    assert reply is not None and reply.startswith("I didn't see you get home"), reply


@pytest.mark.parametrize("said", ["when did I get my license", "when did I arrive", "when did I leave the oven on"])
async def test_other_questions_are_left_alone(said: str) -> None:
    assert "I saw you" not in (await _instant([]).answer(said, True) or "")
    assert "haven't seen you" not in (await _instant([]).answer(said, True) or "")


async def test_presence_saves_each_change(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp

    app = BasilApp(settings, client=fake_client, background=False)
    try:
        p = app.presence
        p.state, p._saved = "away", None
        await p._change("home")
        p._gone_since = 1000.0
        await p._change("away")
        assert [c["state"] for c in p.changes()] == ["home", "away"] and p.changes()[1]["at"] == 1000.0
        reply = await app.chat("what time did I get home?", session="zz-test-when-home")
        assert reply["text"].startswith("I saw you get home") and not fake_client.stream_calls
    finally:
        app.db.close()
