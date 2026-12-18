"""Dec 14: "get spotify on edifer, basil couldnt. every am after his announcment he should start that morning mix on
edifer". The Edifier is made Windows' default for sound and music (never for calls), Basil says where Spotify really
plays, and the Morning Mix starts after the scheduled briefing. No sound here: Windows and Spotify are fakes."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from basil import audioroute
from basil.integrations.spotify import Spotify
from basil.wasapi import Endpoint
from tests.support_bluetooth import SCAN, make
from tests.test_spotify import PC, PIXEL, FakeHttp, connect

EDIFIER, LG, EMEET = "Speakers (EDIFIER D12)", "LG ULTRAGEAR+ (HD Audio Driver for Display Audio)", "Speakers (EMEET OfficeCore Luna)"
MIX = "spotify:playlist:37i9dQZF1EIdNK9vIbNBMb"


class Windows:
    """Windows' speakers and sound sessions. Spotify (pid 7) plays through whatever the default is, as it does."""

    def __init__(self, default: str = LG, names: tuple[str, ...] = (LG, EDIFIER, EMEET), follows: bool = True,
                 refuses: bool = False) -> None:
        self.default, self.names, self.follows, self.refuses = default, names, follows, refuses
        self.spotify_on = default
        self.set_calls: list[str] = []

    def endpoints(self) -> list[Endpoint]:
        return [Endpoint(id=f"id:{n}", name=n, flow="render", default=n == self.default) for n in self.names]

    def set_default(self, endpoint_id: str) -> None:
        self.set_calls.append(endpoint_id)
        if self.refuses:
            raise OSError("0x80070057")
        self.default = endpoint_id[3:]
        if self.follows:
            self.spotify_on = self.default

    def sessions(self) -> list[dict[str, Any]]:
        return [{"endpoint": n, "pid": 7, "active": n == self.spotify_on} for n in self.names] + [
            {"endpoint": self.default, "pid": 9, "active": True}]  # chrome, playing something too

    def process_name(self, pid: int) -> str:
        return {7: "spotify.exe", 9: "chrome.exe"}.get(pid, "")


def nap(_: float) -> None:
    return None


# ------------------------------------------------------------------ Windows' default speaker, and where Spotify plays
def test_the_edifier_becomes_the_default_and_spotify_is_seen_on_it() -> None:
    win = Windows(default=LG)
    got = audioroute.ensure("EDIFIER D12", io=win, sleep=nap)
    assert win.set_calls == [f"id:{EDIFIER}"]
    assert got == {"speaker": EDIFIER, "was_default": False, "set": True, "playing_on": [EDIFIER], "error": ""}


def test_an_edifier_that_is_already_the_default_is_left_alone() -> None:
    win = Windows(default=EDIFIER)
    got = audioroute.ensure("EDIFIER D12", io=win, sleep=nap)
    assert win.set_calls == [] and got["was_default"] and not got["set"] and got["playing_on"] == [EDIFIER]


def test_spotify_still_on_the_monitor_is_reported_as_the_monitor() -> None:
    win = Windows(default=LG, follows=False)  # the default moved, Spotify's stream didn't
    got = audioroute.ensure("EDIFIER D12", io=win, sleep=nap, wait_s=1.0)
    assert got["set"] and got["playing_on"] == [LG]
    refused = audioroute.ensure("EDIFIER D12", io=Windows(default=LG, refuses=True), sleep=nap, wait_s=1.0)
    assert not refused["set"] and "refused" in refused["error"] and refused["playing_on"] == [LG]


def test_no_edifier_means_nothing_is_set() -> None:
    win = Windows(default=LG, names=(LG, EMEET))
    got = audioroute.ensure("EDIFIER D12", io=win, sleep=nap, wait_s=1.0)
    assert win.set_calls == [] and got["error"] == "not connected" and got["speaker"] == ""


def test_only_sound_and_music_are_set_never_the_calls_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Role 2 (communications) is Basil's EMEET: the real call into Windows never names it."""
    asked: list[tuple[int, str, int]] = []

    class Policy:
        def call(self, slot: int, argtypes: Any, endpoint_id: str, role: int, what: str = "") -> None:
            asked.append((slot, endpoint_id, role))

        def release(self) -> None:
            return None

    monkeypatch.setattr(audioroute, "_policy", lambda: Policy())
    audioroute.set_default("id:edifier")
    assert asked == [(13, "id:edifier", 0), (13, "id:edifier", 1)] and audioroute.ROLES == (0, 1)


