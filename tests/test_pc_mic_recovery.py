"""A sign-in moved the user's session off this PC's screen for 90 s, and the speakerphone's stream never sent another sound
until Basil restarted. The listener notices the mic has gone quiet and reopens it once the session is back."""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from types import SimpleNamespace
from typing import Any, Callable

import numpy as np
import pytest

from basil.voice import local_mic
from basil.voice.local_mic import LocalMicListener


class FakeStream:
    def __init__(self, callback: Any) -> None:
        self.callback, self.closed = callback, False

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass

    def abort(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True

    def send(self) -> None:
        """100 ms of a quiet room: the speakerphone still sends silence when nobody talks."""
        self.callback(np.zeros((1600, 1), dtype=np.float32), 1600, None, None)


class FakeSD:
    def __init__(self) -> None:
        self.streams: list[FakeStream] = []
        self.rereads = 0
        self.fail_next = 0

    def InputStream(self, **kw: Any) -> FakeStream:  # noqa: N802 - sounddevice's name
        if self.fail_next:
            self.fail_next -= 1
            raise RuntimeError("Error querying device -1")
        stream = FakeStream(kw["callback"])
        self.streams.append(stream)
        return stream

    def _terminate(self) -> None:
        self.rereads += 1

    def _initialize(self) -> None:
        pass


class Quiet:
    """A pipeline that's never talking."""


def fast(monkeypatch: pytest.MonkeyPatch, on_screen: list[bool]) -> None:
    monkeypatch.setattr(LocalMicListener, "STALL_S", 0.05)
    monkeypatch.setattr(LocalMicListener, "WATCH_EVERY_S", 0.01)
    monkeypatch.setattr(LocalMicListener, "REOPEN_AFTER_S", (0.02,))
    monkeypatch.setattr(local_mic, "session_on_screen", lambda: on_screen[0])


async def until(cond: Callable[[], bool], timeout: float = 1.0) -> None:
    end = time.monotonic() + timeout
    while not cond() and time.monotonic() < end:
        await asyncio.sleep(0.01)
    assert cond()


@pytest.mark.asyncio
async def test_a_mic_that_goes_quiet_is_reopened_once_the_session_is_back(monkeypatch: pytest.MonkeyPatch,
                                                                          caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="basil.voice.local_mic")
    sd, on_screen = FakeSD(), [False]
    fast(monkeypatch, on_screen)
    mic = LocalMicListener(Quiet(), sd_module=sd)
    mic.start()
    try:
        sd.streams[0].send()  # room tone, then nothing: Windows took the mic away with the session
        await asyncio.sleep(0.15)
        assert "stopped sending sound" in caplog.text
        assert len(sd.streams) == 1  # the session is off the screen: there's nothing to reopen yet
        on_screen[0] = True
        await until(lambda: len(sd.streams) == 2)
        assert sd.streams[0].closed and sd.rereads == 1  # the dead stream closed, Windows' devices re-read
        sd.streams[1].send()
        await until(lambda: "hearing again" in caplog.text)
    finally:
        await mic.stop()


@pytest.mark.asyncio
async def test_a_reopen_that_fails_is_tried_again(monkeypatch: pytest.MonkeyPatch,
                                                  caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="basil.voice.local_mic")
    sd = FakeSD()
    fast(monkeypatch, [True])
    mic = LocalMicListener(Quiet(), sd_module=sd)
    mic.start()
    try:
        sd.fail_next = 1  # the session's devices aren't back yet on the first try
        await until(lambda: len(sd.streams) == 2)
        assert "reopening the microphone failed" in caplog.text
    finally:
        await mic.stop()


@pytest.mark.asyncio
async def test_back_at_the_desk_the_mic_reopens_at_once(monkeypatch: pytest.MonkeyPatch,
                                                        caplog: pytest.LogCaptureFixture) -> None:
    """The user on Remote Desktop from his phone, and the reopens failed ("Error querying device -1"); back at
    the desk at 10:28:22, Basil waited out his 30 s backoff and heard again at 10:28:53. Off the screen nothing is
    tried; back on it, the mic reopens right away."""
    caplog.set_level(logging.INFO, logger="basil.voice.local_mic")
    sd, on_screen = FakeSD(), [True]
    fast(monkeypatch, on_screen)
    monkeypatch.setattr(LocalMicListener, "REOPEN_AFTER_S", (30.0,))
    mic = LocalMicListener(Quiet(), sd_module=sd)
    mic.start()
    try:
        sd.fail_next = 1  # the first reopen fails: the next one would wait 30 s
        await until(lambda: "reopening the microphone failed" in caplog.text)
        on_screen[0] = False  # on his phone over Remote Desktop
        await until(lambda: "off this PC's screen" in caplog.text)
        on_screen[0] = True  # back at the desk
        await until(lambda: len(sd.streams) == 2, timeout=1.0)
        assert "back on this PC's screen" in caplog.text
    finally:
        await mic.stop()


class DevicesSD(FakeSD):
    """PortAudio's list of devices, which only changes when it's re-read (as on Windows)."""

    def __init__(self, desk_mic: bool = True) -> None:
        super().__init__()
        self.plugged = desk_mic  # the speakerphone on the USB hub, as the next re-read will see it
        self._listed = desk_mic
        self.opened_on: list[Any] = []
        self.default = SimpleNamespace(device=[0, 1])

    def query_devices(self) -> list[dict[str, Any]]:
        mics = [{"name": "Microphone Array (Intel Smart Sound)", "max_input_channels": 2, "max_output_channels": 0},
                {"name": "Speakers (desk speaker D12)", "max_input_channels": 0, "max_output_channels": 2}]
        if self._listed:
            mics.append({"name": "Microphone (desk mic OfficeCore Luna)", "max_input_channels": 1, "max_output_channels": 0})
        return mics

    def InputStream(self, **kw: Any) -> FakeStream:  # noqa: N802 - sounddevice's name
        self.opened_on.append(kw.get("device"))
        return super().InputStream(**kw)

    def _terminate(self) -> None:
        super()._terminate()
        self._listed = self.plugged


def test_the_desk_mic_is_the_mic_whenever_its_connected(monkeypatch: pytest.MonkeyPatch) -> None:
    sd = DevicesSD()
    mic = LocalMicListener(Quiet(), sd_module=sd)
    mic.preferred = "desk mic"
    mic._open()
    assert sd.opened_on == [2] and mic.device == "Microphone (desk mic OfficeCore Luna)"  # not Windows' default mic
    gone = DevicesSD(desk_mic=False)
    mic2 = LocalMicListener(Quiet(), sd_module=gone)
    mic2.preferred = "desk mic"
    mic2._open()
    assert gone.opened_on == [None] and mic2.device == "Microphone Array (Intel Smart Sound)" and not mic2._on_preferred()


@pytest.mark.asyncio
async def test_plugging_the_desk_mic_back_in_moves_the_mic_back_to_it(monkeypatch: pytest.MonkeyPatch,
                                                                     caplog: pytest.LogCaptureFixture) -> None:
    """The speakerphone came off the USB hub, the watchdog reopened on the laptop's own mic (which hears
    nothing), and that stream never stalls, so Basil would have stayed there after the speakerphone came back."""
    caplog.set_level(logging.INFO, logger="basil.voice.local_mic")
    sd = DevicesSD(desk_mic=False)
    fast(monkeypatch, [True])
    monkeypatch.setattr(LocalMicListener, "PREFERRED_EVERY_S", 0.05)
    mic = LocalMicListener(Quiet(), sd_module=sd)
    mic.preferred = "desk mic"
    mic.start()
    try:
        for _ in range(10):  # the laptop's mic keeps sending silence: no stall
            sd.streams[-1].send()
            await asyncio.sleep(0.02)
        assert "isn't connected" in caplog.text and not mic._on_preferred()
        sd.plugged = True  # The user plugs it back in
        for _ in range(20):
            sd.streams[-1].send()
            await asyncio.sleep(0.02)
            if mic._on_preferred():
                break
        assert mic._on_preferred() and sd.opened_on[-1] == 2 and "is back: listening on it again" in caplog.text
    finally:
        await mic.stop()


def test_no_barge_in_without_the_desk_mics_echo_cancelling() -> None:
    import time as _time

    speakers = SimpleNamespace(conv_until=_time.monotonic() + 5, conv_since=_time.monotonic() - 1,
                               conv_texts=["Tomorrow's clear."], busy_until=0.0)
    mic = LocalMicListener(SimpleNamespace(speakers=speakers), sd_module=FakeSD())
    mic.preferred, mic.device = "desk mic", "Microphone Array (Intel Smart Sound)"  # Basil's voice on another speaker
    assert not mic._over_basil()
    mic.device = "Microphone (desk mic OfficeCore Luna)"
    assert mic._over_basil()


def test_this_session_is_on_the_screen_right_now() -> None:
    from basil.voice.local_mic import session_on_screen

    assert session_on_screen() in (True, False)  # Windows answered (or wouldn't, which counts as on the screen)


class PortAudioError(Exception):
    """sounddevice's own error, which isn't a RuntimeError."""


@pytest.mark.asyncio
async def test_basil_starts_while_the_session_is_off_the_screen(monkeypatch: pytest.MonkeyPatch,
                                                                caplog: pytest.LogCaptureFixture) -> None:
    """The nightly builder can restart Basil while the user's Remote Desktop session sits disconnected. Opening the mic then
    raised PortAudioError, which got past app.start() (it only catches RuntimeError), so the supervisor restarted him
    in a loop. Now he starts, and the mic opens once the session is back on a screen."""
    caplog.set_level(logging.INFO, logger="basil.voice.local_mic")
    sd, on_screen = FakeSD(), [False]
    fast(monkeypatch, on_screen)
    real = sd.InputStream

    def no_device(**kw: Any) -> FakeStream:
        raise PortAudioError("Error querying device -1")

    sd.InputStream = no_device  # type: ignore[method-assign]
    mic = LocalMicListener(Quiet(), sd_module=sd)
    mic.start()  # no exception: Basil still starts
    try:
        assert "didn't open" in caplog.text and mic._stream is None
        await asyncio.sleep(0.1)
        assert not sd.streams  # still off the screen: nothing to try yet
        sd.InputStream = real  # type: ignore[method-assign]
        on_screen[0] = True
        await until(lambda: len(sd.streams) == 1)
        sd.streams[0].send()
        await until(lambda: "hearing again" in caplog.text)
    finally:
        await mic.stop()
    with pytest.raises(RuntimeError):  # sounddevice missing altogether still turns the PC mic off (the app says so)
        LocalMicListener(Quiet(), sd_module=SimpleNamespace(InputStream=lambda **kw: (_ for _ in ()).throw(
            RuntimeError("sounddevice is not installed")))).start()


@pytest.mark.asyncio
async def test_while_basil_talks_his_speaker_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    sd = FakeSD()
    fast(monkeypatch, [True])
    talking = SimpleNamespace(speakers=SimpleNamespace(busy_until=time.monotonic() + 60, conv_until=0.0,
                                                       conv_since=0.0))
    mic = LocalMicListener(talking, sd_module=sd)
    mic.start()
    try:
        await until(lambda: len(sd.streams) == 2)
        assert sd.rereads == 0  # re-reading the devices would close his speaker stream mid-sentence
    finally:
        await mic.stop()


def test_a_speaker_stream_that_stopped_asking_for_sound_is_replaced() -> None:
    """The output side of the same thing: the stream says it's active while Windows has taken its device."""
    from basil.hal.simulator import StandingStream

    class Out:
        active = True

        def __init__(self, **kw: Any) -> None:
            self.kw = kw

        def start(self) -> None:
            pass

    s = StandingStream(3, SimpleNamespace(OutputStream=Out))
    assert s.alive
    s._filled_at -= StandingStream.STALE_S + 1  # its callbacks stopped
    assert not s.alive  # so play_on_device opens a new one
    s.fill(np.zeros(480, dtype=np.float32), 480)
    assert s.alive


def test_rereading_the_devices_closes_basils_speaker_streams_first(monkeypatch: pytest.MonkeyPatch) -> None:
    from basil.hal import simulator

    order: list[str] = []
    s = simulator.StandingStream()
    s._stream = SimpleNamespace(abort=lambda: order.append("abort"), close=lambda: order.append("close"))
    monkeypatch.setattr(simulator, "_standing", {"speakers (desk mic": s})
    sd = SimpleNamespace(_terminate=lambda: order.append("terminate"), _initialize=lambda: order.append("initialize"))
    local_mic.reread_sound_devices(sd)
    assert order == ["abort", "close", "terminate", "initialize"] and not simulator._standing


def test_portaudio_that_failed_to_start_is_started_on_the_next_reread(monkeypatch: pytest.MonkeyPatch) -> None:
    from basil.hal import simulator

    monkeypatch.setattr(simulator, "_standing", {})
    started: list[str] = []

    def terminate() -> None:
        raise OSError("PortAudio not initialized")

    local_mic.reread_sound_devices(SimpleNamespace(_terminate=terminate, _initialize=lambda: started.append("initialize")))
    assert started == ["initialize"]


def test_a_speaker_that_came_after_portaudio_read_the_list_is_noticed(monkeypatch: pytest.MonkeyPatch) -> None:
    """PortAudio's list had the USB desk mic at #8; the speakerphone's Bluetooth "Headphones" connected after,
    Windows put it first, and "Speakers (desk mic" opened it instead."""
    read = ["Speakers (desk speaker D12)", "Speakers (desk mic OfficeCore Luna"]
    sd = SimpleNamespace(
        __name__="sounddevice",
        query_hostapis=lambda: [{"name": "MME"}, {"name": "Windows WASAPI"}],
        query_devices=lambda: [{"name": "Microsoft Sound Mapper - Output", "hostapi": 0, "max_output_channels": 2}]
        + [{"name": n, "hostapi": 0, "max_output_channels": 2} for n in read]
        + [{"name": "Headphones (2- desk mic OfficeCore Luna)", "hostapi": 1, "max_output_channels": 2}])
    monkeypatch.setattr(local_mic, "windows_outputs", lambda: list(read))
    assert local_mic.outputs_shifted(sd) is None
    now = ["Headphones (2- desk mic OfficeCore", *read]
    monkeypatch.setattr(local_mic, "windows_outputs", lambda: list(now))
    assert local_mic.outputs_shifted(sd) == now
    monkeypatch.setattr(local_mic, "windows_outputs", lambda: None)  # Windows won't say: leave it
    assert local_mic.outputs_shifted(sd) is None
    assert local_mic.outputs_shifted(SimpleNamespace(query_devices=lambda: [])) is None  # a test's fake: never


@pytest.mark.asyncio
async def test_a_hung_close_keeps_portaudio_from_restarting_until_it_ends(monkeypatch: pytest.MonkeyPatch) -> None:
    release = threading.Event()
    sd = FakeSD()
    monkeypatch.setattr(LocalMicListener, "CLOSE_WAIT_S", 0.05)
    mic = LocalMicListener(Quiet(), sd_module=sd)
    mic._open()
    sd.streams[0].close = release.wait  # type: ignore[method-assign]  # the vanished device
    try:
        await mic._reopen()  # the close hangs
        await mic._reopen()  # the retry, a few seconds later
        assert sd.rereads == 0 and len(sd.streams) == 3
    finally:
        release.set()
    await until(lambda: not mic._closing)
    await mic._reopen()
    assert sd.rereads == 1


@pytest.mark.asyncio
async def test_a_hung_speaker_close_neither_blocks_the_loop_nor_restarts_portaudio(monkeypatch: pytest.MonkeyPatch) -> None:
    from basil.hal import simulator

    release = threading.Event()
    speaker = simulator.StandingStream()
    speaker._stream = SimpleNamespace(abort=lambda: release.wait(5), close=lambda: None)
    monkeypatch.setattr(simulator, "_standing", {"speakers (desk mic": speaker})
    monkeypatch.setattr(LocalMicListener, "CLOSE_WAIT_S", 0.05)
    sd = FakeSD()
    mic = LocalMicListener(Quiet(), sd_module=sd)
    mic._open()
    try:
        await asyncio.wait_for(mic._reopen(), timeout=2)
        assert sd.rereads == 0 and len(sd.streams) == 2  # the mic came back, PortAudio was left alone
    finally:
        release.set()
    await until(lambda: not mic._closing)


def test_a_dropped_speaker_stream_is_closed_and_the_reread_waits_for_it(monkeypatch: pytest.MonkeyPatch) -> None:
    from basil.hal import simulator

    release, order = threading.Event(), []
    s = simulator.StandingStream()
    s._stream = SimpleNamespace(abort=lambda: order.append("abort"),
                                close=lambda: (release.wait(5), order.append("close")))
    monkeypatch.setattr(simulator, "_standing", {"speakers (desk mic": s})
    monkeypatch.setattr(simulator, "_closers", [])
    simulator._drop_stream("speakers (desk mic")  # returns at once, though the close hangs
    assert not simulator._standing and "close" not in order
    reread = threading.Thread(target=simulator.close_standing_streams, daemon=True)
    reread.start()
    reread.join(0.05)
    assert reread.is_alive()  # PortAudio must not restart yet
    release.set()
    reread.join(5)
    assert not reread.is_alive() and order == ["abort", "close"]
