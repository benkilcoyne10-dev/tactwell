"""Windows' own audio engine (WASAPI), straight through ctypes: the sound endpoints, a loopback capture of one
endpoint (everything Windows sends to the main speaker: Spotify, Basil's announcements, any other sound), a plain capture
of a mic, and an endpoint's volume.

Why ctypes: the PortAudio that ships with sounddevice has no loopback (no ``PaWasapi_IsLoopback`` in its DLL), and anything new to install is a download the user has to OK, while Smart App Control blocks unsigned DLLs. This
talks only to Windows' signed system DLLs (ole32 and the MMDevice API) through Python's own ctypes.

Read-only by design: it lists endpoints, listens, and reads a volume. It never sets a volume, a mute, the default
device or anything else on the PC. Used by the surround relay (``basil/surround_relay.py``), which runs in its own
process, so a COM fault here can never take Basil down with it.
"""
from __future__ import annotations

import ctypes
import sys
import uuid
from ctypes import POINTER, Structure, byref, c_float, c_int, c_int64, c_long, c_uint16, c_uint32, c_uint64, c_ubyte, c_void_p
from dataclasses import dataclass
from typing import Any

import numpy as np

E_RENDER, E_CAPTURE = 0, 1
E_CONSOLE = 0
DEVICE_STATE_ACTIVE = 0x1
CLSCTX_ALL = 0x17
STGM_READ = 0
AUDCLNT_SHAREMODE_SHARED = 0
AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000
AUDCLNT_BUFFERFLAGS_DATA_DISCONTINUITY = 0x1
AUDCLNT_BUFFERFLAGS_SILENT = 0x2
AUDCLNT_E_DEVICE_INVALIDATED = -2004287484  # 0x88890004: the endpoint went away (unplugged, Bluetooth dropped)
VT_LPWSTR = 31
WAVE_FORMAT_PCM, WAVE_FORMAT_IEEE_FLOAT, WAVE_FORMAT_EXTENSIBLE = 1, 3, 0xFFFE
ENDPOINT_HARDWARE_SUPPORT_VOLUME = 0x1


class WasapiError(OSError):
    """A WASAPI call failed; ``hr`` is the HRESULT."""

    def __init__(self, hr: int, what: str = "") -> None:
        self.hr = hr
        super().__init__(f"{what or 'WASAPI'} failed (0x{hr & 0xFFFFFFFF:08X})")

    @property
    def device_gone(self) -> bool:
        return self.hr == AUDCLNT_E_DEVICE_INVALIDATED


class GUID(Structure):
    _fields_ = [("Data1", c_uint32), ("Data2", c_uint16), ("Data3", c_uint16), ("Data4", c_ubyte * 8)]


def _guid(text: str) -> GUID:
    return GUID.from_buffer_copy(uuid.UUID(text).bytes_le)


class PROPERTYKEY(Structure):
    _fields_ = [("fmtid", GUID), ("pid", c_uint32)]


class PROPVARIANT(Structure):
    _fields_ = [("vt", c_uint16), ("r1", c_uint16), ("r2", c_uint16), ("r3", c_uint16), ("ptr", c_void_p),
                ("pad", c_void_p)]


class WAVEFORMATEX(Structure):
    _pack_ = 1
    _fields_ = [("wFormatTag", c_uint16), ("nChannels", c_uint16), ("nSamplesPerSec", c_uint32),
                ("nAvgBytesPerSec", c_uint32), ("nBlockAlign", c_uint16), ("wBitsPerSample", c_uint16),
                ("cbSize", c_uint16)]


class WAVEFORMATEXTENSIBLE(Structure):
    _pack_ = 1
    _fields_ = [("Format", WAVEFORMATEX), ("wValidBitsPerSample", c_uint16), ("dwChannelMask", c_uint32),
                ("SubFormat", GUID)]


CLSID_MMDeviceEnumerator = _guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
IID_IMMDeviceEnumerator = _guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
IID_IAudioClient = _guid("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2")
IID_IAudioClient2 = _guid("726778CD-F60A-4EDA-82DE-E47610CD78AA")
IID_IAudioCaptureClient = _guid("C8ADBD64-E71E-48A0-A4DE-185C395CD317")
IID_IAudioEndpointVolume = _guid("5CDF2C82-841E-4546-9722-0CF74078229A")
PKEY_Device_FriendlyName = PROPERTYKEY(_guid("A45C254E-DF1C-4EFD-8020-67D146A850E0"), 14)
SUBTYPE_IEEE_FLOAT = uuid.UUID("00000003-0000-0010-8000-00aa00389b71")
SUBTYPE_PCM = uuid.UUID("00000001-0000-0010-8000-00aa00389b71")

