"""Music on the Edifier, for real: makes one speaker Windows' default for sound and music, then looks at Windows'
own sound sessions to see where an app's sound actually comes out.

Dec 14, 9:57: the G321 headset dropped off Bluetooth, Windows made the LG monitor its default speaker, and Spotify on
this PC played out of the monitor while Basil said "on the Edifier". Spotify plays wherever Windows' default is, so
when the user asks for the Edifier and it's connected, it becomes the default for the console and multimedia roles. The
communications role is never touched: that one is Basil's own voice on the EMEET.

Windows' per-app route (AudioPolicyConfig.SetPersistedDefaultAudioEndpoint) answered 0x80070057 on build 26300, so
this sets the default for every app.
shortcut: the whole PC's sound moves with the music, upgrade to a per-app route when Windows takes that call again.

Run in its own process (``python -m basil.audioroute EDIFIER spotify`` prints one JSON line), like the surround
relay: IPolicyConfig is undocumented, and a COM fault here must never take Basil down. Plays no sound.
"""
from __future__ import annotations

import ctypes
import json
import os
import sys
import time
from ctypes import POINTER, byref, c_int, c_uint32, c_void_p, c_wchar_p
from typing import Any

from . import wasapi

CLSID_PolicyConfigClient = wasapi._guid("870AF99C-171D-4F9E-AF0D-E63DF40C2BC9")
IID_IPolicyConfig = wasapi._guid("F8679F50-850A-41CF-9C72-430F290290C8")
IID_IAudioSessionManager2 = wasapi._guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F")
IID_IAudioSessionControl2 = wasapi._guid("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D")
ROLES = (0, 1)  # console and multimedia. Never 2, communications: that's Basil's EMEET
SESSION_ACTIVE = 1  # AudioSessionStateActive: sound is coming out of it right now
SET_DEFAULT_SLOT = 13  # IPolicyConfig: IUnknown's three, ten format and property methods, then SetDefaultEndpoint
LOOK_EVERY_S = 0.5


def endpoints() -> list[wasapi.Endpoint]:
    return wasapi.endpoints(wasapi.E_RENDER)


def _policy() -> Any:
    ole32, _ = wasapi._dlls()
    policy = wasapi._Com(c_void_p(), "IPolicyConfig")
    hr = int(ole32.CoCreateInstance(byref(CLSID_PolicyConfigClient), None, wasapi.CLSCTX_ALL, byref(IID_IPolicyConfig),
                                    byref(policy.ptr)))
    if hr < 0:
        raise wasapi.WasapiError(hr, "opening Windows' sound policy")
    return policy


def set_default(endpoint_id: str) -> None:
    """Make one speaker Windows' default for sound and music (what the Sound settings' "Default device" does)."""
    policy = _policy()
    try:
        for role in ROLES:
            policy.call(SET_DEFAULT_SLOT, (c_wchar_p, c_int), endpoint_id, role, what="IPolicyConfig.SetDefaultEndpoint")
    finally:
        policy.release()


def sessions() -> list[dict[str, Any]]:
    """Every sound session on every working speaker: {"endpoint": its name, "pid", "active": sound coming out now}."""
    out: list[dict[str, Any]] = []
    activate = (POINTER(wasapi.GUID), c_uint32, c_void_p, POINTER(c_void_p))
    for ep in endpoints():
        dev = wasapi._device_by_id(ep.id)
        manager = wasapi._Com(c_void_p(), "IAudioSessionManager2")
        listed = wasapi._Com(c_void_p(), "IAudioSessionEnumerator")
        try:
            dev.call(3, activate, byref(IID_IAudioSessionManager2), wasapi.CLSCTX_ALL, None, byref(manager.ptr),
                     what="IMMDevice.Activate(IAudioSessionManager2)")
            manager.call(5, (POINTER(c_void_p),), byref(listed.ptr), what="GetSessionEnumerator")
            count = c_int()
            listed.call(3, (POINTER(c_int),), byref(count), what="IAudioSessionEnumerator.GetCount")
            for i in range(count.value):
                control = wasapi._Com(c_void_p(), "IAudioSessionControl")
                control2 = wasapi._Com(c_void_p(), "IAudioSessionControl2")
                try:
                    listed.call(4, (c_int, POINTER(c_void_p)), i, byref(control.ptr), what="GetSession")
                    control.call(0, (POINTER(wasapi.GUID), POINTER(c_void_p)), byref(IID_IAudioSessionControl2),
                                 byref(control2.ptr), what="QueryInterface(IAudioSessionControl2)")
                    state, pid = c_int(), c_uint32()
                    control2.call(3, (POINTER(c_int),), byref(state), what="GetState")
                    control2.call(14, (POINTER(c_uint32),), byref(pid), what="GetProcessId")
                    out.append({"endpoint": ep.name, "pid": int(pid.value), "active": state.value == SESSION_ACTIVE})
                except wasapi.WasapiError:
                    continue  # a session that ended while it was read
                finally:
                    control2.release()
                    control.release()
        except wasapi.WasapiError:
            continue  # a speaker that went away mid-look
        finally:
            listed.release()
            manager.release()
            dev.release()
    return out


