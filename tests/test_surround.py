"""Surround sound: the speaker plan, the relay's timing on simulated speakers (their own clocks, Windows' processing,
silence, drift), the inaudible calibration, the passive desk speaker measurement, and the switch inside Basil.

Nothing here opens a real sound device: speakers, loopbacks, the mic and the relay process are all fakes."""
from __future__ import annotations

import asyncio
import ctypes
import json
import time
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from basil import surround as sur
from basil import surround_relay as rel
from basil import wasapi
from basil.systems import systems_check

RATE = 48000

# ------------------------------------------------------------------------------------------------ the speaker plan
REAL = [{"id": "e1", "name": "Speakers (desk speaker D12)"}, {"id": "m1", "name": "Speakers (desk mic OfficeCore Luna)"},
        {"id": "s1", "name": "Speakers (Senary Audio)"}, {"id": "l1", "name": "LG ULTRAGEAR+ (HD Audio Driver for Display Audio)"},
        {"id": "v1", "name": "Speakers (Steam Streaming Speakers)"}, {"id": "h1", "name": "Headphones (WH-1000XM5)"}]


def test_each_of_owners_speakers_is_known() -> None:
    assert sur.classify("Speakers (desk speaker D12)") == ("desk speaker", "bluetooth")
    assert sur.classify("Speakers (desk mic OfficeCore Luna)") == ("desk mic", "usb")
    assert sur.classify("Speakers (Senary Audio)") == ("laptop", "internal")
    assert sur.classify("LG ULTRAGEAR+ (HD Audio Driver for Display Audio)") == ("monitor", "display")
    assert sur.classify("Speakers (Steam Streaming Speakers)")[1] == "virtual"
    assert sur.classify("Headphones (WH-1000XM5)")[1] == "headset"
    assert sur.classify("Speakers (Mystery Box 3000)") == ("mystery-box-3000", "other")


def test_the_plan_leaves_out_the_desk_speaker_and_anything_it_shouldnt_play_on() -> None:
    plan = {p["key"]: p for p in sur.plan_outputs(REAL, {"source": "desk speaker"})}
    assert "desk speaker" not in plan  # the source itself plays as it always did
    # the speakerphone is this PC's conversation speaker (replies, the wake tone, calls): out unless the user adds it
    assert {k for k, p in plan.items() if p["enabled"]} == {"laptop", "monitor"}
    assert not plan["wh-1000xm5"]["enabled"] and not plan["steam-streaming-speakers"]["enabled"]
    assert plan["desk mic"]["gain_db"] == -6.0 and plan["monitor"]["hw_ms"] == 25.0
    added = {p["key"]: p for p in sur.plan_outputs(REAL, {"tune": {"desk mic": {"enabled": True}}})}
    assert added["desk mic"]["enabled"]


def test_owners_trims_and_the_last_calibration_win_over_the_defaults() -> None:
    cfg = {"source": "desk speaker", "tune": {"desk mic": {"gain_db": -10, "delay_ms": 12}, "monitor": {"enabled": False},
                                         "wh-1000xm5": {"enabled": True}}, "engine": {"laptop": 44.0}}
    plan = {p["key"]: p for p in sur.plan_outputs(REAL, cfg)}
    assert (plan["desk mic"]["gain_db"], plan["desk mic"]["delay_ms"]) == (-10.0, 12.0)
    assert not plan["monitor"]["enabled"] and plan["wh-1000xm5"]["enabled"]
    assert plan["laptop"]["engine_ms"] == 44.0


# this PC at 15:10, in Windows' own order: the desk mic on USB *and* Bluetooth at once
DESK_NOW = [{"id": "l1", "name": "LG ULTRAGEAR+ (HD Audio Driver for Display Audio)", "bus": "HDAUDIO",
              "device": "HD Audio Driver for Display Audio"},
             {"id": "b1", "name": "Headphones (2- desk mic OfficeCore Luna)", "bus": "BTHENUM",
              "device": "2- desk mic OfficeCore Luna"},
             {"id": "s1", "name": "Speakers (Senary Audio)", "bus": "INTELAUDIO", "device": "Senary Audio"},
             {"id": "m1", "name": "Speakers (desk mic OfficeCore Luna)", "bus": "USB", "device": "desk mic OfficeCore Luna"},
             {"id": "e1", "name": "Speakers (desk speaker D12)", "bus": "INTELAUDIO", "device": "desk speaker D12"}]


def test_how_a_speaker_is_connected_wins_over_its_name() -> None:
    assert sur.classify("Headphones (2- desk mic OfficeCore Luna)", "BTHENUM") == ("desk mic-bt", "bluetooth")
    assert sur.classify("Speakers (desk mic OfficeCore Luna)", "USB") == ("desk mic", "usb")
    assert sur.classify("Speakers (JBL Flip 6)", "BTHENUM") == ("jbl-flip-6", "bluetooth")


def test_the_desk_mic_means_the_usb_one_and_its_bluetooth_twin_never_plays() -> None:
    cfg = {"tune": {"desk mic": {"enabled": True}, "desk mic-bt": {"enabled": True}}, "source_lag_ms": 340.0}
    plan = {p["key"]: p for p in sur.plan_outputs(DESK_NOW, cfg)}
    assert plan["desk mic"]["id"] == "m1" and plan["desk mic"]["enabled"]  # "add the speakerphone": the one on the USB cable
    bt = plan["desk mic-bt"]
    assert bt["id"] == "b1" and bt["twin"] and not bt["enabled"]  # the same speaker again, never doubled
    assert plan == {p["key"]: p for p in sur.plan_outputs(list(reversed(DESK_NOW)), cfg)}  # Windows' order can't matter


def test_a_bluetooth_speaker_is_timed_and_buffered_like_bluetooth() -> None:
    only_bt = [ep for ep in DESK_NOW if ep["id"] != "m1"]  # the speakerphone on Bluetooth alone (as at 12:52)
    plan = {p["key"]: p for p in sur.plan_outputs(only_bt, {"tune": {"desk mic-bt": {"enabled": True}},
                                                           "source_lag_ms": 340.0})}
    bt = plan["desk mic-bt"]
    assert bt["enabled"] and not bt["twin"]  # with no cable, the user can still choose it
    assert bt["hw_ms"] == 325.0 and bt["fill_s"] == sur.BT_FILL_S  # like the main speaker's Bluetooth, and a deeper buffer
    assert plan["laptop"]["fill_s"] == 0.06 and plan["laptop"]["hw_ms"] == 2.0


def test_two_speakers_with_one_kind_get_their_own_keys() -> None:
    plan = sur.plan_outputs([{"id": "a", "name": "Speakers (desk mic OfficeCore Luna)"},
                             {"id": "b", "name": "Speakers (desk mic OfficeCore Luna) 2"}], {})
    assert sorted(p["key"] for p in plan) == ["desk mic", "desk mic-2"]


# ---------------------------------------------------------------------------------------------------- the timeline
def _noise(n: int, seed: int = 1, level: float = 0.1) -> np.ndarray:
    return (np.random.default_rng(seed).normal(0, level, n)).astype(np.float32)


def test_the_ring_gives_back_what_went_in_and_silence_around_it() -> None:
    ring = rel.Ring(RATE, seconds=1.0)
    x = _noise(4800)
    ring.write(x[:2400], qpc=0)
    ring.write(x[2400:], qpc=2400 * 1e7 / RATE)
    got = ring.read(0.0, 4800, 1.0)
    assert np.allclose(got[:, 0], x, atol=1e-6) and np.allclose(got[:, 1], x, atol=1e-6)
    assert not np.any(ring.read(4800.0, 100, 1.0))  # not written yet: silence
    assert ring.now_pos(4800 * 1e7 / RATE + 1e6) == pytest.approx(4800 + RATE / 10)  # the clock runs on


def test_a_pause_in_the_packets_becomes_silence_on_the_timeline() -> None:
    ring = rel.Ring(RATE, seconds=2.0)
    ring.write(np.ones(480, np.float32), qpc=0)
    ring.write(np.ones(480, np.float32), qpc=0.5 * 1e7)  # half a second later: nothing played in between
    assert ring.gaps == 1 and ring.end == 480 + 24000 - 480 + 480
    mid = ring.read(1000.0, 100, 1.0)
    assert not np.any(mid) and ring.read(24000.0, 10, 1.0)[0, 0] == pytest.approx(1.0)


def test_the_resampler_is_smooth_between_samples() -> None:
    ring = rel.Ring(RATE, seconds=1.0)
    t = np.arange(4800) / RATE
    ring.write(np.sin(2 * np.pi * 440 * t).astype(np.float32), qpc=0)
    got = ring.read(100.25, 1000, 1.001)[:, 0]
    want = np.sin(2 * np.pi * 440 * (100.25 + np.arange(1000) * 1.001) / RATE)
    assert np.max(np.abs(got - want)) < 1e-4  # a 440 Hz tone read 0.1% fast comes back clean


# ------------------------------------------------------------------------------------------- simulated speakers
class FakeSpeaker:
    """A speaker with its own clock (``ppm`` off), whose queue drains in real time, and Windows' processing
    (``engine_s``) between the queue and the tap that its loopback hears."""

    def __init__(self, endpoint_id: str, t0: float, engine_s: float, ppm: float = 0.0, buffer: int = 9600) -> None:
        self.endpoint_id = endpoint_id
        self.format = SimpleNamespace(rate=RATE, channels=2)
        self.q = np.zeros((0, 2), np.float32)
        self.t0, self.k, self.engine_s, self.ppm, self.buffer = t0, 0, engine_s, ppm, buffer
        self.tap: list[tuple[float, np.ndarray]] = []
        self.closed = False
        self.frozen = False
        self.swallow_s = 0.0
        self.io: Any = None

    def open(self) -> FakeSpeaker:
        return self

    def queued(self) -> int:
        if self.closed:
            raise wasapi.WasapiError(wasapi.AUDCLNT_E_DEVICE_INVALIDATED, "gone")
        return len(self.q)

    def write(self, x: np.ndarray) -> int:
        n = min(len(x), self.buffer - len(self.q))
        if n > 0:
            self.q = np.concatenate([self.q, np.asarray(x[:n], np.float32)])
        return max(0, n)

    def advance(self, t_new: float) -> None:
        rate = RATE * (1 + self.ppm * 1e-6)
        target = int((t_new - self.t0) * rate)
        n = target - self.k
        if n <= 0 or self.closed:
            return
        if self.frozen:  # open, but Windows stopped taking its sound and said nothing
            self.k = target
            return
        take = self.q[:n]
        if len(take) < n:  # ran dry: the device plays silence
            take = np.concatenate([take, np.zeros((n - len(take), 2), np.float32)])
        self.q = self.q[n:]
        if t_new - self.t0 < self.swallow_s:  # the link is still waking: what it's given is lost
            take = np.zeros_like(take)
        t_tap = self.t0 + self.k / rate + self.engine_s
        self.tap.append((t_tap, take))
        if self.io is not None:
            self.io.hear(self.endpoint_id, t_tap, take[:, 0])
        self.k = target

    def close(self) -> None:
        self.closed = True