_ole32: Any = None
_kernel32: Any = None


def available() -> bool:
    return sys.platform.startswith("win")


def _dlls() -> tuple[Any, Any]:
    global _ole32, _kernel32
    if _ole32 is None:
        ole32 = ctypes.WinDLL("ole32")  # type: ignore[attr-defined]
        ole32.CoInitializeEx.argtypes = [c_void_p, c_uint32]
        ole32.CoInitializeEx.restype = c_long
        ole32.CoUninitialize.argtypes = []
        ole32.CoUninitialize.restype = None
        ole32.CoCreateInstance.argtypes = [POINTER(GUID), c_void_p, c_uint32, POINTER(GUID), POINTER(c_void_p)]
        ole32.CoCreateInstance.restype = c_long
        ole32.CoTaskMemFree.argtypes = [c_void_p]
        ole32.CoTaskMemFree.restype = None
        ole32.PropVariantClear.argtypes = [POINTER(PROPVARIANT)]
        ole32.PropVariantClear.restype = c_long
        kernel32 = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined]
        kernel32.QueryPerformanceCounter.argtypes = [POINTER(c_int64)]
        kernel32.QueryPerformanceFrequency.argtypes = [POINTER(c_int64)]
        _ole32, _kernel32 = ole32, kernel32
    return _ole32, _kernel32


