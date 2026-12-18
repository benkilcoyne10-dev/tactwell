"""Systems' live service map: green / amber / red from real events, last success kept across restarts."""
from __future__ import annotations

import json
from types import SimpleNamespace

from basil.servicemap import Heartbeats, service_map

NOW = 1_800_000_000.0


class Clock:
    def __init__(self) -> None:
        self.t = NOW

    def __call__(self) -> float:
        return self.t


def test_beats_persist_and_failures_override_until_the_next_success(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock()
    beats = Heartbeats(db, clock)
    beats.ok("brain")
    assert Heartbeats(db, clock).get("brain")["ok_at"] == NOW  # survives a restart
    clock.t += 5
    beats.fail("brain", "APIConnectionError: boom\n trace")
    again = Heartbeats(db, clock).get("brain")
    assert again["err"] == "APIConnectionError: boom trace" and again["err_at"] == NOW + 5
    clock.t += 5
    beats.ok("brain")  # right after a failure, a success is written even inside the 30 s throttle
    assert Heartbeats(db, clock).get("brain")["ok_at"] == NOW + 10


def _basil(db, **over):  # type: ignore[no-untyped-def]
    roadmap = SimpleNamespace(runs=lambda limit=1: [{"at": "2026-11-26 22:08", "name": "Context suggestions",
                                                      "result": "shipped"}])
    base = dict(
        db=db, settings=SimpleNamespace(model="claude-opus-5-5"), brain=SimpleNamespace(available=True),
        tts=SimpleNamespace(name="kokoro"), google=SimpleNamespace(name="google"),
        inbox=SimpleNamespace(last_scan=NOW - 600, last_error=""), hardware=SimpleNamespace(simulated=True),
        push=SimpleNamespace(subscriptions=lambda: [{}], last_ok=NOW - 3600, last_error="", last_error_at=0),
        roadmap=roadmap)
    base.update(over)
    return SimpleNamespace(**base)


def test_map_colours_from_real_state(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock()
    beats = Heartbeats(db, clock)
    beats.ok("brain")
    db.set_setting("garmin.last_sync", json.dumps({"at": NOW - 7200, "ok": True}))
    nodes = {n["key"]: n for n in service_map(_basil(db), beats, NOW)}
    assert [*nodes] == ["brain", "voice", "google", "garmin", "house", "push", "overnight"]
    assert nodes["brain"]["status"] == "green" and nodes["brain"]["last_ok"] == NOW
    assert nodes["voice"]["status"] == "green" and nodes["voice"]["detail"] == "kokoro · ready"  # configured, not used yet
    assert nodes["google"]["status"] == "green" and nodes["google"]["last_ok"] == NOW - 600
    assert nodes["garmin"]["status"] == "green" and nodes["garmin"]["last_ok"] == NOW - 7200
    assert nodes["house"]["status"] == "amber" and "simulator" in nodes["house"]["detail"]  # never passes as live
    assert nodes["push"]["status"] == "green" and nodes["push"]["last_ok"] == NOW - 3600
    assert nodes["overnight"]["status"] in ("green", "amber") and nodes["overnight"]["last_ok"]


def test_failures_go_red_and_missing_setup_goes_amber(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock()
    beats = Heartbeats(db, clock)
    beats.ok("voice")
    clock.t += 1
    beats.fail("voice", "RuntimeError: Kokoro error 500")
    db.set_setting("garmin.last_sync", json.dumps({"at": NOW, "ok": False, "error": "GarthHTTPError: 429"}))
    basil = _basil(db, brain=SimpleNamespace(available=False), google=SimpleNamespace(name="fixture"),
                   inbox=SimpleNamespace(last_scan=0, last_error=""),
                   push=SimpleNamespace(subscriptions=lambda: [], last_ok=None, last_error="", last_error_at=0),
                   roadmap=SimpleNamespace(runs=lambda limit=1: [{"at": "2026-11-26 22:00", "name": "X", "result": "failed"}]))
    nodes = {n["key"]: n for n in service_map(basil, beats, NOW + 2)}
    assert nodes["brain"] == {**nodes["brain"], "status": "amber", "detail": "no model yet"}
    assert nodes["voice"]["status"] == "red" and "Kokoro" in nodes["voice"]["error"]
    assert nodes["google"]["status"] == "amber" and nodes["google"]["detail"] == "demo calendar"
    assert nodes["garmin"]["status"] == "red" and "429" in nodes["garmin"]["error"]
    assert nodes["push"]["status"] == "amber"
    assert nodes["overnight"]["status"] == "red"
    # an old failure fades to amber after an hour rather than staying red forever
    later = {n["key"]: n for n in service_map(basil, beats, NOW + 2 + 3601)}
    assert later["voice"]["status"] == "amber"


def test_a_broken_check_shows_red_instead_of_hiding(db) -> None:  # type: ignore[no-untyped-def]
    basil = _basil(db, roadmap=SimpleNamespace(runs=lambda limit=1: 1 / 0))
    nodes = {n["key"]: n for n in service_map(basil, Heartbeats(db, Clock()), NOW)}
    assert nodes["overnight"]["status"] == "red" and nodes["overnight"]["detail"] == "check failed"


async def test_bus_events_beat_and_the_route_serves_the_map(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        await basil.bus.publish("brain.done", {"session": "zz-test", "text": "hi"})
        await basil.bus.publish("voice.say", {"has_audio": True})
        await basil.bus.publish("device.changed", {"kind": "light", "id": "kitchen", "source": "simulator"})
        await basil.bus.drain()
        assert basil.beats.get("brain").get("ok_at") and basil.beats.get("voice").get("ok_at")
        assert not basil.beats.get("house").get("ok_at")  # the simulator never proves Home Assistant is alive
        body = await (await client.get("/api/servicemap")).json()
        assert len(body["nodes"]) == 7 and sum(body["counts"].values()) == 7
        house = next(n for n in body["nodes"] if n["key"] == "house")
        assert house["status"] == "amber"
    finally:
        await client.close()
        await basil.stop()