@dataclass
class EP:
    id: str
    name: str


class FakeCapture:
    def __init__(self, io: FakeIO, name: str, loopback: bool, endpoint_id: str | None = None) -> None:
        self.io, self.name, self.loopback, self.endpoint_id = io, name, loopback, endpoint_id
        self.format = SimpleNamespace(rate=RATE, channels=2)
        self.endpoint = None
        self.closed = False
        self._seen = 0

    def open(self) -> FakeCapture:
        if not self.loopback:
            name = next((n for n in self.io.mic_names if self.name.lower() in n.lower()), None)
            if (self.io.mic is None and not self.io.paths) or name is None:
                raise LookupError(f"Windows has no mic named like {self.name!r} connected")
            self.endpoint = EP("mic", name)
            self.io.opened_mics.append(name)
            return self
        ep = next((e for e in self.io.eps
                   if (e.id == self.endpoint_id if self.endpoint_id else self.name.lower() in e.name.lower())), None)
        if ep is None:
            raise LookupError(f"Windows has no speaker named like {self.name!r} connected")
        self.endpoint = ep
        if ep.id == self.io.source_id:
            self.format = SimpleNamespace(rate=self.io.source_rate, channels=2)
        return self

    def read(self) -> list[tuple[np.ndarray, int]]:
        if not self.loopback:
            if self.io.paths:
                return self.io.mic_packets()
            got, self.io.mic_out = self.io.mic_out, []
            return got
        if self.endpoint.id == self.io.source_id:
            if self.io.source_gone:
                raise wasapi.WasapiError(wasapi.AUDCLNT_E_DEVICE_INVALIDATED, "GetNextPacketSize")
            got, self.io.source_out = self.io.source_out, []
            return got
        spk = self.io.speakers.get(self.endpoint.id)  # another speaker's loopback: what reached its tap so far
        if spk is None:
            return []
        out = [(x, int(t * 1e7)) for t, x in spk.tap[self._seen:] if t <= self.io.t]
        self._seen += len(out)
        return out

    def close(self) -> None:
        self.closed = True


class FakeVolume:
    def __init__(self, io: FakeIO, endpoint_id: str | None = None) -> None:
        self.io, self.endpoint_id = io, endpoint_id

    def read(self) -> dict[str, Any]:
        if self.endpoint_id is None:  # the main speaker's, which the relay follows
            return dict(self.io.volume)
        return {"muted": self.endpoint_id in self.io.muted, "scalar": 1.0, "db": 0.0, "hardware": True}

    def close(self) -> None:
        pass


class FakeIO:
    """Windows' sound devices for the relay: the main speaker's loopback plays ``source(t0, n)`` in 10 ms packets."""

    ENGINE = {"m1": 0.027, "s1": 0.044, "l1": 0.012}

    def __init__(self, eps: list[EP] | None = None, ppm: dict[str, float] | None = None) -> None:
        self.eps = eps if eps is not None else [EP("e1", "Speakers (desk speaker D12)"), EP("m1", "Speakers (desk mic OfficeCore Luna)"),
                                                EP("s1", "Speakers (Senary Audio)"),
                                                EP("v1", "Speakers (Steam Streaming Speakers)")]
        self.source_id = "e1"
        self.source_rate = RATE
        self.t = 0.0
        self.ppm = ppm or {}
        self.speakers: dict[str, FakeSpeaker] = {}
        self.source_out: list[tuple[np.ndarray, int]] = []
        self.source_gone = False
        self.next_packet = 0.0
        self.signal = _noise(RATE * 60, seed=11)
        self.playing: Any = lambda t: True
        self.mic: Any = None              # (delay_s, gain) when there's a mic hearing the main speaker
        self.mic_names = ["Microphone (desk mic OfficeCore Luna)",
                          "Microphone Array (Intel® Smart Sound Technology for Digital Microphones)"]
        self.opened_mics: list[str] = []
        self.raw_mics: list[str] = []
        self.mic_out: list[tuple[np.ndarray, int]] = []
        self.volume = {"db": 0.0, "muted": False, "hardware": True, "scalar": 1.0}
        self.history: list[tuple[float, np.ndarray]] = []  # the main speaker's sound, as packets (t, x)
        self.slow: dict[str, float] = {}  # endpoint id -> real seconds its open takes
        self.list_fails = 0
        self.muted: set[str] = set()      # endpoint ids muted in Windows
        self.swallow: dict[str, float] = {}  # endpoint id -> seconds a new stream's start is lost (a display link)
        # the room: "source" or an endpoint id -> (delay to the desk mic, gain); when set, the mic hears all of them
        self.paths: dict[str, tuple[float, float]] = {}
        self.air = np.zeros(RATE * 120, np.float32)
        self.air_read = 0

    def hear(self, who: str, t: float, x: np.ndarray) -> None:
        """Sound leaving ``who`` at ``t`` reaches the desk mic later (the room)."""
        if who not in self.paths or who in self.muted:
            return
        delay, gain = self.paths[who]
        i = int(round((t + delay) * RATE))
        if 0 <= i < len(self.air):
            seg = x[: len(self.air) - i]
            self.air[i:i + len(seg)] += gain * seg

    def mic_packets(self) -> list[tuple[np.ndarray, int]]:
        end = int((self.t - 0.03) * RATE) // 480 * 480  # 30 ms behind: everything that's due has arrived
        out = []
        while self.air_read + 480 <= end:
            i = self.air_read
            x = self.air[i:i + 480] + _noise(480, seed=i % 7919, level=0.0005)
            out.append((np.stack([x, x], 1), int(round(i / RATE * 1e7))))
            self.air_read += 480
        return out

    # the wasapi module's surface
    def endpoints(self, flow: int) -> list[EP]:
        if self.list_fails:
            self.list_fails -= 1
            raise OSError("IMMDeviceEnumerator busy")
        return list(self.eps)

    def qpc_100ns(self) -> int:
        return int(round(self.t * 1e7))

    def Capture(self, name: str, loopback: bool = True, buffer_s: float = 0.2,  # noqa: N802
                endpoint_id: str | None = None, raw: bool = False) -> FakeCapture:
        if raw:
            self.raw_mics.append(name)
        return FakeCapture(self, name, loopback, endpoint_id)

    def Render(self, endpoint_id: str, buffer_s: float = 0.1) -> FakeSpeaker:  # noqa: N802
        if endpoint_id in self.slow:  # a speaker that takes a while to start (an HDMI link waking up)
            time.sleep(self.slow[endpoint_id])
        spk = FakeSpeaker(endpoint_id, self.t, self.ENGINE.get(endpoint_id, 0.02), self.ppm.get(endpoint_id, 0.0))
        spk.swallow_s = self.swallow.get(endpoint_id, 0.0)
        spk.io = self
        self.speakers[endpoint_id] = spk
        return spk

    def Volume(self, name: str, endpoint_id: str | None = None) -> FakeVolume:  # noqa: N802
        return FakeVolume(self, endpoint_id)

    # time
    def advance(self, dt: float) -> None:
        t_new = self.t + dt
        while self.next_packet + 0.01 <= t_new + 1e-12:
            t0 = self.next_packet
            i = int(round(t0 * RATE))
            if self.playing(t0) and not self.source_gone:
                x = self.signal[i:i + 480]
                pkt = (np.stack([x, x], 1), int(round(t0 * 1e7)))
                self.source_out.append(pkt)
                self.history.append((t0, x))
                self.hear("source", t0, x)
                if self.mic is not None:
                    delay, gain = self.mic
                    heard = gain * x + _noise(480, seed=i % 9973, level=0.002)
                    self.mic_out.append((np.stack([heard, heard], 1), int(round((t0 + delay) * 1e7))))
            self.next_packet += 0.01
        for spk in list(self.speakers.values()):  # the opener thread may add one meanwhile
            spk.advance(t_new)
        self.t = t_new

    def sleep(self, s: float) -> None:
        self.advance(max(s, 0.001))

    def clock(self) -> float:
        return self.t


def _relay(io: FakeIO, **cfg: Any) -> tuple[rel.Relay, list[dict[str, Any]]]:
    events: list[dict[str, Any]] = []
    # without calibration the relay goes by the last calibration (here the fakes' true processing delays); the speakerphone
    # is added (it's out by default) so there are two speakers with different delays to line up
    config = {"source": "desk speaker", "source_lag_ms": 200, "fade_in_s": 0.2, "calibrate": True, "marker_db": -80,
              "engine": {"desk mic": 27.0, "laptop": 44.0, "monitor": 12.0}, "tune": {"desk mic": {"enabled": True}}} | cfg
    relay = rel.Relay(config, events.append, io=io, clock=io.clock, sleep=io.sleep)
    return relay, events


def _run(relay: rel.Relay, io: FakeIO, seconds: float) -> None:
    end = io.t + seconds
    while io.t < end:
        assert relay.step()
        io.sleep(rel.TICK_S)


def _source_timeline(io: FakeIO, upto: float) -> np.ndarray:
    out = np.zeros(int(upto * RATE) + RATE, np.float32)
    for t, x in io.history:
        i = int(round(t * RATE))
        if i < len(out):
            seg = x[: len(out) - i]
            out[i:i + len(seg)] = seg
    return out