def qpc_100ns() -> int:
    """Now on the clock WASAPI stamps its packets with (QueryPerformanceCounter, in 100 ns units)."""
    _, k = _dlls()
    count, freq = c_int64(), c_int64()
    k.QueryPerformanceCounter(byref(count))
    k.QueryPerformanceFrequency(byref(freq))
    return int(count.value * 10_000_000 // max(1, freq.value))


class _Com:
    """A raw COM interface pointer, its methods called by vtable slot."""

    _protos: dict[tuple[Any, ...], Any] = {}

    def __init__(self, ptr: c_void_p, what: str = "") -> None:
        self.ptr = ptr
        self.what = what

    def call(self, slot: int, argtypes: tuple[Any, ...], *args: Any, what: str = "") -> int:
        if not self.ptr:
            raise WasapiError(-2147467261, what or self.what)  # E_POINTER
        key = (slot, argtypes)
        proto = self._protos.get(key)
        if proto is None:
            proto = self._protos[key] = ctypes.WINFUNCTYPE(c_long, c_void_p, *argtypes)  # type: ignore[attr-defined]
        vtbl = ctypes.cast(self.ptr, POINTER(POINTER(c_void_p))).contents
        hr = int(proto(vtbl[slot])(self.ptr, *args))
        if hr < 0:
            raise WasapiError(hr, what or self.what)
        return hr

    def release(self) -> None:
        if self.ptr:
            vtbl = ctypes.cast(self.ptr, POINTER(POINTER(c_void_p))).contents
            ctypes.WINFUNCTYPE(c_uint32, c_void_p)(vtbl[2])(self.ptr)  # type: ignore[attr-defined]
            self.ptr = c_void_p()


def com_init() -> bool:
    """COM for this thread (multi-threaded). True when this call owns it (pair it with com_done)."""
    ole32, _ = _dlls()
    hr = int(ole32.CoInitializeEx(None, 0))
    return hr in (0, 1)  # S_OK, S_FALSE; RPC_E_CHANGED_MODE: the thread already has COM its own way


def com_done(owned: bool) -> None:
    if owned:
        _dlls()[0].CoUninitialize()


def _enumerator() -> _Com:
    ole32, _ = _dlls()
    p = c_void_p()
    hr = int(ole32.CoCreateInstance(byref(CLSID_MMDeviceEnumerator), None, CLSCTX_ALL, byref(IID_IMMDeviceEnumerator),
                                    byref(p)))
    if hr < 0:
        raise WasapiError(hr, "opening Windows' sound devices")
    return _Com(p, "MMDeviceEnumerator")


def _device_id(dev: _Com) -> str:
    ole32, _ = _dlls()
    p = c_void_p()
    dev.call(5, (POINTER(c_void_p),), byref(p), what="IMMDevice.GetId")
    try:
        return ctypes.wstring_at(p.value) if p.value else ""
    finally:
        ole32.CoTaskMemFree(p)


PKEY_Device_EnumeratorName = PROPERTYKEY(_guid("A45C254E-DF1C-4EFD-8020-67D146A850E0"), 24)  # USB, BTHENUM, HDAUDIO…
PKEY_DeviceInterface_FriendlyName = PROPERTYKEY(_guid("026E516E-B814-414B-83CD-856D6FEF4822"), 2)  # "desk mic OfficeCore Luna"


def _props(dev: _Com, *keys: PROPERTYKEY) -> list[str]:
    """String properties of one endpoint ("" where it has none)."""
    ole32, _ = _dlls()
    store = _Com(c_void_p(), "IPropertyStore")
    dev.call(4, (c_uint32, POINTER(c_void_p)), STGM_READ, byref(store.ptr), what="IMMDevice.OpenPropertyStore")
    out: list[str] = []
    try:
        for key in keys:
            pv = PROPVARIANT()
            try:
                store.call(5, (POINTER(PROPERTYKEY), POINTER(PROPVARIANT)), byref(key), byref(pv),
                           what="IPropertyStore.GetValue")
                out.append(ctypes.wstring_at(pv.ptr) if pv.vt == VT_LPWSTR and pv.ptr else "")
            except WasapiError:
                out.append("")
            finally:
                ole32.PropVariantClear(byref(pv))
    finally:
        store.release()
    return out


def _friendly_name(dev: _Com) -> str:
    return _props(dev, PKEY_Device_FriendlyName)[0]


@dataclass
class Endpoint:
    id: str
    name: str
    flow: str  # "render" (a speaker) | "capture" (a mic)
    default: bool = False
    # how it's connected, as Windows has it: "USB", "BTHENUM" (Bluetooth), "HDAUDIO" (a monitor), "INTELAUDIO"… The
    # desk speakerphone shows up twice when it's on USB and Bluetooth at once; only this tells the two apart
    bus: str = ""
    device: str = ""  # the device's own name, without "Speakers (…)": "desk mic OfficeCore Luna", "2- desk mic OfficeCore Luna"


def endpoints(flow: int = E_RENDER) -> list[Endpoint]:
    """The active endpoints of one direction, the default one marked. Call from a thread with COM (com_init)."""
    en = _enumerator()
    coll = _Com(c_void_p(), "IMMDeviceCollection")
    out: list[Endpoint] = []
    try:
        default_id = ""
        dflt = _Com(c_void_p(), "IMMDevice")
        try:
            en.call(4, (c_int, c_int, POINTER(c_void_p)), flow, E_CONSOLE, byref(dflt.ptr), what="GetDefaultAudioEndpoint")
            default_id = _device_id(dflt)
        except WasapiError:
            pass  # no default: nothing connected that way
        finally:
            dflt.release()
        en.call(3, (c_int, c_uint32, POINTER(c_void_p)), flow, DEVICE_STATE_ACTIVE, byref(coll.ptr),
                what="EnumAudioEndpoints")
        n = c_uint32()
        coll.call(3, (POINTER(c_uint32),), byref(n), what="IMMDeviceCollection.GetCount")
        for i in range(n.value):
            dev = _Com(c_void_p(), "IMMDevice")
            try:
                coll.call(4, (c_uint32, POINTER(c_void_p)), i, byref(dev.ptr), what="IMMDeviceCollection.Item")
                dev_id = _device_id(dev)
                name, bus, device = _props(dev, PKEY_Device_FriendlyName, PKEY_Device_EnumeratorName,
                                           PKEY_DeviceInterface_FriendlyName)
                out.append(Endpoint(dev_id, name, "render" if flow == E_RENDER else "capture", dev_id == default_id,
                                    bus.upper(), device))
            finally:
                dev.release()
    finally:
        coll.release()
        en.release()
    return out


def _open_device(name_part: str | None, flow: int) -> tuple[_Com, Endpoint]:
    """The endpoint whose name has ``name_part`` in it (case-insensitive), or the default one for None."""
    want = (name_part or "").lower()
    match = next((e for e in endpoints(flow) if (e.default if not want else want in e.name.lower())), None)
    if match is None:
        what = f"{'speaker' if flow == E_RENDER else 'mic'} named like {name_part!r}" if want else "default device"
        raise LookupError(f"Windows has no {what} connected")
    return _device_by_id(match.id), match


def _device_by_id(endpoint_id: str) -> _Com:
    """One endpoint by its Windows id (exact, unlike a name, which two devices can share)."""
    en = _enumerator()
    dev = _Com(c_void_p(), "IMMDevice")
    try:
        buf = ctypes.create_unicode_buffer(endpoint_id)
        en.call(5, (ctypes.c_wchar_p, POINTER(c_void_p)), ctypes.cast(buf, ctypes.c_wchar_p), byref(dev.ptr),
                what="IMMDeviceEnumerator.GetDevice")
    finally:
        en.release()
    return dev


@dataclass
class Format:
    rate: int
    channels: int
    bits: int
    is_float: bool

    @property
    def block(self) -> int:
        return self.channels * self.bits // 8


def _parse_format(ptr: int) -> Format:
    wfx = WAVEFORMATEX.from_address(ptr)
    tag, is_float = wfx.wFormatTag, wfx.wFormatTag == WAVE_FORMAT_IEEE_FLOAT
    if tag == WAVE_FORMAT_EXTENSIBLE and wfx.cbSize >= 22:
        ext = WAVEFORMATEXTENSIBLE.from_address(ptr)
        is_float = uuid.UUID(bytes_le=bytes(ext.SubFormat)) == SUBTYPE_IEEE_FLOAT
    return Format(int(wfx.nSamplesPerSec), int(wfx.nChannels), int(wfx.wBitsPerSample), is_float)


def to_float(raw: bytes, fmt: Format) -> np.ndarray:
    """A packet's bytes as float32 frames × channels."""
    if fmt.is_float and fmt.bits == 32:
        x = np.frombuffer(raw, dtype=np.float32)
    elif fmt.bits == 16:
        x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif fmt.bits == 32:
        x = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    elif fmt.bits == 24:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
        v = (b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16))
        v = np.where(v & 0x800000, v - 0x1000000, v)
        x = v.astype(np.float32) / 8388608.0
    else:
        raise ValueError(f"unsupported sample format: {fmt.bits}-bit")
    return x.reshape(-1, max(1, fmt.channels))


