"""The surround tests run on stand-ins for ``basil.wasapi``. These pin the stand-ins to the real module (same names and
signatures) and run the real Capture and Render packet code against a fake COM layer, so a change to wasapi.py that
the stand-ins would not notice fails here."""
from __future__ import annotations

import ctypes
import inspect
from ctypes import c_void_p

import numpy as np
import pytest

from basil import wasapi
from tests.test_surround import FakeCapture, FakeIO, FakeSpeaker, FakeVolume


def _params(fn) -> list[str]:
    return [p for p in inspect.signature(fn).parameters if p != "self"]


@pytest.mark.parametrize("fake,real", [
    (FakeIO.endpoints, wasapi.endpoints), (FakeIO.qpc_100ns, wasapi.qpc_100ns),
    (FakeIO.Capture, wasapi.Capture.__init__), (FakeIO.Render, wasapi.Render.__init__),
    (FakeIO.Volume, wasapi.Volume.__init__),
])
def test_standin_factories_take_the_real_arguments(fake, real):
    f, r = _params(fake), _params(real)
    if real in (wasapi.Capture.__init__, wasapi.Volume.__init__):
        f, r = f[1:], r[1:]  # the first is the device name, called name_part in the real one
    assert f == r, (f, r)


@pytest.mark.parametrize("fake,real,names", [
    (FakeCapture, wasapi.Capture, ["open", "read", "close"]),
    (FakeSpeaker, wasapi.Render, ["open", "queued", "write", "close"]),
    (FakeVolume, wasapi.Volume, ["read", "close"]),
])
def test_standin_methods_match_real(fake, real, names):
    for n in names:
        assert _params(getattr(fake, n)) == _params(getattr(real, n)), n


def test_standin_error_matches_real_device_gone():
    assert wasapi.WasapiError(wasapi.AUDCLNT_E_DEVICE_INVALIDATED).device_gone
    assert not wasapi.WasapiError(-1).device_gone


class FakeCom:
    """Answers the COM slots Capture.read and Render use, writing through the byref() arguments."""

    def __init__(self) -> None:
        self.calls: list[tuple[int, str]] = []
        self.packets: list[tuple[bytes, int, int]] = []  # (data, flags, qpc)
        self.released: list[int] = []
        self.padding = 0
        self.bufs: dict[int, ctypes.Array] = {}
        self.get_buffer_n: list[int] = []
        self.render_out = bytearray()
        self._pending = None

    def call(self, slot, argtypes, *args, what=""):
        self.calls.append((slot, what))
        out = lambda i: args[i]._obj  # noqa: E731
        if what == "GetNextPacketSize":
            out(0).value = len(self.packets[0][0]) // 8 if self.packets else 0
        elif what == "GetBuffer":
            data, flags, qpc = self.packets[0]
            buf = ctypes.create_string_buffer(data, len(data))
            self.bufs[len(self.released)] = buf
            out(0).value = ctypes.addressof(buf)
            out(1).value = len(data) // 8
            out(2).value = flags
            out(4).value = qpc
        elif what == "ReleaseBuffer":
            self.released.append(args[0])
            self.packets.pop(0)
        elif what == "IAudioClient.GetCurrentPadding":
            out(0).value = self.padding
        elif what == "IAudioRenderClient.GetBuffer":
            self.get_buffer_n.append(args[0])
            self._pending = ctypes.create_string_buffer(args[0] * 8)
            out(1).value = ctypes.addressof(self._pending)
        elif what == "IAudioRenderClient.ReleaseBuffer":
            self.render_out += self._pending.raw
        else:
            raise AssertionError(what)
        return 0

    def release(self) -> None:
        pass


def _capture(com: FakeCom, fmt) -> wasapi.Capture:
    c = wasapi.Capture("x")
    c._cap, c.format = com, fmt
    return c


def test_capture_read_returns_every_packet_with_its_time():
    com = FakeCom()
    a = np.array([[0.5, -0.5], [0.25, 0.0]], np.float32)
    b = np.array([[1.0, 1.0], [0.0, 0.0]], np.float32)
    com.packets = [(a.tobytes(), 0, 111), (b.tobytes(), 0, 222)]
    got = _capture(com, wasapi.Format(48000, 2, 32, True)).read()
    assert [t for _, t in got] == [111, 222]
    assert np.allclose(got[0][0], a) and np.allclose(got[1][0], b)
    assert com.released == [2, 2]  # every buffer handed back


def test_capture_read_silent_and_discontinuity_flags():
    com = FakeCom()
    junk = np.ones((3, 2), np.float32).tobytes()
    com.packets = [(junk, wasapi.AUDCLNT_BUFFERFLAGS_SILENT | wasapi.AUDCLNT_BUFFERFLAGS_DATA_DISCONTINUITY, 5)]
    cap = _capture(com, wasapi.Format(48000, 2, 32, True))
    (x, t), = cap.read()
    assert x.shape == (3, 2) and not x.any() and t == 5  # silent flag: zeros, whatever the buffer holds
    assert cap.discontinuities == 1


def test_capture_read_before_open_is_empty():
    assert wasapi.Capture("x").read() == []


def test_capture_read_releases_buffer_when_conversion_fails():
    com = FakeCom()
    com.packets = [(b"\x00" * 16, 0, 1)]
    with pytest.raises(ValueError):
        _capture(com, wasapi.Format(48000, 2, 8, False)).read()
    assert com.released == [2]


def test_render_write_takes_only_what_fits_and_writes_device_format():
    com = FakeCom()
    r = wasapi.Render("id")
    r._render, r._client, r.format, r.buffer_frames = com, com, wasapi.Format(48000, 2, 32, True), 10
    com.padding = 7
    assert r.queued() == 7 and r.free() == 3
    x = np.linspace(-1, 1, 20, dtype=np.float32).reshape(10, 2)
    assert r.write(x) == 3
    assert com.get_buffer_n == [3]
    assert np.allclose(np.frombuffer(bytes(com.render_out), np.float32).reshape(-1, 2), x[:3])
    com.padding = 10
    assert r.write(x) == 0  # full: nothing taken, no buffer requested
    assert com.get_buffer_n == [3]


def test_render_before_open_is_inert():
    r = wasapi.Render("id")
    assert r.queued() == 0 and r.free() == 0 and r.write(np.zeros((4, 2), np.float32)) == 0
    r.close()
