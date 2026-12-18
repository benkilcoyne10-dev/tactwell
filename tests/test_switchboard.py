"""Basil → Settings: every switch reads, validates, saves where Basil keeps it, applies live and survives a restart."""
from __future__ import annotations

import json
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil.app import BasilApp
from basil.brain.persona import WIT_SETTING
from basil.server import create_app
from basil.switchboard import DEVICE, PREFIX, SERVER
from basil.voice.tts import ElevenLabsTTS, KokoroLocalTTS
from tests.conftest import FakeAnthropic


@pytest.fixture
async def app(settings, clock):  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    yield basil
    await basil.stop()


@pytest.fixture
async def api(app):  # type: ignore[no-untyped-def]
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    yield client
    await client.close()


async def test_page_lists_every_switch_with_what_it_does(app) -> None:  # type: ignore[no-untyped-def]
    page = app.switchboard.page()
    keys = [r["key"] for r in page["server"]] + [d["key"] for d in page["device"]]
    for k in ("wit", "night_volume", "quiet_hours", "autonomy", "garage_auto_close", "spend_cap",
              "sounds", "daylight", "debrief"):
        assert k in keys
    for row in page["server"] + page["device"]:
        assert row["what"] and row["label"] and row["where"]


async def test_defaults_come_from_settings(app) -> None:  # type: ignore[no-untyped-def]
    v = app.switchboard.values()
    assert v["wit"] == "light"
    assert v["night_volume"] == 0.4
    assert v["quiet_hours"] == {"start": "22:00", "end": "08:00"}
    assert v["autonomy"] == "auto"
    assert v["garage_auto_close"] == 60
    assert v["spend_cap"] == 2


async def test_wit_saves_where_it_always_lived(app) -> None:  # type: ignore[no-untyped-def]
    app.switchboard.set("wit", "Full")
    assert app.db.get_setting(WIT_SETTING) == "full"
    with pytest.raises(ValueError):
        app.switchboard.set("wit", "savage")


async def test_night_volume_applies_to_the_voice(app) -> None:  # type: ignore[no-untyped-def]
    app.switchboard.set("night_volume", 0.7)
    assert app.voice.night_volume == 0.7
    assert json.loads(app.db.get_setting(PREFIX + "night_volume")) == 0.7
    for bad in (0, 1.5, "loud", float("nan")):
        with pytest.raises(ValueError):
            app.switchboard.set("night_volume", bad)


async def test_quiet_hours_reach_notifier_station_health_and_voice(app) -> None:  # type: ignore[no-untyped-def]
    app.switchboard.set("quiet_hours", {"start": "21:30", "end": "06:45"})
    assert (app.settings.quiet_start, app.settings.quiet_end) == ("21:30", "06:45")
    assert (app.notifier.quiet_start, app.notifier.quiet_end) == ("21:30", "06:45")
    assert (app.station_health.quiet_start, app.station_health.quiet_end) == ("21:30", "06:45")
    for bad in ({"start": "9pm", "end": "06:00"}, {"start": "22:00", "end": "22:00"}, "22-08", {"start": "25:00", "end": "01:00"}):
        with pytest.raises(ValueError):
            app.switchboard.set("quiet_hours", bad)


async def test_autonomy_updates_the_reactor_policy(app) -> None:  # type: ignore[no-untyped-def]
    app.switchboard.set("autonomy", "suggest")
    assert app.reactor.policy == "suggest" and app.settings.autonomy == "suggest"
    app.switchboard.set("autonomy", "auto")  # simulator: auto acts
    assert app.reactor.policy == "act"
    with pytest.raises(ValueError):
        app.switchboard.set("autonomy", "yolo")


