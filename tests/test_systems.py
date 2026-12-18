"""The boot systems check reports what's really true and never pretends a demo is live."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from basil.systems import systems_check


class _DB:
    def __init__(self, last: str | None) -> None:
        self.last = last

    def one(self, sql: str, params: tuple = ()) -> dict | None:
        return {"d": self.last}


def _basil(*, google: str | None = "google", garmin_last: str | None = "2026-11-26", tts: str = "kokoro",
           stt: str = "onnx-whisper", push: int = 1, simulated: bool = False, brain: bool = True, tmp_path=None):  # type: ignore[no-untyped-def]
    from datetime import datetime

    return SimpleNamespace(
        google=SimpleNamespace(name=google) if google else None,
        settings=SimpleNamespace(model="claude-opus-5-5", garmin_email="x", garmin_password="y",
                                 garmin_tokenstore=str(tmp_path or "nowhere"), ha_url="http://homeassistant.local:8123"),
        db=_DB(garmin_last), tts=SimpleNamespace(name=tts), stt=SimpleNamespace(name=stt),
        push=SimpleNamespace(subscriptions=lambda: [{}] * push), hardware=SimpleNamespace(simulated=simulated),
        brain=SimpleNamespace(available=brain), clock=SimpleNamespace(now=lambda: datetime(2026, 11, 26, 21, 0)),
    )


def _by_key(items: list[dict]) -> dict[str, dict]:
    return {i["key"]: i for i in items}


def test_all_live() -> None:
    items = systems_check(_basil())
    assert [i["key"] for i in items] == ["brain", "google", "garmin", "voice", "push", "house"]
    assert all(i["ok"] for i in items), items
    by = _by_key(items)
    assert by["garmin"]["value"] == "synced today"
    assert by["house"]["value"] == "live · homeassistant.local"


def test_demo_and_missing_pieces_are_said_plainly() -> None:
    by = _by_key(systems_check(_basil(google="fixture", garmin_last="2026-11-20", tts="browser", stt="NullSTT",
                                      push=0, simulated=True, brain=False)))
    assert by["google"] == {"key": "google", "label": "Google", "value": "demo calendar", "ok": False}
    assert by["garmin"]["value"] == "synced 6 days ago" and not by["garmin"]["ok"]
    assert by["voice"]["value"] == "browser · off" and not by["voice"]["ok"]
    assert by["push"]["value"] == "no devices"
    assert by["house"]["value"] == "simulator" and not by["house"]["ok"]
    assert by["brain"]["value"] == "no model yet"
    assert not any(i["ok"] for i in by.values())


def test_push_says_when_the_newest_delivery_failed() -> None:
    b = _basil()
    b.push.last_ok, b.push.last_error, b.push.last_error_at = 100.0, "push service answered 403", 200.0
    assert _by_key(systems_check(b))["push"] == {"key": "push", "label": "Push", "value": "last delivery failed",
                                                 "ok": False}
    b.push.last_ok = 300.0  # a later delivery got through
    assert _by_key(systems_check(b))["push"]["ok"]


def test_a_broken_check_says_so_instead_of_vanishing() -> None:
    b = _basil()
    b.push = SimpleNamespace(subscriptions=lambda: 1 / 0)
    by = _by_key(systems_check(b))
    assert by["push"] == {"key": "push", "label": "Push", "value": "check failed", "ok": False}
    assert len(by) == 6


async def test_systems_api_answers(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        # a hang guard, not a speed limit: a sub-second limit failed whenever the PC was busy
        response = await asyncio.wait_for(client.get("/api/systems"), 30)
        body = await response.json()
        assert body["total"] == len(body["items"]) == 6 and 0 <= body["ok"] <= 6
        by = _by_key(body["items"])
        assert by["house"]["value"] == "simulator"  # the test app runs on the simulator, and says so
    finally:
        await client.close()
        await basil.stop()
