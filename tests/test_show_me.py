"""'Basil, show me the plan': the asking screen switches page, by voice or chat, with no model call."""
from __future__ import annotations

from basil.showme import show_request


def test_pages_from_plain_words() -> None:
    assert show_request("Basil, show me the plan") == ("Fresh start", "Here's the plan.")
    assert show_request("pull up the floorplan") == ("Home", "Here's the house.")
    assert show_request("open my inbox please") == ("Inbox", "Here's your inbox.")
    assert show_request("show me what you've noticed") == ("Memory", "Here's what I remember.")
    assert show_request("take me to the roadmap page") == ("Roadmap", "Here's the roadmap.")
    assert show_request("show me my flight")[0] == "Today"
    assert show_request("go to systems")[0] == "Systems"
    assert show_request("show me upkeep")[0] == "Upkeep"
    assert show_request("show me my missions") == ("Missions", "Here are your missions.")


def test_questions_and_unknown_pages_fall_through() -> None:
    assert show_request("show me how to fold a fitted sheet in under a minute") is None
    assert show_request("show me a picture of a heron") is None
    assert show_request("what's on today?") is None
    assert show_request("open the garage") is None  # never a page, and never this path


async def test_only_the_asking_screen_moves(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from basil.voice.pipeline import CURRENT_CLIENT
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    seen: list[dict] = []

    async def grab(event) -> None:  # type: ignore[no-untyped-def]
        seen.append(dict(event.data))

    basil.bus.subscribe("hud.navigate", grab)
    try:
        token = CURRENT_CLIENT.set("phone-abc")
        try:
            out = await basil.chat("show me the plan", session="zz-test-show")
        finally:
            CURRENT_CLIENT.reset(token)
        await basil.bus.drain()
        assert out == {"text": "Here's the plan.", "protocol": True}
        assert seen == [{"tab": "Fresh start", "client": "phone-abc"}]
    finally:
        await basil.stop()

from basil.cos.instant import _norm


def test_a_time_heard_with_a_space_is_one_time() -> None:
    assert _norm("wake me up at 6 30") == "wake me up at 6:30"
    assert _norm("set an alarm for 7 45 am") == "set an alarm for 7:45 AM"
