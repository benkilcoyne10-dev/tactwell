"""Basil stations: the loudest station answers, the others stay quiet, announcements follow the user."""
from __future__ import annotations

import asyncio
import io
import math
import struct
import wave

from basil.voice.stations import ACTIVE_S, StationArbiter, clean_name, wake_snr, wav_level


def _wav(amp: float, seconds: float = 0.5) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        n = int(16000 * seconds)
        w.writeframes(struct.pack(f"<{n}h", *(int(amp * 32767 * math.sin(i / 8)) for i in range(n))))
    return buf.getvalue()


class _Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def test_clean_name_only_takes_short_safe_names() -> None:
    assert clean_name("Upstairs") == "upstairs"
    assert clean_name("main-floor_2") == "main-floor_2"
    assert clean_name("") == "" and clean_name(None) == ""
    assert clean_name("../etc") == "" and clean_name("x" * 40) == "" and clean_name("<script>") == ""


def test_wav_level_measures_loudness() -> None:
    loud, quiet = wav_level(_wav(0.5)), wav_level(_wav(0.05))
    assert loud > quiet > 0
    assert abs(loud - 0.5 / math.sqrt(2)) < 0.02
    assert wav_level(b"not a wav") == 0.0 and wav_level(b"") == 0.0


async def test_loudest_station_in_the_window_wins() -> None:
    arb = StationArbiter(window_s=0.05)
    a, b = await asyncio.gather(arb.claim("downstairs", 0.02), arb.claim("upstairs", 0.2))
    assert (a, b) == (False, True)


async def test_a_lone_station_always_wins_and_ties_go_to_the_first() -> None:
    arb = StationArbiter(window_s=0.01)
    assert await arb.claim("upstairs", 0.0)
    a, b = await asyncio.gather(arb.claim("one", 0.1), arb.claim("two", 0.1))
    assert (a, b) == (True, False)


async def test_separate_utterances_get_separate_rounds() -> None:
    mono = _Clock()
    slept: list[float] = []

    async def sleep(s: float) -> None:
        slept.append(s)

    arb = StationArbiter(window_s=0.6, time_fn=mono, sleep=sleep)
    assert await arb.claim("upstairs", 0.5)
    mono.t += 5  # a new sentence much later, quieter, at another station: still answered
    assert await arb.claim("downstairs", 0.01)
    assert len(slept) == 2 and all(abs(s - 0.6) < 1e-6 for s in slept)


def test_the_station_that_heard_the_wake_louder_answers() -> None:
    """The PC's desk mic heard the user at the tablet and answered him in the office ("mics still cant tell the
    difference between who im talking to"). Each station says how loud "hey basil" was at its mic the moment it heard
    it; when its words are ready, the quieter one stands down."""
    mono = _Clock()
    arb = StationArbiter(time_fn=mono)
    assert arb.louder("tablet") == ""  # never woke: nothing to compare
    arb.woke("tablet", 0.08)
    mono.t += 0.4
    arb.woke("pc", 0.02)
    assert arb.louder("pc") == "tablet" and arb.louder("tablet") == ""
    mono.t += 0.3
    arb.woke("pc", 0.03)  # the same phrase reported again: still the quieter one
    assert arb.louder("pc") == "tablet"
    mono.t += 11  # a new "hey basil" much later, heard only by the PC: nobody to stand down for
    arb.woke("pc", 0.01)
    assert arb.louder("pc") == ""
    faint = StationArbiter(time_fn=mono)  # the PC heard it too faintly to report a wake of its own
    faint.woke("tablet", 0.05)
    mono.t += 4  # its words are ready a few seconds later
    assert faint.louder("pc") == "tablet"
    mono.t += 11
    assert faint.louder("pc") == ""  # long after: that wake was another question


def test_the_station_that_heard_the_wake_more_clearly_answers_not_the_louder_one() -> None:
    """Dec 7 research (round 3): raw loudness favours a hotter mic, or one beside the TV. With both stations sending
    their room's background, the one whose "hey basil" stood further above it answers."""
    mono = _Clock()
    arb = StationArbiter(time_fn=mono)
    arb.woke("tablet", 0.06, 0.03)  # louder at the mic, but only 6 dB over the TV beside it
    mono.t += 0.3
    arb.woke("pc", 0.03, 0.002)  # quieter at the mic, 24 dB over a quiet office: the user is there
    assert arb.louder("tablet") == "pc" and arb.louder("pc") == ""
    assert round(wake_snr(0.03, 0.002)) == 24 and round(wake_snr(0.06, 0.03)) == 6
    mono.t += 0.2
    arb.woke("pc", 0.025, 0.004)  # the same phrase again: the quietest room it heard still counts
    assert arb.louder("tablet") == "pc"


