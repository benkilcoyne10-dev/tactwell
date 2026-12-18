"""Wall tablet health: heartbeats with battery, Systems rows, and one word per incident (low battery, offline)."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from basil.clock import Clock
from basil.nagfilter import strip_nags
from basil.voice.station_health import StationHealth
from tests.conftest import CHICAGO


class Notifier:
    def __init__(self):
        self.said = []

    async def notify(self, kind, text, **kw):
        self.said.append((kind, text))


def make(db, h=14, m=0):
    c = Clock("America/Chicago")
    c.freeze(datetime(2026, 12, 2, h, m, tzinfo=CHICAGO))
    return StationHealth(db, c, Notifier()), c


def later(c, minutes):
    c.freeze(c.now() + timedelta(minutes=minutes))


def test_heartbeat_validates_and_lists(db):
    sh, _ = make(db)
    with pytest.raises(ValueError):
        sh.heartbeat("../etc", 0.5, True)
    out = sh.heartbeat("Upstairs", 0.8312, True)
    assert out["station"] == "upstairs" and out["battery"] == 0.83 and out["charging"] is True
    sh.heartbeat("kitchen", "lots", "yes")  # junk battery fields are dropped, the check-in still counts
    [kitchen, up] = sh.stations()
    assert kitchen["battery"] is None and kitchen["charging"] is None and kitchen["online"]
    assert sh.systems_lines()[1] == {"name": "Station · upstairs", "ok": True, "detail": "83% · charging · just now"}


async def test_low_battery_said_once_until_it_charges(db):
    sh, c = make(db)
    sh.heartbeat("upstairs", 0.14, False)
    assert await sh.tick() == ["The upstairs tablet is at 14% and not charging."]
    assert sh.notifier.said == [("station", "The upstairs tablet is at 14% and not charging.")]
    later(c, 5)
    sh.heartbeat("upstairs", 0.12, False)
    assert await sh.tick() == []  # once per incident
    assert sh.systems_lines()[0]["ok"] is False
    sh.heartbeat("upstairs", 0.13, True)
    assert await sh.tick() == []
    sh.heartbeat("upstairs", 0.11, False)  # unplugged again: a new incident
    assert len(await sh.tick()) == 1


async def test_offline_only_during_waking_hours(db):
    sh, c = make(db, 13, 0)
    sh.heartbeat("kitchen", 0.9, True)
    later(c, 29)
    assert await sh.tick() == []
    later(c, 2)
    assert await sh.tick() == ["The kitchen tablet hasn't checked in since 1:00 PM."]
    assert sh.systems_lines()[0]["error"] == "hasn't checked in for 30+ minutes"
    night, nc = make(db, 22, 10)  # quiet hours: a tablet asleep overnight isn't news
    night.heartbeat("hall", 0.9, True)
    later(nc, 60)
    assert [t for t in await night.tick() if "hall" in t] == []


async def test_back_online_clears_and_week_old_drops(db):
    sh, c = make(db, 13, 0)
    sh.heartbeat("kitchen", 0.9, True)
    later(c, 40)
    assert len(await sh.tick()) == 1
    sh.heartbeat("kitchen", 0.9, True)
    assert await sh.tick() == []
    later(c, 40)
    assert len(await sh.tick()) == 1  # offline again later: said again
    later(c, 8 * 24 * 60)
    assert sh.stations() == []


async def test_lines_carry_facts_not_nags(db):
    sh, _ = make(db)
    sh.heartbeat("upstairs", 0.05, False)
    [text] = await sh.tick()
    assert strip_nags(text, "station") == text


def test_the_station_apps_facts_reach_systems_and_junk_does_not(db):
    sh, _ = make(db)
    sh.heartbeat("tablet", 0.9, True, {"app": "1.23", "temp_c": 31.4, "network": "Wi-Fi", "mic": "x" * 500})
    [t] = sh.stations()
    assert t["app"] == "1.23" and t["temp_c"] == 31 and len(t["mic"]) == 60
    detail = sh.systems_lines()[0]["detail"]
    assert "app 1.23" in detail and "31\u00b0C" in detail and "Wi-Fi" in detail
    for n, junk in enumerate(("text", [1], {"app": 7, "temp_c": True, "network": " "}, {"temp_c": 4000})):
        out = sh.heartbeat(f"junk{n}", 0.9, True, junk)
        assert not {"app", "temp_c", "network", "mic"} & set(out)


def test_the_page_and_the_app_do_not_wipe_each_other(db):
    sh, _ = make(db)
    sh.heartbeat("tablet", 0.6, False)
    sh.heartbeat("tablet", device={"app": "1.23", "mic": "listening"})
    sh.heartbeat("tablet", 0.55, False)
    [t] = sh.stations()
    assert t["battery"] == 0.55 and t["charging"] is False and t["app"] == "1.23"
    sh.heartbeat("tablet", device={"app": "1.24"})
    [t] = sh.stations()
    assert t["battery"] == 0.55 and t["app"] == "1.24" and "mic" not in t



async def test_no_offline_word_right_after_a_start_or_a_sleep(db):
    sh, c = make(db, 13, 0)
    sh.heartbeat("tablet", 0.9, True)
    later(c, 120)  # Basil was off
    sh.beat(300)
    assert await sh.tick() == []
    later(c, 5)
    sh.beat(300)
    assert await sh.tick() == []
    later(c, 5)
    sh.beat(300)
    assert await sh.tick() == ["The tablet hasn't checked in since 1:00 PM."]
    sh.heartbeat("tablet", 0.9, True)
    later(c, 60)  # the PC slept
    sh.beat(300)
    assert await sh.tick() == []