def process_name(pid: int) -> str:
    """The program behind a process id, lower case ("spotify.exe"), or "" when Windows won't say."""
    k = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined]
    k.OpenProcess.restype = c_void_p
    k.OpenProcess.argtypes = [c_uint32, c_int, c_uint32]
    k.QueryFullProcessImageNameW.argtypes = [c_void_p, c_uint32, c_wchar_p, POINTER(c_uint32)]
    k.CloseHandle.argtypes = [c_void_p]
    handle = k.OpenProcess(0x1000, 0, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf, size = ctypes.create_unicode_buffer(520), c_uint32(520)
        return os.path.basename(buf.value).lower() if k.QueryFullProcessImageNameW(handle, 0, buf, byref(size)) else ""
    finally:
        k.CloseHandle(handle)


def ensure(speaker: str, app: str = "spotify", wait_s: float = 4.0, io: Any = None, sleep: Any = time.sleep) -> dict[str, Any]:
    """Make the speaker named like ``speaker`` the default for sound and music if it's connected and isn't already,
    then look (for up to ``wait_s``: a stream takes a moment to move) at which speakers ``app``'s sound is coming out
    of. {"speaker": its Windows name or "", "was_default", "set", "playing_on": [speaker names], "error"}."""
    io = io or sys.modules[__name__]
    out: dict[str, Any] = {"speaker": "", "was_default": False, "set": False, "playing_on": [], "error": ""}
    ep = next((e for e in io.endpoints() if speaker.lower() in e.name.lower()), None)
    if ep is None:
        out["error"] = "not connected"
    else:
        out["speaker"], out["was_default"] = ep.name, bool(ep.default)
        if not ep.default:
            try:
                io.set_default(ep.id)
                out["set"] = True
            except OSError as exc:
                out["error"] = f"Windows refused the default: {exc}"
    waited = 0.0
    while True:
        cache: dict[int, str] = {}
        on = sorted({s["endpoint"] for s in io.sessions()
                     if s["active"] and app.lower() in cache.setdefault(s["pid"], io.process_name(s["pid"]))})
        out["playing_on"] = on
        if (ep.name in on if ep is not None else bool(on)) or waited >= wait_s:
            return out
        sleep(LOOK_EVERY_S)
        waited += LOOK_EVERY_S


async def route(speaker: str, app: str = "spotify", run: Any = None) -> dict[str, Any]:
    """``ensure`` in its own short process, from Basil. Never raises: what went wrong is in "error"."""
    if run is None:
        from .presence import output_of as run
    try:
        out = await run([sys.executable, "-m", "basil.audioroute", speaker, app], 20)
        data = json.loads(out.decode("utf-8", "replace").strip().splitlines()[-1])
        if not isinstance(data, dict):
            raise ValueError("not an answer")
        return data
    except Exception as exc:  # noqa: BLE001 - no reading: the caller says it couldn't check
        return {"speaker": "", "was_default": False, "set": False, "playing_on": [],
                "error": f"couldn't read Windows' sound ({type(exc).__name__})"}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or not wasapi.available():
        print(json.dumps({"speaker": "", "was_default": False, "set": False, "playing_on": [],
                          "error": "usage: python -m basil.audioroute SPEAKER [APP] (Windows only)"}))
        return 2
    owned = wasapi.com_init()
    try:
        print(json.dumps(ensure(args[0], args[1] if len(args) > 1 else "spotify")))
    except Exception as exc:  # noqa: BLE001 - one line out, whatever happened
        print(json.dumps({"speaker": "", "was_default": False, "set": False, "playing_on": [],
                          "error": f"{type(exc).__name__}: {exc}"[:200]}))
        return 1
    finally:
        wasapi.com_done(owned)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