def _tap_timeline(spk: FakeSpeaker, upto: float) -> np.ndarray:
    out = np.zeros(int(upto * RATE) + RATE, np.float32)
    for t, x in spk.tap:
        i = int(round(t * RATE))
        if i < 0 or i >= len(out):
            continue
        seg = x[:, 0][: len(out) - i]
        out[i:i + len(seg)] = seg
    return out


def _lag_ms(io: FakeIO, spk: FakeSpeaker, a: float, b: float) -> tuple[float, float]:
    """How far behind the main speaker's own stream this speaker's tap runs, between seconds a and b."""
    src = _source_timeline(io, b + 1)[int(a * RATE):int(b * RATE)]
    tap = _tap_timeline(spk, b + 1)[int(a * RATE):int((b + 0.5) * RATE)]
    k, conf = rel.find_lag(src, tap, int(0.4 * RATE))
    return k / RATE * 1000, conf


def test_the_relay_plays_the_desk_speaker_on_every_other_speaker_lined_up(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    io = FakeIO()
    relay, events = _relay(io)
    peaks: dict[str, float] = {}
    calibrate = rel.Relay._calibrate

    def probe(self: rel.Relay, out: rel.Output, loop: Any) -> None:  # all a speaker played before any music
        calibrate(self, out, loop)
        peaks[out.key] = max((float(np.abs(x).max()) for _, x in io.speakers[out.endpoint_id].tap), default=0.0)

    monkeypatch.setattr(rel.Relay, "_calibrate", probe)
    _run(relay, io, 6.0)
    started = next(e for e in events if e["event"] == "started")
    assert started["source_ok"] and {o["key"] for o in started["outputs"]} == {"desk mic", "laptop"}
    assert "e1" not in io.speakers and "v1" not in io.speakers  # never the main speaker itself, never Steam's fake speaker
    outs = relay.outputs
    # the inaudible marker found each speaker's own processing delay
    assert outs["desk mic"].calibrated and outs["desk mic"].engine_ms == pytest.approx(27.0, abs=0.5)
    assert outs["laptop"].calibrated and outs["laptop"].engine_ms == pytest.approx(44.0, abs=0.5)
    # each tap trails the main speaker's stream by its Bluetooth delay less the speaker's own hardware delay
    for key, eid, hw in (("desk mic", "m1", 4.0), ("laptop", "s1", 2.0)):
        lag, conf = _lag_ms(io, io.speakers[eid], 3.0, 6.0)
        assert conf > 20 and lag == pytest.approx(200.0 - hw, abs=1.0), (key, lag)
    # the calibration marker stayed at -80 dBFS (1e-4): nothing anyone could hear
    assert 5e-5 < peaks["desk mic"] <= 1.01e-4 and 5e-5 < peaks["laptop"] <= 1.01e-4


def test_by_default_the_desk_mic_keeps_its_own_job() -> None:
    io = FakeIO()
    relay, events = _relay(io, tune={})  # no trims: the defaults
    _run(relay, io, 2.0)
    started = next(e for e in events if e["event"] == "started")
    assert [o["key"] for o in started["outputs"]] == ["laptop"]
    assert "m1" not in io.speakers  # not even opened: nothing of surround ever plays on this PC's conversation speaker


def test_the_relay_stays_lined_up_when_a_speakers_clock_runs_fast_or_slow() -> None:
    io = FakeIO(ppm={"m1": 150.0, "s1": -120.0})
    relay, _ = _relay(io, calibrate=False)
    _run(relay, io, 40.0)
    for eid, hw in (("m1", 4.0), ("s1", 2.0)):
        lag, conf = _lag_ms(io, io.speakers[eid], 36.0, 39.5)
        assert lag == pytest.approx(200.0 - hw, abs=1.0), (eid, lag)
    assert relay.outputs["desk mic"].adj < 0 < relay.outputs["laptop"].adj  # read slower for the fast one, faster for the slow
    assert relay.outputs["desk mic"].snaps == 0 and relay.outputs["laptop"].snaps == 0


def test_after_a_pause_the_next_song_starts_in_line_not_early() -> None:
    io = FakeIO()
    io.playing = lambda t: not (2.0 <= t < 5.0)  # three seconds of nothing between two songs
    relay, _ = _relay(io, calibrate=False)
    _run(relay, io, 8.0)
    for eid, hw in (("m1", 4.0), ("s1", 2.0)):
        lag, conf = _lag_ms(io, io.speakers[eid], 5.2, 7.5)
        assert lag == pytest.approx(200.0 - hw, abs=1.0)


def test_a_jump_snaps_back_into_line() -> None:
    io = FakeIO()
    relay, _ = _relay(io, calibrate=False)
    _run(relay, io, 2.0)
    relay.outputs["desk mic"].pos -= 0.1 * RATE  # 100 ms behind all of a sudden
    _run(relay, io, 3.0)
    assert relay.outputs["desk mic"].snaps == 1
    lag, _ = _lag_ms(io, io.speakers["m1"], 3.0, 4.8)
    assert lag == pytest.approx(196.0, abs=1.0)


def test_a_speaker_that_cant_be_early_enough_plays_as_soon_as_it_can() -> None:
    io = FakeIO()
    relay, _ = _relay(io, calibrate=False, source_lag_ms=30)  # a very fast Bluetooth link
    _run(relay, io, 3.0)
    st = relay.outputs["laptop"].status()
    assert st["behind_ms"] > 10  # 60 ms queue + 40 ms processing can't fit inside 30 ms
    assert np.any(_tap_timeline(io.speakers["s1"], 3.0))  # but it still plays


def test_it_follows_the_desk_speakers_volume_and_mute() -> None:
    io = FakeIO()
    relay, events = _relay(io, calibrate=False)
    io.volume = {"db": -12.0, "muted": False, "hardware": True}
    _run(relay, io, 2.0)
    assert relay.master == pytest.approx(10 ** (-12 / 20), rel=1e-3)
    io.volume = {"db": -12.0, "muted": True, "hardware": True}
    _run(relay, io, 2.0)
    assert relay.master == 0.0
    late = [x for t, x in io.speakers["m1"].tap if t > io.t - 0.5]
    assert not np.any(np.concatenate(late))
    io.volume = {"db": -12.0, "muted": False, "hardware": False}  # Windows turns it down itself: don't twice
    _run(relay, io, 1.5)
    assert relay.master == 1.0


def test_a_speaker_that_goes_away_is_dropped_and_comes_back_when_it_returns() -> None:
    io = FakeIO()
    relay, events = _relay(io, calibrate=False)
    _run(relay, io, 1.0)
    io.speakers["s1"].close()  # the laptop speakers vanish mid-song
    io.eps = [e for e in io.eps if e.id != "s1"]
    _run(relay, io, 1.0)
    assert "laptop" not in relay.outputs and relay.gone["laptop"]
    assert "desk mic" in relay.outputs  # the others carry on
    io.eps.append(EP("s1", "Speakers (Senary Audio)"))
    _run(relay, io, rel.RESCAN_S + 0.5)
    assert "laptop" in relay.outputs and "laptop" not in relay.gone
    states = [(e["key"], e["state"]) for e in events if e["event"] == "output"]
    assert ("laptop", "gone") in states and states.count(("laptop", "open")) == 2


def test_the_monitor_waking_up_joins_without_a_gap_on_the_others() -> None:
    io = FakeIO()
    relay, _ = _relay(io, calibrate=True)
    _run(relay, io, 2.0)
    io.eps.append(EP("l1", "LG ULTRAGEAR+ (HD Audio Driver for Display Audio)"))
    _run(relay, io, rel.RESCAN_S + 2.0)
    assert relay.outputs["monitor"].calibrated
    desk_mic = io.speakers["m1"].tap
    dry = [t for t, x in desk_mic if 2.5 < t < io.t - 0.3 and not np.any(x)]
    assert not dry  # calibrating the monitor never let the speakerphone run dry


LG = "LG ULTRAGEAR+ (HD Audio Driver for Display Audio)"


def test_the_lg_sleeping_mid_song_is_let_go_quietly_and_rejoins_when_it_wakes() -> None:
    io = FakeIO(eps=[EP("e1", "Speakers (desk speaker D12)"), EP("s1", "Speakers (Senary Audio)"), EP("l1", LG)])
    relay, events = _relay(io, tune={})  # the defaults: the laptop and the LG
    _run(relay, io, 3.0)
    assert set(relay.outputs) == {"laptop", "monitor"}
    end_before = relay.ring.end
    io.speakers["l1"].close()  # the screen sleeps: Windows takes its sound device away mid-song
    io.eps = [e for e in io.eps if e.id != "l1"]
    _run(relay, io, 3.0)
    assert set(relay.outputs) == {"laptop"} and relay.gone["monitor"] == "went away (asleep or unplugged)"
    assert relay.capture is not None and relay.ring.end > end_before  # the main speaker's stream never paused
    lap = io.speakers["s1"]
    # from once both speakers were calibrated and in (about 1.7 s) to now, across the LG going away: never dry
    assert not [t for t, x in lap.tap if 2.0 < t < io.t - 0.3 and not np.any(x)]
    lag, _ = _lag_ms(io, lap, 2.0, 5.5)
    assert lag == pytest.approx(198.0, abs=1.0) and relay.outputs["laptop"].snaps == 0  # nor moved
    io.eps.append(EP("l1", LG))  # the screen wakes
    _run(relay, io, rel.RESCAN_S + 2.5)
    assert "monitor" in relay.outputs and relay.outputs["monitor"].calibrated and "monitor" not in relay.gone
    lag, _ = _lag_ms(io, io.speakers["l1"], io.t - 1.5, io.t - 0.5)
    assert lag == pytest.approx(175.0, abs=1.0)  # back in line: 200 ms less the monitor's own 25
    states = [(e["key"], e["state"]) for e in events if e["event"] == "output" and e["key"] == "monitor"]
    assert states == [("monitor", "open"), ("monitor", "gone"), ("monitor", "open")]


def test_a_speaker_that_stops_taking_sound_is_dropped_and_reopened() -> None:
    io = FakeIO()
    relay, events = _relay(io, calibrate=False)
    _run(relay, io, 2.0)
    io.speakers["s1"].frozen = True  # still "open", but nothing it's given plays any more
    _run(relay, io, rel.STALL_S + 0.5)
    assert "laptop" not in relay.outputs and relay.gone["laptop"] == "stopped playing"
    assert "desk mic" in relay.outputs
    _run(relay, io, rel.RESCAN_S + 0.5)
    assert "laptop" in relay.outputs and not io.speakers["s1"].frozen  # a fresh stream on it


def test_a_slow_waking_speaker_never_holds_up_the_others() -> None:
    io = FakeIO(eps=[EP("e1", "Speakers (desk speaker D12)"), EP("s1", "Speakers (Senary Audio)")])
    relay, _ = _relay(io, tune={})
    relay.opener = rel.Opener(io, threaded=True)  # as in the relay process
    try:
        _run(relay, io, 1.0)
        io.slow["l1"] = 0.4  # the LG's audio takes 0.4 s to start after the screen wakes
        io.eps.append(EP("l1", LG))
        relay._next_scan = 0.0
        waits: list[float] = []
        deadline = time.monotonic() + 5.0
        while "monitor" not in relay.outputs and time.monotonic() < deadline:
            t0 = time.monotonic()
            assert relay.step()
            if relay._scanning:  # this pass ran while the LG was still opening on the helper thread
                waits.append(time.monotonic() - t0)
            io.sleep(rel.TICK_S)
            time.sleep(0.001)
        assert "monitor" in relay.outputs and len(waits) > 20
        assert max(waits) < 0.15  # no pass of the loop waited the 0.4 s: the laptop kept being fed
    finally:
        relay.close()


def test_one_failed_look_at_the_speaker_list_doesnt_stick() -> None:
    io = FakeIO()
    relay, _ = _relay(io, calibrate=False)
    _run(relay, io, 1.0)
    io.list_fails = 1
    relay._next_scan = 0.0
    _run(relay, io, 0.1)
    assert relay.scan_error.startswith("couldn't list the speakers") and set(relay.outputs) == {"desk mic", "laptop"}
    _run(relay, io, rel.RESCAN_S + 0.5)
    assert relay.scan_error == "" and relay.status()["scan_error"] == ""


def test_without_the_desk_speaker_it_says_so() -> None:
    io = FakeIO(eps=[EP("m1", "Speakers (desk mic OfficeCore Luna)")])
    relay, events = _relay(io)
    _run(relay, io, 0.5)
    started = next(e for e in events if e["event"] == "started")
    assert not started["source_ok"] and "desk speaker" in started["error"]
    assert not io.speakers  # nothing opened


def test_losing_the_desk_speaker_mid_song_keeps_the_speakers_running_on_silence() -> None:
    io = FakeIO()
    relay, _ = _relay(io, calibrate=False)
    _run(relay, io, 1.0)
    closed: list[bool] = []
    relay.volume.close = lambda: closed.append(True)  # its handle is let go with the capture's
    io.source_gone = True
    _run(relay, io, 0.5)
    assert relay.capture is None and "lost" in relay.error and closed == [True]
    assert set(relay.outputs) == {"desk mic", "laptop"}


def test_the_desk_speaker_coming_back_in_a_new_format_reopens_the_speakers() -> None:
    io = FakeIO()
    relay, events = _relay(io, calibrate=False)
    _run(relay, io, 1.0)
    io.source_gone = True  # the main speaker drops off Bluetooth...
    _run(relay, io, 0.1)
    io.source_gone, io.source_rate = False, 44100  # ...and comes back at 44.1 kHz
    _run(relay, io, 2.5)
    assert relay.ring.rate == 44100 and relay.capture is not None
    assert {o.src_rate for o in relay.outputs.values()} == {44100} and set(relay.outputs) == {"desk mic", "laptop"}
    assert ("desk mic", "the desk speaker's format changed") in [(e["key"], e.get("why")) for e in events if e["event"] == "output"]


def test_trims_apply_at_once_and_stop_fades_everything_out() -> None:
    io = FakeIO()
    relay, events = _relay(io, calibrate=False)
    _run(relay, io, 1.0)
    relay.commands.put({"cmd": "tune", "key": "desk mic", "gain_db": -20.0, "delay_ms": 15.0})
    relay.commands.put({"cmd": "tune", "key": "laptop", "enabled": False})
    _run(relay, io, 3.0)
    assert relay.outputs["desk mic"].gain_db == -20.0 and relay.outputs["desk mic"].delay_ms == 15.0
    assert "laptop" not in relay.outputs and relay.gone["laptop"] == "turned off"
    lag, _ = _lag_ms(io, io.speakers["m1"], 2.5, 3.9)
    assert lag == pytest.approx(196.0 + 15.0, abs=1.0)
    relay.commands.put({"cmd": "stop"})
    relay.run()  # fades out (0.3 s), closes, says so
    assert events[-1]["event"] == "stopped" and io.speakers["m1"].closed
    assert io.t < 4.0 + rel.FADE_OUT_S + 0.2


def test_it_measures_the_desk_speakers_delay_from_the_music_with_no_tone() -> None:
    io = FakeIO()
    io.mic = (0.231, 0.05)  # the speakerphone's mic hears the main speaker 231 ms after Windows sends it, faintly
    relay, events = _relay(io, calibrate=False)
    _run(relay, io, 1.0)
    relay.commands.put({"cmd": "measure", "mic": "desk mic", "seconds": 4})  # 8 s at least, whatever's asked
    _run(relay, io, 0.6)
    assert relay.outputs["desk mic"].fade_to == 0.0  # the others step aside so the mic hears only the main speaker
    _run(relay, io, 7.0)
    assert not [e for e in events if e["event"] == "measured"]  # still listening: four 2 s parts
    _run(relay, io, 1.5)
    m = next(e for e in events if e["event"] == "measured")
    assert m["ok"] and m["lag_ms"] == pytest.approx(231.0, abs=0.5) and m["confidence"] > 6
    assert relay.source_lag_s == pytest.approx(0.231, abs=0.001)
    assert relay.outputs["desk mic"].fade_to == 1.0
    # the laptop's array, not the speakerphone, whose own processing would add ~157 ms
    assert io.opened_mics == ["Microphone Array (Intel® Smart Sound Technology for Digital Microphones)"]


def test_with_the_desk_mic_unplugged_it_listens_with_the_laptops_mics() -> None:
    io = FakeIO()
    io.mic = (0.205, 0.05)
    io.mic_names = ["Microphone Array (Intel® Smart Sound Technology for Digital Microphones)"]  # the speakerphone is off
    relay, events = _relay(io, calibrate=False)
    _run(relay, io, 1.0)
    relay.commands.put({"cmd": "measure", "mic": "desk mic", "seconds": 3})
    _run(relay, io, 9.0)
    m = next(e for e in events if e["event"] == "measured")
    assert m["ok"] and m["lag_ms"] == pytest.approx(205.0, abs=0.5)
    assert io.opened_mics == ["Microphone Array (Intel® Smart Sound Technology for Digital Microphones)"]
    io.mic_names = ["Microphone (desk mic OfficeCore Luna)"]  # no array (another PC): the speakerphone it is
    relay.commands.put({"cmd": "measure", "mic": "desk mic", "seconds": 3})
    _run(relay, io, 9.0)
    assert io.opened_mics[-1] == "Microphone (desk mic OfficeCore Luna)"
    io.mic_names = []
    relay.commands.put({"cmd": "measure", "mic": "desk mic", "seconds": 1})
    _run(relay, io, 0.1)
    last = [e for e in events if e["event"] == "measured"][-1]
    assert not last["ok"] and last["why"].startswith("no mic")


def test_measuring_with_nothing_playing_changes_nothing() -> None:
    io = FakeIO()
    io.playing = lambda t: t < 0.5
    io.mic = (0.2, 0.05)
    relay, events = _relay(io, calibrate=False)
    _run(relay, io, 1.0)
    relay.commands.put({"cmd": "measure", "seconds": 2})
    _run(relay, io, 9.0)
    m = next(e for e in events if e["event"] == "measured")
    assert not m["ok"] and m["why"] == "nothing was playing" and relay.source_lag_s == 0.2


def _desk(muted: tuple[str, ...] = (), lg_gain: float = 0.2) -> FakeIO:
    """The main speaker in the kitchen (330 ms to the desk mic), the LG (112 ms of its own) and the laptop (4 ms)."""
    io = FakeIO(eps=[EP("e1", "Speakers (desk speaker D12)"), EP("s1", "Speakers (Senary Audio)"), EP("l1", LG)])
    io.paths = {"source": (0.330, 0.05), "l1": (0.112, lg_gain), "s1": (0.004, 0.3)}
    io.muted = set(muted)
    return io


def test_lining_up_times_every_speaker_by_ear() -> None:
    io = _desk()
    relay, events = _relay(io, tune={}, calibrate=False)
    _run(relay, io, 2.0)
    relay.commands.put({"cmd": "lineup", "mic": "desk mic"})
    _run(relay, io, 8.5 + 2 * 6.8 + 1.0)  # the main speaker (8 s), then each speaker alone (6 s each)
    r = next(e for e in events if e["event"] == "lined_up")
    assert r["ok"] and r["lag_ms"] == pytest.approx(330.0, abs=1.0)
    mon, lap = r["speakers"]["monitor"], r["speakers"]["laptop"]
    assert mon["heard"] and mon["acoustic_ms"] == pytest.approx(112.0, abs=1.0)
    assert mon["delay_ms"] == pytest.approx(25.0 - 112.0, abs=1.0)  # its model said 25 ms of its own; it's 112
    assert lap["heard"] and lap["acoustic_ms"] == pytest.approx(4.0, abs=1.0)
    assert relay.config["tune"]["monitor"]["delay_ms"] == mon["delay_ms"]
    _run(relay, io, 3.0)
    for eid, own in (("l1", 112.0), ("s1", 4.0)):  # in step: each one's sound reaches the desk with the main speaker's
        lag, _ = _lag_ms(io, io.speakers[eid], io.t - 2.0, io.t - 0.6)
        assert lag + own == pytest.approx(330.0, abs=1.5), eid


def test_a_muted_or_silent_speaker_is_named_not_timed() -> None:
    io = _desk(muted=("s1",), lg_gain=0.0)  # the laptop muted in Windows, and an LG with no speakers in it
    relay, events = _relay(io, tune={}, calibrate=False)
    _run(relay, io, 2.0)
    relay.commands.put({"cmd": "lineup"})
    _run(relay, io, 17.0)
    r = next(e for e in events if e["event"] == "lined_up")
    assert r["ok"] and r["speakers"]["laptop"] == {"heard": False, "why": "muted in Windows"}
    assert r["speakers"]["monitor"] == {"heard": False, "why": "the mic couldn't hear it"}
    assert "delay_ms" not in relay.config.get("tune", {}).get("monitor", {})  # its trim is left as it was


def test_lining_up_with_surround_off_plays_only_the_speaker_being_timed() -> None:
    io = _desk()
    io.eps = [e for e in io.eps if e.id != "s1"]
    relay, events = _relay(io, tune={}, calibrate=False, quiet=True)
    _run(relay, io, 2.0)
    relay.commands.put({"cmd": "lineup"})
    _run(relay, io, 17.0)
    r = next(e for e in events if e["event"] == "lined_up")
    assert r["ok"] and r["speakers"]["monitor"]["heard"]
    loud = [t for t, x in io.speakers["l1"].tap if np.any(np.abs(x) > 1e-3)]
    assert loud and min(loud) > 2.0 + 8.0 and max(loud) < io.t - 0.5  # only while it was being timed


def test_stopping_in_the_middle_of_lining_up_changes_nothing() -> None:
    io = _desk()
    relay, events = _relay(io, tune={}, calibrate=False)
    _run(relay, io, 1.0)
    relay.commands.put({"cmd": "lineup"})
    _run(relay, io, 3.0)
    relay.commands.put({"cmd": "stop"})
    relay.run()
    r = next(e for e in events if e["event"] == "lined_up")
    assert not r["ok"] and r["why"] == "stopped" and relay.source_lag_s == 0.2


def _packets(x: np.ndarray, t0: float = 0.0) -> list[tuple[np.ndarray, int]]:
    return [(np.stack([x[i:i + 480], x[i:i + 480]], 1), int(round((t0 + i / RATE) * 1e7))) for i in range(0, len(x), 480)]


def test_a_gated_speakerphone_mic_still_reads_the_true_delay() -> None:
    src = np.convolve(_noise(RATE * 8, seed=21), np.ones(6) / 6, mode="same").astype(np.float32)  # music-ish
    lag = int(0.3381 * RATE)
    heard = np.concatenate([np.zeros(lag, np.float32), 0.02 * src])[: len(src) + int(0.6 * RATE)]
    gate = np.repeat(np.random.default_rng(4).random(len(heard) // 480 + 1) < 0.6, 480)[: len(heard)]
    heard = (heard * gate).astype(np.float32)  # a noise gate that opens and shuts on its 10 ms packets
    ms, conf = rel.source_lag(_packets(src), _packets(heard), RATE)
    assert ms == pytest.approx(338.1, abs=0.5) and conf >= 6


def test_sound_that_isnt_the_desk_speaker_is_not_taken_for_it() -> None:
    src = _noise(RATE * 8, seed=31)
    other = _noise(RATE * 8 + int(0.6 * RATE), seed=32)  # the room, a voice: nothing to do with the song
    ms, conf = rel.source_lag(_packets(src), _packets(other), RATE)
    assert ms is None and conf == 1.0  # "couldn't make it out": the old timing stays


def test_a_display_that_swallows_its_first_moments_gets_a_second_try() -> None:
    io = FakeIO(eps=[EP("e1", "Speakers (desk speaker D12)"), EP("s1", "Speakers (Senary Audio)"), EP("l1", LG)])
    io.swallow["l1"] = 0.6  # the DisplayPort link loses the start of a new stream, marker and all
    relay, _ = _relay(io, tune={}, engine={})
    _run(relay, io, 4.0)
    mon = relay.outputs["monitor"]
    assert mon.calibrated and mon.engine_ms == pytest.approx(12.0, abs=0.5)  # found on the second try


def test_a_speaker_muted_in_windows_is_reported_not_claimed() -> None:
    io = FakeIO(eps=[EP("e1", "Speakers (desk speaker D12)"), EP("s1", "Speakers (Senary Audio)"), EP("l1", LG)])
    io.muted = {"s1"}
    relay, events = _relay(io, tune={}, calibrate=False)
    _run(relay, io, 1.0)
    st = {o["key"]: o for o in relay.status()["outputs"]}
    assert st["laptop"]["muted"] and not st["monitor"]["muted"]
    io.muted = set()  # The user unmutes the laptop
    _run(relay, io, rel.RESCAN_S + 0.5)
    assert not relay.outputs["laptop"].muted


# ------------------------------------------------------------------------------------------- the measurements
def test_find_lag_on_noise_and_on_music_like_sound() -> None:
    x = _noise(RATE)
    rec = np.concatenate([np.zeros(1234, np.float32), 0.3 * x]) + _noise(RATE + 1234, seed=5, level=0.01)
    k, conf = rel.find_lag(x, rec, 4000)
    assert k == 1234 and conf > 20
    music = np.convolve(_noise(RATE), np.ones(40) / 40, mode="same").astype(np.float32)  # dull, bassy
    rec = np.concatenate([np.zeros(9000, np.float32), music]) + _noise(RATE + 9000, seed=6, level=0.0005)
    k, conf = rel.find_lag(music, rec, 20000)
    assert k == 9000 and conf > 6


def test_engine_latency_reads_the_marker_back() -> None:
    marker = rel.mls(int(0.2 * RATE))
    # queued behind 1440 frames (30 ms), heard in the loopback 30 + 37 ms after it was written
    loop = np.concatenate([np.zeros(int(0.067 * RATE), np.float32), 1e-4 * marker, np.zeros(RATE // 4, np.float32)])
    packets = [(loop[i:i + 480], int(round(i / RATE * 1e7))) for i in range(0, len(loop), 480)]
    ms, conf = rel.engine_latency(packets, marker, RATE, 0.0, 1440, RATE)
    assert ms == pytest.approx(37.0, abs=0.05) and conf > 50
    assert rel.engine_latency([], marker, RATE, 0.0, 0, RATE)[0] is None


def test_source_lag_needs_something_playing() -> None:
    assert rel.source_lag([], [], RATE) == (None, 0.0)
    quiet = [(np.zeros((480, 2), np.float32), i * 100000) for i in range(100)]
    assert rel.source_lag(quiet, quiet, RATE) == (None, 0.0)


# ------------------------------------------------------------------------------------------- wasapi's pure parts
def test_sample_formats_go_both_ways() -> None:
    x = np.array([[0.5, -0.5], [0.25, 0.0]], np.float32)
    f32 = wasapi.Format(48000, 2, 32, True)
    assert np.allclose(wasapi.to_float(wasapi.from_float(x, f32), f32), x)
    i16 = wasapi.Format(48000, 2, 16, False)
    assert np.allclose(wasapi.to_float(wasapi.from_float(x, i16), i16), x, atol=1e-4)
    mono = wasapi.Format(48000, 1, 16, False)
    assert np.allclose(wasapi.to_float(wasapi.from_float(x, mono), mono)[:, 0], [0.0, 0.125], atol=1e-4)
    six = wasapi.Format(48000, 6, 32, True)
    y = wasapi.to_float(wasapi.from_float(x, six), six)
    assert y.shape == (2, 6) and np.allclose(y[:, :2], x) and not np.any(y[:, 2:])
    b24 = bytes([0x00, 0x00, 0x40, 0x00, 0x00, 0xC0])  # +0.5, -0.5 as 24-bit
    assert np.allclose(wasapi.to_float(b24, wasapi.Format(48000, 1, 24, False))[:, 0], [0.5, -0.5])


def test_the_mix_format_is_read_from_windows_struct() -> None:
    ext = wasapi.WAVEFORMATEXTENSIBLE()
    ext.Format.wFormatTag, ext.Format.nChannels, ext.Format.nSamplesPerSec = wasapi.WAVE_FORMAT_EXTENSIBLE, 2, 48000
    ext.Format.wBitsPerSample, ext.Format.cbSize = 32, 22
    ext.SubFormat = wasapi._guid("00000003-0000-0010-8000-00aa00389b71")
    assert ctypes.sizeof(ext) == 40
    fmt = wasapi._parse_format(ctypes.addressof(ext))
    assert (fmt.rate, fmt.channels, fmt.bits, fmt.is_float, fmt.block) == (48000, 2, 32, True, 8)
    ext.SubFormat = wasapi._guid("00000001-0000-0010-8000-00aa00389b71")
    assert not wasapi._parse_format(ctypes.addressof(ext)).is_float
    assert wasapi.WasapiError(wasapi.AUDCLNT_E_DEVICE_INVALIDATED).device_gone


# ------------------------------------------------------------------------------------------- the switch in Basil
class FakeStdin:
    def __init__(self, proc: FakeProc) -> None:
        self.proc, self.buf, self.closed = proc, b"", False

    def write(self, data: bytes) -> None:
        self.buf += data
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            self.proc.got(json.loads(line))

    async def drain(self) -> None:
        await asyncio.sleep(0)

    def close(self) -> None:
        self.closed = True
        self.proc.got({"cmd": "stop"})


class FakeProc:
    """The relay process: answers its config with ``started``, and ``stop`` with ``stopped`` and an exit."""

    def __init__(self, started: dict[str, Any], lineup: dict[str, Any] | None = None) -> None:
        self.stdin = FakeStdin(self)
        self.stdout = asyncio.StreamReader()
        self.returncode: int | None = None
        self.config: dict[str, Any] | None = None
        self.commands: list[dict[str, Any]] = []
        self.started = started
        self.lineup = lineup  # what it answers "lineup" with (None: the test answers)
        self._done = asyncio.Event()

    def say(self, event: dict[str, Any]) -> None:
        self.stdout.feed_data((json.dumps(event) + "\n").encode())

    def got(self, msg: dict[str, Any]) -> None:
        if self.config is None:
            self.config = msg
            self.say(self.started)
            return
        self.commands.append(msg)
        if msg.get("cmd") == "lineup" and self.lineup is not None:
            self.say(self.lineup)
        if msg.get("cmd") == "stop" and self.returncode is None:
            self.die(0, "stopped")

    def die(self, code: int, last: str = "") -> None:
        if last:
            self.say({"event": last})
        self.returncode = code
        self.stdout.feed_eof()
        self._done.set()

    async def wait(self) -> int | None:
        await self._done.wait()
        return self.returncode

    def kill(self) -> None:
        self.die(-9)


GOOD = {"event": "started", "source": "Speakers (desk speaker D12)", "source_ok": True, "error": "", "playing": True,
        "outputs": [{"key": "laptop", "name": "Speakers (Senary Audio)", "behind_ms": 0},
                    {"key": "monitor", "name": "LG ULTRAGEAR+ (HD Audio Driver for Display Audio)", "behind_ms": 0}],
        "gone": {}}
NO_DESK_SPEAKER = {"event": "started", "source": "", "source_ok": False, "outputs": [],
              "error": "can't hear the desk speaker: Windows has no speaker named like 'desk speaker' connected"}


LINED = {"event": "lined_up", "ok": True, "lag_ms": 330.4, "mic": "Microphone Array (Intel® Smart Sound Technology "
         "for Digital Microphones)", "why": "",
         "speakers": {"monitor": {"heard": True, "acoustic_ms": 112.0, "delay_ms": -87.0},
                      "laptop": {"heard": False, "why": "muted in Windows"}}}


def _surround(db, started: dict[str, Any] = GOOD,  # type: ignore[no-untyped-def]
              lineup: dict[str, Any] | None = LINED) -> tuple[sur.Surround, list[FakeProc]]:
    procs: list[FakeProc] = []

    async def spawn(argv: list[str], cwd: str, log_path: Any) -> FakeProc:
        assert argv[1:] == ["-m", "basil.surround_relay"]
        procs.append(FakeProc(started, lineup))
        return procs[-1]

    return sur.Surround(db, spawn=spawn, platform="win32"), procs


async def test_surround_on_starts_the_relay_and_says_where_the_music_plays(db) -> None:  # type: ignore[no-untyped-def]
    s, procs = _surround(db)
    r = await s.turn_on("voice")
    assert r["ok"] and r["said"] == ("Surround's on: the desk speaker with the laptop speakers and the LG monitor, "
                                     "lined up together.")
    assert s.on and s.running and db.get_setting(sur.ON_KEY) == "1"
    cfg = procs[0].config
    assert cfg["source"] == "desk speaker" and cfg["source_lag_ms"] == 200.0 and cfg["marker_db"] == -80
    assert (await s.turn_on("voice"))["said"].startswith("Surround's already on") and len(procs) == 1
    off = await s.turn_off("voice")
    assert off["said"] == "Surround's off: the music's back on the desk speaker alone."
    assert not s.on and not s.running and procs[0].stdin.closed and procs[0].commands[0] == {"cmd": "stop"}
    assert (await s.turn_off("voice"))["said"].startswith("Surround's already off")


async def test_no_desk_speaker_no_surround(db) -> None:  # type: ignore[no-untyped-def]
    s, procs = _surround(db, NO_DESK_SPEAKER)
    r = await s.turn_on("voice")
    assert not r["ok"] and r["said"] == "I couldn't start surround sound: the desk speaker isn't connected to this PC."
    assert not s.on and not s.running and procs[0].returncode == 0


async def test_only_owner_switches_it(db) -> None:  # type: ignore[no-untyped-def]
    s, procs = _surround(db)
    for src in ("autonomous", "staff", "skill", "scheduler"):
        assert not (await s.turn_on(src))["ok"] and not (await s.turn_off(src))["ok"]
    assert not procs and not s.on
    assert await s.instant("surround sound on", False) is None  # a turn that isn't the user's can't flip it


@pytest.mark.parametrize("phrase", ["surround sound on", "Surround on", "turn on surround sound", "turn surround on",
                                    "switch on the surround", "enable surround sound", "play the music everywhere",
                                    "music everywhere", "play the music on all the speakers", "surround-sound mode on"])
async def test_ways_owner_turns_it_on(db, phrase) -> None:  # type: ignore[no-untyped-def]
    s, _ = _surround(db)
    said = await s.instant(phrase, True)
    assert said is not None and said[1] == "surround_on" and s.on
    await s.turn_off("voice")


@pytest.mark.parametrize("phrase", ["surround sound off", "turn off surround", "turn the surround sound off",
                                    "stop surround", "just the desk speaker", "back to just the desk speaker",
                                    "put the music back on just the desk speaker", "desk speaker only"])
async def test_ways_owner_turns_it_off(db, phrase) -> None:  # type: ignore[no-untyped-def]
    s, _ = _surround(db)
    await s.turn_on("voice")
    said = await s.instant(phrase, True)
    assert said is not None and said[1] == "surround_off" and not s.on


@pytest.mark.parametrize("phrase", ["play some jazz", "what's the surround sound setup in a theater", "surround",
                                    "turn on the lights", "play it on the desk speaker", "what speakers do I have"])
async def test_what_isnt_a_surround_request(db, phrase) -> None:  # type: ignore[no-untyped-def]
    s, procs = _surround(db)
    assert await s.instant(phrase, True) is None and not procs


async def test_just_the_desk_speaker_with_surround_off_is_left_for_spotify(db) -> None:  # type: ignore[no-untyped-def]
    s, _ = _surround(db)
    assert await s.instant("just the desk speaker", True) is None
    assert (await s.instant("surround off", True))[1] == "surround_off"  # naming surround always answers


async def test_asking_about_it_is_open_to_anyone(db) -> None:  # type: ignore[no-untyped-def]
    s, _ = _surround(db)
    said = await s.instant("is surround sound on?".rstrip("?"), False)
    assert said == ("Surround's off: music plays on the desk speaker.", "surround_status")
    await s.turn_on("voice")
    text, name = await s.instant("is surround on", False)
    assert name == "surround_status" and text.startswith("Surround's on: the desk speaker with the laptop speakers")
    assert "set to 200 ms" in text
    await s.turn_off("voice")


async def test_it_comes_back_after_a_restart_and_after_a_crash(db) -> None:  # type: ignore[no-untyped-def]
    s, procs = _surround(db)
    await s.turn_on("voice")
    await s.stop()  # Basil restarting: the relay stops, the switch stays on
    assert s.on and not s.running
    s2, procs2 = _surround(db)
    sleeps: list[float] = []

    async def no_wait(t: float) -> None:
        sleeps.append(t)

    s2._sleep = no_wait
    s2.start()
    for _ in range(50):
        await _yield()
    assert s2.running and len(procs2) == 1
    for n in range(sur.RESTARTS):
        procs2[-1].die(1)  # the relay crashed
        for _ in range(50):
            await _yield()
        assert len(procs2) == n + 2 and s2.running
    assert sleeps == [3] * sur.RESTARTS
    procs2[-1].die(1)  # once too often: it stays off until the user asks again
    for _ in range(50):
        await _yield()
    assert not s2.running and "kept stopping" in s2.error and len(procs2) == sur.RESTARTS + 1
    line = s2.systems_line()
    assert line["ok"] is False and "kept stopping" in line["value"]
    assert (await s2.turn_on("voice"))["ok"] and len(procs2) == sur.RESTARTS + 2  # The user asking again resets it
    await s2.turn_off("voice")


async def test_a_relay_that_goes_quiet_is_ended_and_started_again(db, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(sur, "SILENT_S", 0.05)
    s, procs = _surround(db)

    async def no_wait(t: float) -> None:
        pass

    s._sleep = no_wait
    await s.turn_on("voice")
    for _ in range(40):  # it says "started", then nothing
        await asyncio.sleep(0.01)
        if len(procs) > 1:
            break
    assert procs[0].returncode == -9 and len(procs) > 1 and s.running
    await s.turn_off("voice")


@pytest.mark.parametrize("kind", ["Capture", "Render"])
def test_a_device_that_fails_to_open_is_let_go(monkeypatch, kind) -> None:  # type: ignore[no-untyped-def]
    from basil import wasapi

    released: list[bool] = []

    class Dev:
        def call(self, *a: Any, **k: Any) -> None:
            raise wasapi.WasapiError(-1, "Activate")

        def release(self) -> None:
            released.append(True)

    monkeypatch.setattr(wasapi, "_device_by_id", lambda _id: Dev())
    monkeypatch.setattr(wasapi, "_friendly_name", lambda _dev: "gone speaker")
    part = wasapi.Capture("x", endpoint_id="e") if kind == "Capture" else wasapi.Render("e")
    with pytest.raises(wasapi.WasapiError):
        part.open()
    assert released == [True]


@pytest.mark.parametrize("failure, tries, told", [
    ({"event": "started", "source_ok": False, "outputs": [], "error": "the speaker is busy"}, 3, 1),
    (NO_DESK_SPEAKER, 1, 0),  # switched off: its Bluetooth coming back restarts surround, nothing to say
])
async def test_a_relaunch_that_fails_is_retried_then_said_once(db, failure, tries, told) -> None:  # type: ignore[no-untyped-def]
    s, procs = _surround(db)
    sleeps: list[float] = []
    said: list[str] = []

    async def no_wait(t: float) -> None:
        sleeps.append(t)

    async def notify(text: str) -> None:
        said.append(text)

    s._sleep, s.notify = no_wait, notify
    await s.turn_on("voice")

    async def spawn(argv: list[str], cwd: str, log_path: Any) -> FakeProc:
        procs.append(FakeProc(failure))
        return procs[-1]

    s._spawn_fn = spawn
    procs[0].die(1)
    for _ in range(200):
        await _yield()
    assert len(procs) == 1 + tries and sleeps == list(sur.RETRY_PAUSES_S[:tries]) and len(said) == told
    assert s.on and not s.running


async def test_it_starts_again_when_the_desk_speaker_comes_back(db) -> None:  # type: ignore[no-untyped-def]
    """Basil restarted with the main speaker off, and surround stayed silent until the next restart."""
    from types import SimpleNamespace

    s, procs = _surround(db)
    await s.turn_on("voice")
    await s.stop()  # the switch stays on, nothing plays
    s2, procs2 = _surround(db)
    other = SimpleNamespace(data={"devices": [{"name": "Pixel 9", "kind": "phone", "connected": True}]})
    await s2.on_bluetooth(other)
    for _ in range(50):
        await _yield()
    assert not procs2  # not the main speaker: nothing starts
    back = SimpleNamespace(data={"devices": [{"name": "desk speaker D12", "kind": "audio", "connected": True}]})
    await s2.on_bluetooth(back)
    for _ in range(50):
        await _yield()
    assert s2.running and len(procs2) == 1
    await s2.on_bluetooth(back)  # already playing: no second relay
    assert len(procs2) == 1
    await s2.turn_off("voice")
    await s2.on_bluetooth(back)  # switched off: the main speaker coming back starts nothing
    assert len(procs2) == 1


async def _yield() -> None:
    fut = asyncio.get_running_loop().create_future()
    asyncio.get_running_loop().call_soon(fut.set_result, None)
    await fut


async def test_lining_up_by_voice_keeps_every_trim(db) -> None:  # type: ignore[no-untyped-def]
    s, procs = _surround(db, lineup=None)
    await s.turn_on("voice")
    task = asyncio.get_running_loop().create_task(s.line_up("voice", seconds=0.01, speaker_seconds=0.01))
    for _ in range(20):
        await _yield()
    assert procs[0].commands[-1]["cmd"] == "lineup"
    procs[0].say(LINED)
    r = await task
    assert r["ok"] and r["said"] == ("Lined up by ear. The desk speaker reaches the desk 330 ms after this PC sends it, and "
                                     "the LG monitor (its own delay: 112 ms) is now in step with it. I couldn't time "
                                     "the laptop speakers (muted in Windows).")
    assert s.lag()["ms"] == 330.4 and s.lag()["measured_at"]
    assert s.tune() == {"monitor": {"delay_ms": -87.0}}  # the laptop, untimed, keeps what it had
    await s.turn_off("voice")


async def test_lining_up_works_with_surround_off(db) -> None:  # type: ignore[no-untyped-def]
    s, procs = _surround(db)
    r = await s.line_up("voice")
    assert r["ok"] and procs[0].config["quiet"] is True and procs[0].commands[0]["cmd"] == "lineup"
    assert not s.on and not s.running and procs[0].returncode == 0  # the relay ran just for this, then stopped
    assert s.lag()["ms"] == 330.4
    failed = LINED | {"ok": False, "why": "the mic couldn't make out the desk speaker", "speakers": {}}
    s2, _ = _surround(db, lineup=failed)
    r = await s2.line_up("voice")
    assert not r["ok"] and r["said"] == ("I couldn't line the speakers up this time (the mic couldn't make out the "
                                         "desk speaker); the timing stays as it was.")


@pytest.mark.parametrize("phrase", ["line up speaker", "line up the speakers", "line the speakers up",
                                    "sync the surround", "calibrate surround sound", "line up my speakers"])
async def test_ways_owner_asks_to_line_up(db, phrase) -> None:  # type: ignore[no-untyped-def]
    s, procs = _surround(db)
    said = await s.instant(phrase, True)
    assert said is not None and said[1] == "surround_measure" and said[0].startswith("Lined up by ear")
    assert await s.instant(phrase, False) is None  # only the user


async def test_a_measurement_is_kept_and_trims_go_straight_to_the_relay(db) -> None:  # type: ignore[no-untyped-def]
    s, procs = _surround(db)
    await s.turn_on("voice")
    procs[0].say({"event": "measured", "ok": True, "lag_ms": 214.6, "confidence": 12.0})  # an older relay's reading
    for _ in range(20):
        await _yield()
    assert s.lag()["ms"] == 214.6 and s.lag()["measured_at"]
    r = await s.set_trim("the LG monitor", "voice", gain_db=-3, delay_ms=10)
    assert r["ok"] and procs[0].commands[-1] == {"cmd": "tune", "key": "monitor", "gain_db": -3.0, "delay_ms": 10.0}
    assert s.tune() == {"monitor": {"gain_db": -3.0, "delay_ms": 10.0}}
    assert not (await s.set_trim("the desk speaker", "voice", gain_db=-3))["ok"]
    assert (await s.set_lag(180, "voice"))["ok"] and procs[0].commands[-1] == {"cmd": "lag", "ms": 180.0}
    procs[0].say({"event": "output", "key": "laptop", "state": "open", "engine_ms": 44.2, "calibrated": True})
    for _ in range(20):
        await _yield()
    assert json.loads(db.get_setting(sur.ENGINE_KEY)) == {"laptop": 44.2}
    await s.turn_off("voice")


async def test_muted_speakers_are_named_not_counted(db) -> None:  # type: ignore[no-untyped-def]
    laptop_muted = GOOD | {"outputs": [{"key": "laptop", "name": "Speakers (Senary Audio)", "muted": True},
                                       {"key": "monitor", "name": LG, "muted": False}]}
    s, _ = _surround(db, laptop_muted)
    r = await s.turn_on("voice")
    assert r["said"] == ("Surround's on: the desk speaker with the LG monitor, lined up together. The laptop speakers are "
                         "muted in Windows, so they stay quiet until unmuted.")
    assert s.systems_line()["value"] == "on · 2 speakers"
    await s.turn_off("voice")
    all_muted = GOOD | {"outputs": [{"key": "laptop", "name": "Speakers (Senary Audio)", "muted": True}]}
    s2, _ = _surround(db, all_muted)
    r = await s2.turn_on("voice")
    assert r["said"] == "Surround's on, but the laptop speakers are muted in Windows, so for now it's the desk speaker alone."
    await s2.turn_off("voice")


async def test_lining_up_needs_music(db) -> None:  # type: ignore[no-untyped-def]
    s, procs = _surround(db, GOOD | {"playing": False})
    r = await s.line_up("voice")  # surround off: the relay starts quietly, finds nothing playing, and stops
    assert r["said"].startswith("Play something on the desk speaker first") and not s.running and procs[0].returncode == 0
    r = await s.turn_on("voice")
    assert r["said"].endswith("Nothing's playing on the desk speaker yet; whatever does will play everywhere.")
    assert (await s.line_up("voice"))["said"].startswith("Play something on the desk speaker first") and s.running
    await s.turn_off("voice")


async def test_the_systems_line(db) -> None:  # type: ignore[no-untyped-def]
    s, _ = _surround(db)
    assert s.systems_line() is None  # off and fine: nothing to show
    await s.turn_on("voice")
    assert s.systems_line() == {"key": "surround", "label": "Surround", "value": "on · 3 speakers", "ok": True}
    await s.turn_off("voice")
    s2, _ = _surround(db, NO_DESK_SPEAKER)
    await s2.turn_off("voice")
    await s2.turn_on("voice")
    assert s2.systems_line()["ok"] is False and "desk speaker" in s2.systems_line()["value"]


async def test_the_tool_respects_who_asks(db) -> None:  # type: ignore[no-untyped-def]
    from basil.skills.registry import ToolContext, ToolRegistry

    s, procs = _surround(db)
    reg = ToolRegistry()
    sur.register_surround_tools(reg, s)
    tool = reg.get("surround")
    assert (await tool.handler({"action": "on"}, ToolContext(source="autonomous")))["ok"] is False
    assert (await tool.handler({"action": "on"}, ToolContext(source="chat")))["ok"] is True
    status = await tool.handler({"action": "status"}, ToolContext(source="autonomous"))
    assert status["on"] and [o["key"] for o in status["outputs"]] == ["laptop", "monitor"]
    await s.turn_off("chat")


async def test_basil_hears_surround_before_spotify(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    app = BasilApp(settings, FakeAnthropic(), clock=clock, background=False)
    await app.start()
    try:
        extras = app.instant.extras
        assert extras.index(app.surround.instant) < extras.index(app.spotify.instant)
        assert app.registry.get("surround") is not None
        procs: list[FakeProc] = []

        async def spawn(argv: list[str], cwd: str, log_path: Any) -> FakeProc:
            procs.append(FakeProc(GOOD))
            return procs[-1]

        app.surround._spawn_fn, app.surround.platform = spawn, "win32"
        said = await app.instant.answer("Basil, surround sound on please", person=True)
        assert said and said.startswith("Surround's on") and len(procs) == 1
        assert any(line.get("key") == "surround" for line in systems_check(app))
    finally:
        await app.stop()
    assert procs[0].returncode == 0  # Basil stopping stops the relay; the switch stays on for the next start


# ------------------------------------------------------------------ upstairs wait
def test_upstairs_wait_makes_the_desk_speaker_an_ordinary_speaker_that_plays_late() -> None:
    eps = [{"id": "e1", "name": "Speakers (desk speaker D12)"}, {"id": "s1", "name": "Speakers (Senary Audio)"},
           {"id": "l1", "name": "LG ULTRAGEAR+ (HD Audio Driver for Display Audio)"}]
    plan = {p["key"]: p for p in sur.plan_outputs(eps, {"source": "Senary", "source_lag_ms": 490.0, "wait_ms": 150.0})}
    assert "laptop" not in plan  # the muted source itself
    ed = plan["desk speaker"]
    assert ed["enabled"] and ed["hw_ms"] == 340.0 and ed["engine_ms"] == 0.0  # so it's written 150 ms after capture
    assert ed["own_volume"] and ed["calibrate"] is False and ed["fill_s"] < 0.1
    assert "own_volume" not in plan["monitor"]


def test_in_upstairs_wait_the_relay_follows_the_desk_speakers_volume_and_the_tablet_doesnt_wait() -> None:
    io = FakeIO()
    io.source_id = "s1"
    relay, _ = _relay(io, source="Senary", source_lag_ms=490, wait_ms=150, volume_from="desk speaker", source_gain_db=-10.0,
                      calibrate=False)
    _run(relay, io, 2.0)
    assert "desk speaker" in relay.outputs and "laptop" not in relay.outputs and relay.outputs["desk speaker"].own_volume

    class Feed:
        said: dict[str, Any] = {}

        def set(self, **kw: Any) -> None:
            self.said = kw

    real, relay.feed = relay.feed, Feed()
    relay._sync_feed()
    assert relay.feed.said["lag_ms"] == 340.0
    relay.handle({"cmd": "wait", "ms": 200})
    assert relay.source_lag_s == pytest.approx(0.54)
    relay.handle({"cmd": "lag", "ms": 300})
    assert relay.source_lag_s == pytest.approx(0.5)  # the wait stays on top of a new measurement
    relay._sync_feed()
    assert relay.feed.said["lag_ms"] == 300.0
    relay.feed = real
    io.volume = io.volume | {"muted": True}  # the main speaker muted: the others go quiet too
    relay._follow_volume()
    assert relay.master == 0.0


async def test_upstairs_wait_is_off_until_owner_asks_and_says_the_windows_step(db) -> None:  # type: ignore[no-untyped-def]
    s, procs = _surround(db)
    assert s.config()["source"] == "desk speaker" and "wait_ms" not in s.config()
    await s.turn_on("voice")
    said, kind = await s.instant("make upstairs wait", True)
    assert kind == "surround_wait" and "laptop speakers" in said and len(procs) == 2
    cfg = procs[-1].config
    assert cfg["source"] == "Senary" and cfg["wait_ms"] == 150.0 and cfg["source_lag_ms"] == 350.0
    assert cfg["volume_from"] == "desk speaker" and cfg["source_gain_db"] == -10.0
    await s.instant("set the upstairs wait to 180", True)
    assert procs[-1].commands[-1] == {"cmd": "wait", "ms": 180.0} and len(procs) == 2  # tuned without a restart
    assert not (await s.line_up("voice"))["ok"] and not (await s.check_levels("voice"))["ok"]
    assert (await s.set_wait("automation", on=False))["ok"] is False
    assert "Default" in (await s.turn_off("voice"))["said"]
    said, _ = await s.instant("upstairs wait off", True)
    assert "Default" in said and s.config()["source"] == "desk speaker"
    assert await s.instant("make upstairs wait", False) is None
    await s.turn_off("voice")


async def test_gaming_mode_leaves_the_desk_mic_out_and_off_puts_things_back(db) -> None:  # type: ignore[no-untyped-def]
    s, procs = _surround(db)
    await s.set_trim("desk mic", "voice", enabled=True)
    said, name = await s.instant("turn on gaming mode", True)  # type: ignore[misc]
    assert name == "surround_gaming" and said.startswith("Gaming mode on. Surround's on") and s.on
    assert s.tune()["desk mic"]["enabled"] is False and s.tune()["tablet"]["enabled"] is False
    await s.instant("gaming mode on", True)  # twice: what was there before the first stays remembered
    said, _ = await s.instant("gaming mode off", True)  # type: ignore[misc]
    assert said == "Gaming mode off: the music's back on the desk speaker alone." and not s.on
    assert s.tune()["desk mic"]["enabled"] is True and s.tune()["tablet"]["enabled"] is True
    assert await s.instant("gaming mode on", False) is None and not (await s.gaming(True, "staff"))["ok"] and not s.on
    await s.turn_on("voice")  # surround already on before the game: it stays on after
    await s.gaming(True, "voice")
    assert (await s.gaming(False, "voice"))["said"].startswith("Gaming mode off. Surround stays on") and s.on
    await s.stop()


async def test_surround_on_during_a_line_up_starts_when_it_ends(db) -> None:  # type: ignore[no-untyped-def]
    """It used to answer "already on", then the line-up stopped the relay and nothing played (audit item 7)."""
    s, procs = _surround(db, GOOD, lineup=None)
    lining = asyncio.create_task(s.line_up("voice"))
    while not (procs and any(c.get("cmd") == "lineup" for c in procs[0].commands)):
        await asyncio.sleep(0.01)
    said = (await s.turn_on("voice"))["said"]
    assert said.startswith("Surround comes on as soon as")
    procs[0].say(LINED)
    await lining
    assert s.on and s.running and len(procs) == 2 and not (procs[1].config or {}).get("quiet")
    await s.stop()


async def test_gaming_off_with_nothing_saved_changes_nothing(db) -> None:  # type: ignore[no-untyped-def]
    s, procs = _surround(db)
    await s.turn_on("voice")
    assert (await s.gaming(False, "voice"))["said"] == "Gaming mode isn't on." and s.on and "desk mic" not in s.tune()
    await s.gaming(True, "voice")
    await s.turn_off("voice")
    assert (await s.gaming(False, "voice"))["said"] == "Gaming mode isn't on."
    await s.stop()


async def test_a_wait_that_cant_start_isnt_left_on(db) -> None:  # type: ignore[no-untyped-def]
    s, procs = _surround(db)
    await s.turn_on("voice")

    async def fail(quiet: bool = False) -> bool:
        return False

    s._launch = fail  # type: ignore[method-assign]
    r = await s.set_wait("voice", on=True)
    assert not r["ok"] and "couldn't start the upstairs wait" in r["said"] and not s.wait()["on"]


def test_a_second_bluetooth_speaker_isnt_pushed_back_by_the_wait() -> None:
    eps = [{"id": "b", "name": "Speakers (Flip)", "bus": "BTHENUM"}]
    plain = sur.plan_outputs(eps, {"source_lag_ms": 300.0})[0]["hw_ms"]
    assert sur.plan_outputs(eps, {"source_lag_ms": 500.0, "wait_ms": 200.0})[0]["hw_ms"] == plain


async def test_homework_mode_is_desk_surround_and_focus_music(db) -> None:  # type: ignore[no-untyped-def]
    s, procs = _surround(db)
    played: list[int] = []

    async def music() -> str:
        played.append(1)
        return "Playing Deep Focus on the desk speaker."

    s.focus_music = music
    said, name = await s.instant("homework mode", True)  # type: ignore[misc]
    assert name == "surround_homework" and said.startswith("Homework mode on.") and "Deep Focus" in said and s.on
    assert s.tune()["desk mic"]["enabled"] is False
    said, _ = await s.instant("end homework mode", True)  # type: ignore[misc]
    assert said == "Homework mode off: the music's back on the desk speaker alone." and not s.on and played == [1]
    assert await s.instant("homework mode on", False) is None


async def test_the_hud_card_shows_the_switch_and_each_playing_speaker(db) -> None:  # type: ignore[no-untyped-def]
    s, _ = _surround(db)
    off = s.card()
    assert off["available"] and not off["on"] and off["speakers"] == [] and off["lag_measured_at"] is None
    await s.turn_on("hud")
    on = s.card()
    assert on["on"] and on["running"] and on["speakers"]
    assert all({"key", "name", "muted", "off_ms", "behind_ms"} == set(o) for o in on["speakers"])
    await s.turn_off("hud")
    assert not s.card()["on"]


async def test_the_hud_switch_needs_a_plain_true_or_false() -> None:
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer

    from basil import surround_tablet

    asked: list[tuple[str, str]] = []

    async def turn_on(source: str) -> dict[str, Any]:
        asked.append(("on", source))
        return {"ok": True, "said": "Surround's on."}

    async def turn_off(source: str) -> dict[str, Any]:
        asked.append(("off", source))
        return {"ok": True, "said": "Surround's off."}

    app = web.Application()
    surround = SimpleNamespace(turn_on=turn_on, turn_off=turn_off, card=lambda: {"on": False})
    surround_tablet.add_routes(app.router, SimpleNamespace(surround=surround))
    async with TestClient(TestServer(app)) as client:
        assert (await client.post("/api/surround", json={"on": "false"})).status == 400 and not asked
        assert (await client.post("/api/surround", json={"on": True})).status == 200
        assert (await client.post("/api/surround", json={"on": False})).status == 200
        assert (await (await client.get("/api/surround")).json()) == {"on": False}
    assert asked == [("on", "hud"), ("off", "hud")]


def test_a_speaker_whose_delay_changes_mid_song_is_heard_and_re_centred(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(rel, "CHECK_EVERY_S", 2.0)
    io = FakeIO()
    relay, events = _relay(io)
    _run(relay, io, 9.0)
    laptop = relay.outputs["laptop"]
    assert laptop.heard_ms == pytest.approx(44.0, abs=1.0) and laptop.engine_ms == pytest.approx(44.0, abs=0.5)
    heard = len([e for e in events if e["event"] == "output"])
    io.speakers["s1"].engine_s = 0.056  # a driver update: 12 ms more on the way out
    _run(relay, io, 22.0)
    assert laptop.engine_ms == pytest.approx(56.0, abs=1.0)
    moved = [e for e in events if e["event"] == "output"][heard:]
    assert moved and {e["key"] for e in moved} == {"laptop"} and moved[-1]["calibrated"]  # kept for next time
    lag, conf = _lag_ms(io, io.speakers["s1"], 27.0, 30.0)
    assert conf > 20 and lag == pytest.approx(198.0, abs=1.5)  # lined up with the desk speaker again, with no marker
    assert relay.outputs["desk mic"].engine_ms == pytest.approx(27.0, abs=1.0)
    assert laptop.status()["heard_ms"] == pytest.approx(56.0, abs=1.0)
    loop = laptop.loop
    relay.close()
    assert loop.closed


def test_silence_moves_nothing(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(rel, "CHECK_EVERY_S", 1.0)
    io = FakeIO()
    io.playing = lambda t: t < 3.0
    relay, _ = _relay(io)
    _run(relay, io, 3.0)
    for out in relay.outputs.values():
        out._check, out.heard_ms = None, None
    before = {k: o.engine_ms for k, o in relay.outputs.items()}
    _run(relay, io, 9.0)
    assert {k: o.engine_ms for k, o in relay.outputs.items()} == before
    assert all(o.heard_ms is None for o in relay.outputs.values())
