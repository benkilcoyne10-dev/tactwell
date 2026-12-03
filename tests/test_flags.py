"""Feature flags: on by default, switched off in one tap, gate their routes, never touch data or safety gates."""
from __future__ import annotations

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil.app import BasilApp
from basil.flags import KEY, OFF_IN_FRESH_STORE, SWITCHES, Flags
from basil.server import create_app
from tests.conftest import FakeAnthropic


def test_on_by_default_and_switch_round_trip(db) -> None:  # type: ignore[no-untyped-def]
    f = Flags(db)
    assert f.off() == [] and f.is_on("21-what-i-keep")
    f.set("21-what-i-keep", False)
    assert not f.is_on("21-what-i-keep") and f.off() == ["21-what-i-keep"]
    f.set("21-what-i-keep", False)  # idempotent
    assert f.off() == ["21-what-i-keep"]
    f.set("21-what-i-keep", True)
    assert f.is_on("21-what-i-keep")


def test_only_real_switches_can_go_off(db) -> None:  # type: ignore[no-untyped-def]
    f = Flags(db)
    for not_a_switch in ("21-accessibility-pass", "23-feature-flags", "unlock-gate", ""):
        with pytest.raises(ValueError):
            f.set(not_a_switch, False)


def test_bad_stored_value_means_all_on(db) -> None:  # type: ignore[no-untyped-def]
    db.set_setting(KEY, "{not json")
    assert Flags(db).off() == []
    db.set_setting(KEY, '{"a": 1}')
    assert Flags(db).off() == []


def test_blocks_only_its_own_routes(db) -> None:  # type: ignore[no-untyped-def]
    f = Flags(db)
    assert f.blocks("/api/keep") == ""
    f.set("21-what-i-keep", False)
    assert f.blocks("/api/keep") == "21-what-i-keep"
    assert f.blocks("/api/keep/memories/delete") == "21-what-i-keep"
    assert f.blocks("/api/keeper") == "" and f.blocks("/api/memories") == ""


def test_every_switch_says_what_off_does() -> None:
    for k, v in SWITCHES.items():
        assert v["label"] and v["off"], k
        assert not any(word in v["off"].lower() for word in ("unlock", "disarm", "open the garage"))


async def test_api_switch_off_gates_keep_and_back_on(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        page = await (await client.get("/api/flags")).json()
        assert page["off"] == sorted(OFF_IN_FRESH_STORE) and {s["id"] for s in page["switches"]} == set(SWITCHES)
        assert (await client.get("/api/keep")).status == 200
        resp = await client.post("/api/flags", json={"id": "21-what-i-keep", "on": False})
        assert resp.status == 200
        assert (await client.get("/api/keep")).status == 404
        assert (await client.post("/api/keep/memories/delete", json={})).status == 404
        assert (await client.get("/api/settings")).status == 200  # other features untouched
        await client.post("/api/flags", json={"id": "21-what-i-keep", "on": True})
        assert (await client.get("/api/keep")).status == 200
        assert (await client.post("/api/flags", json={"id": "made-up", "on": False})).status == 400
    finally:
        await client.close()
        await basil.stop()


def test_radar_off_in_fresh_store_only(db) -> None:  # type: ignore[no-untyped-def]
    from basil.flags import seed_fresh_store

    seed_fresh_store(db)
    assert not Flags(db).is_on("23-local-events-radar")
    Flags(db).set("23-local-events-radar", True)
    seed_fresh_store(db)  # store now has settings: its choice stays
    assert Flags(db).is_on("23-local-events-radar")


def test_radar_setting_kept_in_existing_store(db) -> None:  # type: ignore[no-untyped-def]
    from basil.flags import seed_fresh_store

    db.set_setting("something.else", "1")
    seed_fresh_store(db)
    assert Flags(db).is_on("23-local-events-radar")


def test_every_network_poller_starts_off_in_a_fresh_store_and_is_a_real_switch(db) -> None:  # type: ignore[no-untyped-def]
    from basil.flags import seed_fresh_store

    seed_fresh_store(db)
    for flag in ("23-local-events-radar", "23-news-radar", "23-price-watch", "23-program-radar", "23-connectivity-probe"):
        assert flag in SWITCHES and not Flags(db).is_on(flag)
    Flags(db).set("23-price-watch", True)  # turning one on later sticks
    assert Flags(db).is_on("23-price-watch") and not Flags(db).is_on("23-news-radar")


def test_existing_store_keeps_pollers_on(db) -> None:  # type: ignore[no-untyped-def]
    from basil.flags import seed_fresh_store

    db.set_setting("anything", "1")
    seed_fresh_store(db)
    for flag in OFF_IN_FRESH_STORE:
        assert Flags(db).is_on(flag)


async def test_fresh_app_starts_no_pollers(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=True, mcp_config={})
    await basil.start()
    try:
        assert basil.pricewatch._task is None and basil.programradar._task is None and basil.netwatch._task is None
    finally:
        await basil.stop()


OPTIONAL_INTEGRATIONS = ("23-google-workspace", "23-spotify", "23-phone-link", "23-bluetooth-presence", "23-house-automations")


def test_personal_integrations_are_optional_and_off_in_a_fresh_store(db) -> None:  # type: ignore[no-untyped-def]
    from basil.flags import seed_fresh_store

    seed_fresh_store(db)
    for flag in OPTIONAL_INTEGRATIONS:
        assert flag in SWITCHES and "optional" in SWITCHES[flag]["label"] and not Flags(db).is_on(flag)


async def test_switched_off_integrations_make_no_outbound_call(db) -> None:  # type: ignore[no-untyped-def]
    import pytest

    from basil.bluetooth import Bluetooth
    from basil.hal.offline import HouseOffline
    from basil.hal.homeassistant import HomeAssistantHome
    from basil.integrations.google import GoogleWorkspace
    from basil.integrations.spotify import Spotify, SpotifyError
    from basil.telephony import PhoneLinkDriver

    calls: list[str] = []

    async def http(*a):  # type: ignore[no-untyped-def]
        calls.append("spotify")
        return 200, {}

    sp = Spotify(db, http=http)
    sp.enabled = lambda: False
    with pytest.raises(SpotifyError):
        await sp._api("GET", "/me/player")
    g = GoogleWorkspace("none.json", "none-token.json", service_factory=lambda *a: calls.append("google"))
    g.enabled = lambda: False
    with pytest.raises(ConnectionError):
        await g._call(lambda: calls.append("google"))
    ha = HomeAssistantHome(None, "http://127.0.0.1:1", "t", {})
    ha.enabled = lambda: False
    with pytest.raises(HouseOffline):
        await ha.call_service("light", "turn_on", {})
    with pytest.raises(HouseOffline):
        await ha._get("/api/states")
    ran: list[str] = []
    d = PhoneLinkDriver(runner=lambda *a: ran.append("ps") or (0, ""))
    d.enabled = lambda: False
    assert (await d.ui("call", 5, number="5550100"))["ok"] is False and not d.linked()
    bt = Bluetooth(runner=lambda s: ran.append("bt"), platform="win32")
    bt.enabled = lambda: False
    await bt.scan()
    assert calls == [] and ran == []
