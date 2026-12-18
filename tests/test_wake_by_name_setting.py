"""BASIL_WAKE_BY_NAME: off unless set; when on, the chosen name wakes without "hey", also after a rename."""
from __future__ import annotations

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil import brand
from basil.app import BasilApp
from basil.config import Settings
from basil.server import create_app
from basil.voice.byname import NameWakeMatcher
from basil.voice.wakeword import WakeWordMatcher, for_name
from tests.conftest import FakeAnthropic


def test_off_unless_set() -> None:
    assert Settings.from_env({}, dotenv=None).wake_by_name is False
    assert Settings.from_env({"BASIL_WAKE_BY_NAME": "true"}, dotenv=None).wake_by_name is True


def test_the_matcher_for_a_name() -> None:
    assert type(for_name("Juniper")) is WakeWordMatcher
    assert isinstance(for_name("Juniper", True), NameWakeMatcher)
    assert type(for_name("Basil", True)) is WakeWordMatcher  # the herb name keeps its own tuned rules


@pytest.mark.parametrize("on", [False, True])
async def test_the_app_and_a_rename_follow_the_setting(settings, clock, on: bool) -> None:  # type: ignore[no-untyped-def]
    settings.wake_by_name = on
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    web = TestClient(TestServer(create_app(basil)))
    await web.start_server()
    try:
        assert (await web.post("/api/assistant", json={"name": "Juniper"})).status == 200
        assert brand.assistant() == "Juniper"
        if on:
            assert basil.voice.wake.match("Juniper is the door locked?")[0]
        else:  # off: the default matcher, unchanged
            assert type(basil.voice.wake) is WakeWordMatcher
        assert basil.voice.wake.match("Hey Juniper, is the door locked?")[0]
        assert not basil.voice.wake.match("Juniper said the door was locked.")[0]
    finally:
        await web.close()
        await basil.stop()