async def test_garage_auto_close_zero_turns_it_off(app) -> None:  # type: ignore[no-untyped-def]
    app.switchboard.set("garage_auto_close", 15)
    assert app.rules.garage_auto_close_minutes == 15
    app.switchboard.set("garage_auto_close", 0)
    assert app.rules.garage_auto_close_minutes == 0
    with pytest.raises(ValueError):
        app.switchboard.set("garage_auto_close", -5)


async def test_spend_cap_updates_the_budget(app) -> None:  # type: ignore[no-untyped-def]
    app.switchboard.set("spend_cap", 3.5)
    assert app.settings.daily_budget_usd == 3.5
    with pytest.raises(ValueError):
        app.switchboard.set("spend_cap", 1000)


async def test_voice_speed_saves_where_it_always_lived(app) -> None:  # type: ignore[no-untyped-def]
    from basil.voice import speed as voice_speed

    app.switchboard.set("voice_speed", 1.4)
    assert voice_speed.get(app.db) == 1.4 and app.tts.speed == 1.4
    assert app.switchboard.values()["voice_speed"] == 1.4
    with pytest.raises(ValueError):
        app.switchboard.set("voice_speed", 3)


async def test_unknown_key_refused(app) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError):
        app.switchboard.set("unlock_on_arrival", True)


async def test_saved_overrides_survive_a_restart(settings, clock) -> None:  # type: ignore[no-untyped-def]
    first = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    first.switchboard.set("quiet_hours", {"start": "23:00", "end": "07:00"})
    first.switchboard.set("garage_auto_close", 20)
    first.switchboard.set("spend_cap", 2)
    first.switchboard.set("night_volume", 0.3)
    first.db.set_setting(PREFIX + "autonomy", "not json")  # a bad row is skipped, never fatal
    first.db.close()
    second = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    try:
        assert second.notifier.quiet_start == "23:00"
        assert second.rules.garage_auto_close_minutes == 20
        assert second.settings.daily_budget_usd == 2
        assert second.voice.night_volume == 0.3
        assert second.settings.autonomy == "auto"
        rows = {r["key"]: r for r in second.switchboard.page()["server"]}
        assert rows["autonomy"]["where"].startswith("default")
    finally:
        second.db.close()


async def test_night_volume_used_when_speaking_softly(app) -> None:  # type: ignore[no-untyped-def]
    app.switchboard.set("night_volume", 0.6)
    app.voice.night_fn = lambda: True
    assert app.voice.soft() and app.voice.night_volume == 0.6


async def test_api_reads_and_saves(api, app) -> None:  # type: ignore[no-untyped-def]
    page = await (await api.get("/api/settings")).json()
    assert {r["key"] for r in page["server"]} == set(SERVER)
    assert len(page["device"]) == len(DEVICE)
    resp = await api.post("/api/settings", json={"key": "garage_auto_close", "value": 30})
    assert resp.status == 200 and (await resp.json())["value"] == 30
    assert app.rules.garage_auto_close_minutes == 30
    bad = await api.post("/api/settings", json={"key": "quiet_hours", "value": {"start": "x", "end": "y"}})
    assert bad.status == 400
    resp = await api.post("/api/settings", json={"key": "wit", "value": "off"})
    assert (await resp.json())["value"] == "off"
    assert (await (await api.get("/api/persona")).json())["wit"] == "off"


def test_nothing_on_the_page_can_open_or_unlock() -> None:
    text: Any = json.dumps(SERVER).lower() + json.dumps(DEVICE).lower()
    assert "never opens it" in text and "always waits for your yes" in text
    assert not any(k in SERVER for k in ("unlock", "disarm", "open_garage"))


async def test_house_sensor_switches_apply_live(app) -> None:  # type: ignore[no-untyped-def]
    app.switchboard.set("door_open_alert", 20)
    assert app.rules.door_open_minutes == 20
    app.switchboard.set("sensor_lights", "off")
    assert app.motion_lights.enabled is False and app.switchboard.values()["sensor_lights"] == "off"
    app.hardware.home.map = {"light_default": {"brightness_pct": 30, "color_temp_kelvin": 2400}}
    app.switchboard.set("glow", 45)
    assert app.hardware.home.map["light_default"] == {"brightness_pct": 45, "color_temp_kelvin": 2400}