class Capture:
    """Shared-mode capture from one endpoint: ``loopback=True`` on a speaker hears what Windows plays there; False on
    a mic is a plain recording. Packets come with the QPC time (100 ns) of their first frame. Poll ``read()`` from the
    thread that called ``open()`` (or any thread with COM)."""

    def __init__(self, name_part: str | None = None, loopback: bool = True, buffer_s: float = 0.2,
                 endpoint_id: str | None = None, raw: bool = False) -> None:
        self.name_part = name_part
        self.raw = raw  # a mic without Windows' processing (noise suppression gates steady test noise to silence)
        self.loopback = loopback
        self.buffer_s = buffer_s
        self.endpoint_id = endpoint_id  # exact: wins over the name
        self.endpoint: Endpoint | None = None
        self.format: Format | None = None
        self._dev: _Com | None = None
        self._client: _Com | None = None
        self._cap: _Com | None = None
        self.discontinuities = 0
        self.stream_latency_s = 0.0

    def open(self) -> Capture:
        try:
            return self._open()
        except Exception:
            self.close()  # a half-opened device keeps its handles until it's let go
            raise

    def _open(self) -> Capture:
        flow = E_RENDER if self.loopback else E_CAPTURE
        if self.endpoint_id:
            dev = _device_by_id(self.endpoint_id)
            self.endpoint = Endpoint(self.endpoint_id, _friendly_name(dev), "render" if self.loopback else "capture")
        else:
            dev, self.endpoint = _open_device(self.name_part, flow)
        self._dev = dev
        client = _Com(c_void_p(), "IAudioClient")
        iid = IID_IAudioClient2 if self.raw else IID_IAudioClient
        dev.call(3, (POINTER(GUID), c_uint32, c_void_p, POINTER(c_void_p)), byref(iid), CLSCTX_ALL, None,
                 byref(client.ptr), what="IMMDevice.Activate(IAudioClient)")
        self._client = client
        if self.raw:  # AudioClientProperties {cbSize, bIsOffload, eCategory, Options = RAW}
            props = (c_uint32 * 4)(16, 0, 0, 1)
            client.call(16, (c_void_p,), ctypes.cast(props, c_void_p), what="IAudioClient2.SetClientProperties")
        pwfx = c_void_p()
        client.call(8, (POINTER(c_void_p),), byref(pwfx), what="IAudioClient.GetMixFormat")
        ole32, _ = _dlls()
        try:
            self.format = _parse_format(int(pwfx.value or 0))
            flags = AUDCLNT_STREAMFLAGS_LOOPBACK if self.loopback else 0
            client.call(3, (c_int, c_uint32, c_int64, c_int64, c_void_p, c_void_p), AUDCLNT_SHAREMODE_SHARED, flags,
                        int(self.buffer_s * 10_000_000), 0, pwfx, None, what="IAudioClient.Initialize")
        finally:
            ole32.CoTaskMemFree(pwfx)
        lat = c_int64()
        try:
            client.call(5, (POINTER(c_int64),), byref(lat), what="IAudioClient.GetStreamLatency")
            self.stream_latency_s = lat.value / 10_000_000  # what the driver says it adds (a mic's own delay)
        except WasapiError:
            self.stream_latency_s = 0.0
        cap = _Com(c_void_p(), "IAudioCaptureClient")
        client.call(14, (POINTER(GUID), POINTER(c_void_p)), byref(IID_IAudioCaptureClient), byref(cap.ptr),
                    what="IAudioClient.GetService(IAudioCaptureClient)")
        self._cap = cap
        client.call(10, (), what="IAudioClient.Start")
        return self

    def read(self) -> list[tuple[np.ndarray, int]]:
        """Every packet waiting now: (float32 frames × channels, QPC time of its first frame in 100 ns)."""
        if self._cap is None or self.format is None:
            return []
        cap, fmt = self._cap, self.format
        out: list[tuple[np.ndarray, int]] = []
        size = c_uint32()
        cap.call(5, (POINTER(c_uint32),), byref(size), what="GetNextPacketSize")
        while size.value:
            data, frames, flags, devpos, qpc = c_void_p(), c_uint32(), c_uint32(), c_uint64(), c_uint64()
            cap.call(3, (POINTER(c_void_p), POINTER(c_uint32), POINTER(c_uint32), POINTER(c_uint64), POINTER(c_uint64)),
                     byref(data), byref(frames), byref(flags), byref(devpos), byref(qpc), what="GetBuffer")
            n = frames.value
            try:
                if flags.value & AUDCLNT_BUFFERFLAGS_DATA_DISCONTINUITY:
                    self.discontinuities += 1
                if flags.value & AUDCLNT_BUFFERFLAGS_SILENT or not data.value:
                    x = np.zeros((n, fmt.channels), np.float32)
                else:
                    x = to_float(ctypes.string_at(data.value, n * fmt.block), fmt).copy()
            finally:
                cap.call(4, (c_uint32,), n, what="ReleaseBuffer")
            out.append((x, int(qpc.value)))
            cap.call(5, (POINTER(c_uint32),), byref(size), what="GetNextPacketSize")
        return out

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.call(11, (), what="IAudioClient.Stop")
            except WasapiError:
                pass
        for part in (self._cap, self._client, self._dev):
            if part is not None:
                part.release()
        self._cap = self._client = self._dev = None