async def test_a_reading_that_fails_is_an_error_never_a_guess() -> None:
    async def broken(argv: list[str], timeout: float) -> bytes:
        raise OSError("no python")

    async def fine(argv: list[str], timeout: float) -> bytes:
        assert argv[1:] == ["-m", "basil.audioroute", "EDIFIER D12", "spotify"]
        return b'noise\n{"speaker": "x", "was_default": true, "set": false, "playing_on": ["x"], "error": ""}\n'

    assert (await audioroute.route("EDIFIER D12", run=broken))["error"].startswith("couldn't read")
    assert (await audioroute.route("EDIFIER D12", run=fine))["playing_on"] == ["x"]


# ------------------------------------------------------------------ the Bluetooth side: which speaker is for music
async def test_the_music_speaker_is_the_edifier_whatever_windows_plays_through() -> None:
    d12 = {"name": "EDIFIER D12", "mac": "EE", "le": False, "connected": True, "battery": None, "cod": 0x240404, "last": None}
    g321 = {**d12, "name": "G321 Gaming Headset", "mac": "GG"}
    luna = {**d12, "name": "EMEET OfficeCore Luna", "mac": "LL"}
    bt = make({**SCAN, "devices": SCAN["devices"] + [g321, luna, d12], "default_out": LG})
    await bt.scan()
    assert bt.speaker() is None  # Windows plays through the monitor...
    assert bt.music_speaker()["name"] == "EDIFIER D12"  # ...and the Edifier is still where music belongs
    gone = make({**SCAN, "devices": SCAN["devices"] + [g321, luna, {**d12, "connected": False}]})
    await gone.scan()
    assert gone.music_speaker() is None  # never the headset, never the EMEET


# ------------------------------------------------------------------ what Basil says
@pytest.fixture
def sp(db):  # type: ignore[no-untyped-def]
    http = FakeHttp()
    s = Spotify(db, http=http)
    s.open_desktop = None  # never the real Spotify app from a test
    s.http = http  # type: ignore[attr-defined]
    s.music_speaker_fn = lambda: {"name": "EDIFIER D12"}  # on the PC's Bluetooth; Windows plays through the monitor
    s.routed = []  # type: ignore[attr-defined]
    return s


def routes(sp: Spotify, **got: Any):  # type: ignore[no-untyped-def]
    async def route(speaker: str) -> dict[str, Any]:
        sp.routed.append(speaker)  # type: ignore[attr-defined]
        return {"speaker": EDIFIER, "was_default": False, "set": True, "playing_on": [EDIFIER], "error": "", **got}

    sp.route_fn = route


async def test_on_the_edifier_is_said_once_windows_confirms_it(sp) -> None:  # type: ignore[no-untyped-def]
    await connect(sp)
    routes(sp)
    assert await sp.play("my lifting playlist", "the edifer") == "Playing your Lifting playlist on the Edifier."
    put = [c for c in sp.http.calls if c[1].endswith("/me/player/play")][-1]
    assert put[2] == {"device_id": "dev-pc"} and sp.routed == ["EDIFIER D12"]  # this PC, not the sleeping phone
    assert await sp.transfer("the speaker") == "Moved the music to the Edifier."


async def test_the_monitor_is_named_when_thats_where_it_plays(sp) -> None:  # type: ignore[no-untyped-def]
    await connect(sp)
    routes(sp, set=False, playing_on=[LG], error="Windows refused the default: 0x80070057")
    said = await sp.play("my lifting playlist", "the edifier")
    assert said == ("Playing your Lifting playlist on this PC. But Windows is sending it to LG ULTRAGEAR+, "
                    "not the Edifier, and wouldn't switch.")
    routes(sp, playing_on=[])
    assert await sp.transfer("the edifier") == ("Moved the music to this PC. I couldn't confirm the sound is coming "
                                                "out of the Edifier.")


async def test_music_he_didnt_ask_onto_the_edifier_changes_no_default(sp) -> None:  # type: ignore[no-untyped-def]
    await connect(sp)
    routes(sp)
    await sp.play("eminem", "my phone")
    await sp.play("eminem", "this pc")
    await sp.play("eminem")
    assert sp.routed == []  # his headset, his game: Windows' default is only touched for "on the Edifier"
    sp.music_speaker_fn = lambda: None  # the Edifier is back on the phone
    assert (await sp.play("music", "the edifier")).endswith("on Pixel 10.") and sp.routed == []