async def test_telling_basil_where_the_edifier_went_sets_its_room(app) -> None:  # type: ignore[no-untyped-def]
    from basil.switchboard import mic_for_room

    assert [mic_for_room(r) for r in ("the kitchen", "Living_Room", "my office", "garage gym", "attic")] == \
        ["tablet", "tablet", "pc", "none", None]
    out = await app.registry.execute("speaker_room", {"room": "kitchen"})
    assert not out.is_error and app.switchboard.values()["music_near"] == "tablet"
    out = await app.registry.execute("speaker_room", {"room": "attic"})
    assert "can't place" in out.content and app.switchboard.values()["music_near"] == "tablet"


async def test_backup_voice_applies_to_the_local_voice_and_survives_a_restart(app) -> None:  # type: ignore[no-untyped-def]
    local = KokoroLocalTTS("model.onnx", "voices.bin")  # never loaded: only its voice name is set
    app.tts.fallback = local
    assert app.switchboard.values()["backup_voice"] == "george"
    app.switchboard.set("backup_voice", "Lewis")
    assert local.voice == "bm_lewis" and app.switchboard.values()["backup_voice"] == "lewis"
    local.voice = "bm_george"
    assert "backup_voice" in app.switchboard.apply_saved()
    assert local.voice == "bm_lewis"
    with pytest.raises(ValueError):
        app.switchboard.set("backup_voice", "emma")


async def test_cloud_voice_lists_the_accounts_voices_switches_and_survives_a_restart(app, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    cloud = ElevenLabsTTS("k", "id-fred")
    app.tts.backend = cloud

    async def voices() -> dict[str, str]:
        return {"frederick": "id-fred", "george": "id-george"}

    monkeypatch.setattr(cloud, "voices", voices)
    assert not any(r["key"] == "cloud_voice" for r in app.switchboard.page()["server"])  # not listed yet
    await app.switchboard.load_cloud_voices()
    row = app.switchboard.page()["server"][0]
    assert (row["key"], row["value"], row["choices"]) == ("cloud_voice", "frederick", ["frederick", "george"])
    app.switchboard.set("cloud_voice", "George")
    assert cloud.voice_id == "id-george" and app.tts.lines is None
    cloud.voice_id = "id-fred"
    assert "cloud_voice" in app.switchboard.apply_saved() and cloud.voice_id == "id-george"
    with pytest.raises(ValueError):
        app.switchboard.set("cloud_voice", "nobody")


async def test_cloud_voice_list_failing_leaves_settings_without_the_row(app, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    cloud = ElevenLabsTTS("k", "id-fred")
    app.tts.backend = cloud

    async def voices() -> dict[str, str]:
        raise RuntimeError("offline")

    monkeypatch.setattr(cloud, "voices", voices)
    await app.switchboard.load_cloud_voices()
    assert not any(r["key"] == "cloud_voice" for r in app.switchboard.page()["server"])


async def test_voice_sample_is_returned_to_the_screen_and_a_failure_says_so(app, api, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    cloud = ElevenLabsTTS("k", "id-fred")
    app.tts.backend = cloud

    async def good(text: str) -> tuple[bytes, str]:
        return b"wav", "audio/wav"

    monkeypatch.setattr(cloud, "synthesize", good)
    res = await api.post("/api/settings/voice-sample", json={})
    assert res.status == 200 and (await res.json()) == {"audio_b64": "d2F2", "mime": "audio/wav"}

    async def bad(text: str) -> tuple[bytes, str]:
        raise RuntimeError("out of credits")

    monkeypatch.setattr(cloud, "synthesize", bad)
    assert (await api.post("/api/settings/voice-sample", json={})).status == 400