IID_IAudioRenderClient = _guid("F294ACFC-3146-4483-A7BF-ADDCA7C260E2")


def from_float(x: np.ndarray, fmt: Format) -> bytes:
    """float32 frames × 2 (stereo) as one packet in the device's own format: mono devices get the average, devices
    with more channels get the stereo pair in their first two and silence in the rest."""
    x = np.asarray(x, dtype=np.float32)
    if x.ndim == 1:
        x = x[:, None]
    ch = max(1, fmt.channels)
    if ch == 1:
        y = x.mean(axis=1, keepdims=True)
    elif x.shape[1] >= ch:
        y = x[:, :ch]
    else:
        y = np.zeros((len(x), ch), np.float32)
        y[:, :x.shape[1]] = x
        if x.shape[1] == 1:
            y[:, 1] = x[:, 0]
    y = np.clip(y, -1.0, 1.0)
    if fmt.is_float and fmt.bits == 32:
        return np.ascontiguousarray(y, dtype=np.float32).tobytes()
    if fmt.bits == 16:
        return (y * 32767.0).astype(np.int16).tobytes()
    if fmt.bits == 32:
        return (y * 2147483647.0).astype(np.int32).tobytes()
    raise ValueError(f"unsupported output format: {fmt.bits}-bit")


class Render:
    """A shared-mode output stream on one speaker, fed by polling: ``free()`` says how many frames fit, ``write()``
    queues them, ``queued()`` says how many are still waiting to play. Knowing exactly what's queued is what lets the
    surround relay line each speaker up to the millisecond."""

    def __init__(self, endpoint_id: str, buffer_s: float = 0.1) -> None:
        self.endpoint_id = endpoint_id
        self.buffer_s = buffer_s
        self.format: Format | None = None
        self.buffer_frames = 0
        self.stream_latency_s = 0.0
        self._dev: _Com | None = None
        self._client: _Com | None = None
        self._render: _Com | None = None

    def open(self) -> Render:
        try:
            return self._open()
        except Exception:
            self.close()  # a half-opened device keeps its handles until it's let go
            raise

    def _open(self) -> Render:
        dev = self._dev = _device_by_id(self.endpoint_id)
        client = _Com(c_void_p(), "IAudioClient")
        dev.call(3, (POINTER(GUID), c_uint32, c_void_p, POINTER(c_void_p)), byref(IID_IAudioClient), CLSCTX_ALL, None,
                 byref(client.ptr), what="IMMDevice.Activate(IAudioClient)")
        self._client = client
        pwfx = c_void_p()
        client.call(8, (POINTER(c_void_p),), byref(pwfx), what="IAudioClient.GetMixFormat")
        ole32, _ = _dlls()
        try:
            self.format = _parse_format(int(pwfx.value or 0))
            client.call(3, (c_int, c_uint32, c_int64, c_int64, c_void_p, c_void_p), AUDCLNT_SHAREMODE_SHARED, 0,
                        int(self.buffer_s * 10_000_000), 0, pwfx, None, what="IAudioClient.Initialize")
        finally:
            ole32.CoTaskMemFree(pwfx)
        n, lat = c_uint32(), c_int64()
        client.call(4, (POINTER(c_uint32),), byref(n), what="IAudioClient.GetBufferSize")
        client.call(5, (POINTER(c_int64),), byref(lat), what="IAudioClient.GetStreamLatency")
        self.buffer_frames, self.stream_latency_s = int(n.value), lat.value / 10_000_000
        render = _Com(c_void_p(), "IAudioRenderClient")
        client.call(14, (POINTER(GUID), POINTER(c_void_p)), byref(IID_IAudioRenderClient), byref(render.ptr),
                    what="IAudioClient.GetService(IAudioRenderClient)")
        self._render = render
        self.write(np.zeros((self.buffer_frames // 2, 2), np.float32))  # a little silence first: no start-up click
        client.call(10, (), what="IAudioClient.Start")
        return self

    def queued(self) -> int:
        """Frames written but not yet played."""
        if self._client is None:
            return 0
        pad = c_uint32()
        self._client.call(6, (POINTER(c_uint32),), byref(pad), what="IAudioClient.GetCurrentPadding")
        return int(pad.value)

    def free(self) -> int:
        return max(0, self.buffer_frames - self.queued())

    def write(self, x: np.ndarray) -> int:
        """Queue stereo float32 frames (as many as fit); returns how many were taken."""
        if self._render is None or self.format is None:
            return 0
        n = min(len(x), self.free())
        if n <= 0:
            return 0
        data = c_void_p()
        self._render.call(3, (c_uint32, POINTER(c_void_p)), n, byref(data), what="IAudioRenderClient.GetBuffer")
        raw = from_float(x[:n], self.format)
        ctypes.memmove(data.value, raw, len(raw))
        self._render.call(4, (c_uint32, c_uint32), n, 0, what="IAudioRenderClient.ReleaseBuffer")
        return n

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.call(11, (), what="IAudioClient.Stop")
            except WasapiError:
                pass
        for part in (self._render, self._client, self._dev):
            if part is not None:
                part.release()
        self._render = self._client = self._dev = None


class Volume:
    """One speaker's volume as Windows has it, kept open so reading it each second costs microseconds: the slider
    (0-1), its level in dB, muted, and whether the device does the volume itself (Bluetooth absolute volume: then a
    loopback capture is at full scale). Reads only; nothing here sets a volume or a mute."""

    def __init__(self, name_part: str | None = None, endpoint_id: str | None = None) -> None:
        if endpoint_id:
            self._dev = _device_by_id(endpoint_id)
            self.endpoint = Endpoint(endpoint_id, _friendly_name(self._dev), "render")
        else:
            self._dev, self.endpoint = _open_device(name_part, E_RENDER)
        self._vol = _Com(c_void_p(), "IAudioEndpointVolume")
        try:
            self._dev.call(3, (POINTER(GUID), c_uint32, c_void_p, POINTER(c_void_p)), byref(IID_IAudioEndpointVolume),
                           CLSCTX_ALL, None, byref(self._vol.ptr), what="IMMDevice.Activate(IAudioEndpointVolume)")
            hw = c_uint32()
            try:
                self._vol.call(19, (POINTER(c_uint32),), byref(hw), what="QueryHardwareSupport")
            except WasapiError:
                hw.value = 0
            self.hardware = bool(hw.value & ENDPOINT_HARDWARE_SUPPORT_VOLUME)
        except Exception:
            self.close()
            raise

    def read(self) -> dict[str, Any]:
        scalar, db, muted = c_float(), c_float(), c_int()
        self._vol.call(9, (POINTER(c_float),), byref(scalar), what="GetMasterVolumeLevelScalar")
        self._vol.call(8, (POINTER(c_float),), byref(db), what="GetMasterVolumeLevel")
        self._vol.call(15, (POINTER(c_int),), byref(muted), what="GetMute")
        return {"name": self.endpoint.name, "scalar": round(float(scalar.value), 4), "db": round(float(db.value), 2),
                "muted": bool(muted.value), "hardware": self.hardware}

    def close(self) -> None:
        self._vol.release()
        self._dev.release()


def endpoint_volume(name_part: str | None = None) -> dict[str, Any]:
    """One look at a speaker's volume (see Volume)."""
    v = Volume(name_part)
    try:
        return v.read()
    finally:
        v.close()


def audio_thread_priority() -> bool:
    """This thread joins Windows' multimedia scheduler as audio (MMCSS "Audio"), so a busy PC can't starve the
    relay into clicks. False if Windows wouldn't (then it runs at normal priority)."""
    try:
        avrt = ctypes.WinDLL("avrt")  # type: ignore[attr-defined]
        avrt.AvSetMmThreadCharacteristicsW.argtypes = [ctypes.c_wchar_p, POINTER(c_uint32)]
        avrt.AvSetMmThreadCharacteristicsW.restype = c_void_p
        task = c_uint32()
        return bool(avrt.AvSetMmThreadCharacteristicsW("Audio", byref(task)))
    except (OSError, AttributeError):
        return False


def process_above_normal() -> bool:
    """Windows' ABOVE_NORMAL class for this process, as Basil's own ``serve`` has. With a game using nine cores the tablet's packets left the PC up to 310 ms late. False if Windows says no."""
    try:
        kernel = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined]  # its own copy: argtypes set here stay here
        kernel.GetCurrentProcess.restype = c_void_p  # handles are pointer-sized
        kernel.SetPriorityClass.argtypes = [c_void_p, c_uint32]
        kernel.SetPriorityClass.restype = c_int
        return bool(kernel.SetPriorityClass(kernel.GetCurrentProcess(), 0x00008000))
    except (OSError, AttributeError):
        return False


def describe() -> dict[str, Any]:
    """Every active speaker and mic, for a quick look (python -m basil.wasapi)."""
    owned = com_init()
    try:
        return {"speakers": [vars(e) | {"id": e.id[-12:]} for e in endpoints(E_RENDER)],
                "mics": [vars(e) | {"id": e.id[-12:]} for e in endpoints(E_CAPTURE)]}
    finally:
        com_done(owned)


if __name__ == "__main__":  # pragma: no cover - a look at the real PC
    import json

    print(json.dumps(describe(), indent=2))