# ------------------------------------------------------------------ the Morning Mix
async def test_the_morning_mix_starts_on_the_edifier(sp) -> None:  # type: ignore[no-untyped-def]
    await connect(sp)
    routes(sp)
    sp.db.set_setting("spotify.aliases", json.dumps({"Morning Mix": MIX}))
    said = await sp.morning_mix()
    put = [c for c in sp.http.calls if c[1].endswith("/me/player/play")][-1]
    assert put[2] == {"device_id": "dev-pc"} and put[4]["context_uri"] == MIX
    assert said.startswith("Playing") and said.endswith("on the Edifier.")


async def test_the_morning_mix_never_plays_over_his_music(sp) -> None:  # type: ignore[no-untyped-def]
    await connect(sp)
    routes(sp)
    sp.http.player = {"is_playing": True, "device": {**PIXEL, "is_active": True}}  # the Pixel, in the truck
    assert await sp.morning_mix() == ""
    assert not [c for c in sp.http.calls if c[0] == "PUT"] and sp.routed == []


async def test_no_morning_mix_without_the_edifier_or_spotify(sp, db) -> None:  # type: ignore[no-untyped-def]
    routes(sp)
    assert await sp.morning_mix() == ""  # Spotify isn't connected
    await connect(sp)
    sp.music_speaker_fn = lambda: None  # the Edifier isn't on this PC: nothing waits for his phone
    assert await sp.morning_mix() == ""
    assert not [c for c in sp.http.calls if c[0] == "PUT"]
    assert PC["type"] == "Computer"


# ------------------------------------------------------------------ after the briefing, by the app
CHI = ZoneInfo("America/Chicago")


@pytest.fixture
def home(settings, fake_client):  # type: ignore[no-untyped-def]
    from basil.app import BasilApp

    app = BasilApp(settings, client=fake_client, background=False)
    app.clock.freeze(datetime(2026, 12, 15, 9, 0, 30, tzinfo=CHI))
    app.started: list[str] = []  # type: ignore[misc]
    app.naps: list[float] = []  # type: ignore[misc]

    async def mix() -> str:
        app.started.append("mix")
        return "Playing Morning Mix on the Edifier."

    async def sleep(seconds: float) -> None:
        app.naps.append(seconds)

    app.spotify.morning_mix = mix  # type: ignore[method-assign]
    app.nap = sleep
    yield app
    app.db.close()


async def test_the_mix_waits_for_basil_to_finish_talking(home) -> None:  # type: ignore[no-untyped-def]
    await home._morning_mix("one two three four five six seven eight nine ten eleven twelve thirteen", sleep=home.nap)
    assert home.started == ["mix"] and home.naps == [6.0]  # 13 words at 2.6 a second, and a breath


async def test_the_settings_switch_turns_it_off(home) -> None:  # type: ignore[no-untyped-def]
    assert home.switchboard.values()["morning_mix"] == "on"  # on unless he says otherwise
    home.switchboard.set("morning_mix", "off")
    await home._morning_mix("good morning", sleep=home.nap)
    assert home.started == [] and home.naps == []
    home.switchboard.set("morning_mix", "on")
    await home._morning_mix("good morning", sleep=home.nap)
    assert home.started == ["mix"]


async def test_no_music_in_quiet_hours(home) -> None:  # type: ignore[no-untyped-def]
    home.switchboard.set("quiet_hours", {"start": "21:00", "end": "07:30"})
    home.clock.freeze(datetime(2026, 12, 15, 6, 0, 30, tzinfo=CHI))  # a briefing moved to 6:00
    await home._morning_mix("good morning", sleep=home.nap)
    assert home.started == []
    home.clock.freeze(datetime(2026, 12, 15, 7, 30, 30, tzinfo=CHI))
    await home._morning_mix("good morning", sleep=home.nap)
    assert home.started == ["mix"]


async def test_only_the_scheduled_spoken_briefing_starts_it(home) -> None:  # type: ignore[no-untyped-def]
    after: list[str] = []
    home.briefing.after_spoken = after.append

    async def speak(text: str, room: Any = None) -> None:
        return None

    home.briefing.speak = speak
    await home.briefing.run(speak=True)  # he asked for it: no music on top
    await home.briefing.run(speak=False, scheduled=True)  # not spoken
    assert after == []
    await home.briefing.run(speak=True, scheduled=True)  # 7:30 on its own
    assert len(after) == 1 and after[0]