def test_digital_silence_and_older_stations_still_compare() -> None:
    mono = _Clock()
    arb = StationArbiter(time_fn=mono)
    arb.woke("pc", 0.02, 0.0)  # a USB mic's pure silence: counted as a -60 dB room, not an infinitely clear wake
    arb.woke("tablet", 0.2, 0.004)
    assert arb.louder("pc") == "tablet"  # 34 dB over its room beats 26 dB
    old = StationArbiter(time_fn=mono)
    old.woke("tablet", 0.08)  # an app that doesn't send its background: loudness, as before
    old.woke("pc", 0.02, 0.001)
    assert old.louder("pc") == "tablet"


def test_a_long_question_keeps_the_two_stations_paired() -> None:
    """The PC repeats its wake on every chunk of a long question; the tablet reports once."""
    mono = _Clock()
    arb = StationArbiter(time_fn=mono)
    arb.woke("tablet", 0.08)
    for _ in range(28):  # 14 s of repeats, half a second apart
        arb.woke("pc", 0.02)
        mono.t += 0.5
    assert arb.louder("pc") == "tablet" and arb.louder("tablet") == ""  # exactly one answers
    mono.t += 60.0  # long after both: nothing left to compare
    assert arb.louder("pc") == "" and arb.louder("tablet") == ""


def test_a_long_question_with_one_report_each_still_gets_one_answer() -> None:
    mono = _Clock()
    arb = StationArbiter(time_fn=mono)
    arb.woke("tablet", 0.08)
    arb.woke("pc", 0.02)
    mono.t += 16.0  # 12 s of question, then the upload
    assert arb.louder("pc") == "tablet" and arb.louder("tablet") == ""


def test_announcements_follow_where_owner_was_heard() -> None:
    wall = _Clock()
    arb = StationArbiter(wall_fn=wall)
    assert arb.active() == ""  # nobody heard yet: every station plays
    arb.heard("upstairs")
    arb.seen("downstairs")
    assert arb.active() == "upstairs"
    st = arb.status()
    assert [s["name"] for s in st["stations"]] == ["downstairs", "upstairs"]
    assert all(s["online"] for s in st["stations"])
    wall.t += ACTIVE_S + 1
    assert arb.active() == ""  # stale: back to every station
    assert not any(s["online"] for s in arb.status()["stations"])


def test_an_offline_station_is_not_the_only_one_that_speaks() -> None:
    wall = _Clock()
    arb = StationArbiter(wall_fn=wall)
    arb.heard("upstairs")
    wall.t += 9 * 60
    assert arb.active() == "upstairs"  # one missed 4-minute check-in is normal
    wall.t += 2 * 60
    assert arb.active() == ""  # gone quiet: every station plays
    arb.seen("upstairs")
    assert arb.active() == "upstairs"


async def test_voice_api_answers_on_one_station_only(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    class FakeSTT:
        name = "fake"

        async def transcribe(self, audio: bytes) -> str:
            return "Basil, what time is it"

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    basil.voice.stt = FakeSTT()
    basil.stations.window_s = 0.05
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        async def post(station: str, amp: float):  # type: ignore[no-untyped-def]
            r = await client.post(f"/api/voice?station={station}&wake=1&client=zz-test-{station}", data=_wav(amp),
                                  headers={"Content-Type": "audio/wav"})
            assert r.status == 200
            return await r.json()

        up, down = await asyncio.gather(post("upstairs", 0.4), post("downstairs", 0.05))
        assert down["handled_by"] == "other_station" and down["reply"] == ""
        assert up["handled_by"] != "other_station" and up["heard"]
        st = await (await client.get("/api/stations?station=kitchen")).json()
        assert st["active"] == "upstairs"
        assert {s["name"] for s in st["stations"]} == {"upstairs", "downstairs", "kitchen"}
        # push-to-talk from a station (no wake) is never arbitrated away
        r = await client.post("/api/voice?station=downstairs&client=zz-test", data=_wav(0.01),
                              headers={"Content-Type": "audio/wav"})
        assert (await r.json())["handled_by"] != "other_station"
    finally:
        await client.close()
        await basil.stop()
