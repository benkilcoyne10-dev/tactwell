"""Bluetooth on Basil's PC (Windows): what's paired and connected, battery levels, the radio, and whether the user's phone
is in range. Read from Windows' own device properties through PowerShell (nothing to install); the radio is switched
through Windows.Devices.Radios. The user: "Add bluetooth to BASIL", know my devices, know I'm home by my
phone, talk through Bluetooth audio, Basil in the truck.

What it gives Basil:
- "Basil, what's on Bluetooth?" answered in code: the radio, what's connected, battery levels.
- A heads-up tile when a device in use runs low (20% or under), until it's charged again.
- Presence: The user's phone connected to this PC counts as home (Presence.bt_near_fn). Positive only: a dropped link
  never means away, since the phone may just be across the house.
- The Systems roll-call line, and which Bluetooth speaker or headset Windows is playing through.
- "Turn Bluetooth off / on": The user only (chat, voice, the HUD), never staff, skills or Basil's own turns.

A device's MAC address stays inside this module (it's the merge key); nothing shows or sends it.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import shutil
import sys
import time
from datetime import datetime, timezone
from typing import Any

from .presence import output_of

log = logging.getLogger(__name__)

SCAN_EVERY_S = 120
LOW_PCT = 20          # a device at or under this, and in use, gets a heads-up
IN_USE_S = 24 * 3600  # "in use": connected now, or within the last day
PHONE_KEY = "bluetooth.phone"  # the paired phone that counts as the user's (set when there's more than one)
PERSON_SOURCES = {"chat", "voice", "hud", "cli", "user"}

# Windows device property keys (DEVPKEY_*): connected, battery %, last connected, class of device
_KEYS = {
    "connected": "{83DA6326-97A6-4088-9453-A1923F573B29} 15",
    "battery": "{104EA319-6EE2-4701-BD47-8DDBF425BBE5} 2",
    "last": "{2BD67D8B-8BEB-48D5-87E0-6CDA3428040A} 11",
    "cod": "{2BD67D8B-8BEB-48D5-87E0-6CDA3428040A} 10",
}

_RADIO_PS = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and
  $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [type]$t) { $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); $null = $task.Wait(8000); $task.Result }
[Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
$radios = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
$bt = $radios | Where-Object { $_.Kind -eq 'Bluetooth' } | Select-Object -First 1
"""

_SCAN_PS = r"""
$ErrorActionPreference = 'SilentlyContinue'
$keys = @('%s', '%s', '%s', '%s')
$devices = @()
foreach ($d in (Get-PnpDevice -Class Bluetooth | Where-Object { $_.InstanceId -match '^(BTHENUM\\DEV_|BTHLE\\DEV_)' })) {
  $p = @{}
  foreach ($row in (Get-PnpDeviceProperty -InstanceId $d.InstanceId -KeyName $keys)) { $p[$row.KeyName] = $row.Data }
  # PowerShell hands the keys it knows back under their names, the rest as GUID + id
  $last = $p[$keys[2]]; if (-not $last) { $last = $p['DEVPKEY_Bluetooth_LastConnectedTime'] }
  $cod = $p[$keys[3]]; if (-not $cod) { $cod = $p['DEVPKEY_Bluetooth_ClassOfDevice'] }
  $devices += [pscustomobject]@{
    name = $d.FriendlyName; mac = ($d.InstanceId -replace '^.*?DEV_([0-9A-Fa-f]{12}).*$', '$1'); le = ($d.InstanceId -like 'BTHLE*')
    connected = [bool]$p[$keys[0]]; battery = $p[$keys[1]]; cod = $cod
    last = $(if ($last) { ([datetime]$last).ToUniversalTime().ToString('o') } else { $null })
  }
}
# every working sound endpoint ("Speakers (desk speaker D12)"; a Bluetooth one carries no BTHENUM in its id, so Basil
# matches names), and the one Windows plays through by default
$endpoints = @(Get-PnpDevice -Class AudioEndpoint -PresentOnly | Where-Object { $_.Status -eq 'OK' })
$audio = @($endpoints | ForEach-Object { $_.FriendlyName })
$defaultOut = ''
try {
  [Windows.Media.Devices.MediaDevice,Windows.Media.Devices,ContentType=WindowsRuntime] | Out-Null
  $id = [string][Windows.Media.Devices.MediaDevice]::GetDefaultAudioRenderId([Windows.Media.Devices.AudioDeviceRole]::Default)
  $ep = $endpoints | Where-Object { $id -and $id.ToUpper().Contains(($_.InstanceId -replace '^.*\\', '').ToUpper()) } | Select-Object -First 1
  if ($ep) { $defaultOut = $ep.FriendlyName }
} catch {}
%s
$state = if ($bt) { [string]$bt.State } else { 'none' }
[pscustomobject]@{ radio = $state; devices = $devices; audio = $audio; default_out = $defaultOut } | ConvertTo-Json -Depth 4 -Compress
""" % (_KEYS["connected"], _KEYS["battery"], _KEYS["last"], _KEYS["cod"], _RADIO_PS)

_SET_PS = _RADIO_PS + r"""
if (-not $bt) { 'none'; exit }
$null = Await ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus])
$want = [Windows.Devices.Radios.RadioState]::%s
[string](Await ($bt.SetStateAsync($want)) ([Windows.Devices.Radios.RadioAccessStatus]))
"""

# class of device: major classes (bits 8-12) that matter here
_MAJOR = {1: "computer", 2: "phone", 4: "audio", 5: "input", 7: "wearable", 9: "health"}
def _configured_names() -> list[str]:
    """The desk mic and desk speaker names from .env (BASIL_DESK_MIC / BASIL_DESK_SPEAKER), read when this loads."""
    from basil.devices import desk_mic_name, desk_speaker_name
    return [n for n in (desk_mic_name(), desk_speaker_name()) if n]


_NAME_KINDS = [
    (re.compile(r"\b(mouse|keyboard|controller|gamepad|trackpad|harpoon|mx master|xbox|dualsense|joy-?con)\b", re.I), "input"),
    (re.compile(r"\b(buds?|pods|headphones?|headset|earbuds?|speaker|soundbar|bose|jbl|sony|beats|anker|soundcore|luna|desk mic|desk speaker)\b|" + "|".join(re.escape(n) for n in _configured_names()), re.I), "audio"),
    (re.compile(r"\b(pixel|iphone|galaxy|phone|oneplus|moto)\b", re.I), "phone"),
    (re.compile(r"\b(watch|garmin|forerunner|fenix|venu|instinct|band|ring|whoop)\b", re.I), "wearable"),
    (re.compile(r"\b(car|truck|ford|chevy|toyota|ram|sync|uconnect|carplay|android auto)\b", re.I), "car"),
]


_NOT_FOR_MUSIC = re.compile(r"headset|headphones?|buds?|pods|emeet|luna|\bg\d{3}\b", re.I)  # G321: the user's gaming headset


def kind_of(name: str, cod: Any = None) -> str:
    """phone | audio | input | wearable | car | computer | health | other, from the class of device when Windows has
    it (classic Bluetooth), else from the name (Bluetooth LE devices carry no class)."""
    try:
        major = (int(cod) >> 8) & 0x1F if cod not in (None, "") else 0
    except (TypeError, ValueError):
        major = 0
    if major in _MAJOR:
        return _MAJOR[major]
    for rx, kind in _NAME_KINDS:
        if rx.search(name or ""):
            return kind
    return "other"


def _when(value: Any) -> float | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp() if value else None
    except ValueError:
        return None


def parse(raw: dict[str, Any] | None) -> dict[str, Any]:
    """The scan as Basil uses it. One paired device can show up twice (its classic and its LE side, a Pixel does):
    they merge by address, else by name; connected if either side is; the freshest battery and last-connected."""
    raw = raw or {}
    merged: dict[str, dict[str, Any]] = {}
    rows = raw.get("devices") or []
    for d in rows if isinstance(rows, list) else [rows]:
        name = str(d.get("name") or "").strip()
        if not name:
            continue
        key = name.lower()
        cur = merged.setdefault(key, {"name": name, "kind": "other", "connected": False, "battery": None, "last": None,
                                      "_cod": None})
        cur["connected"] = cur["connected"] or bool(d.get("connected"))
        if isinstance(d.get("battery"), (int, float)) and 0 <= d["battery"] <= 100:
            cur["battery"] = int(d["battery"])
        last = _when(d.get("last"))
        if last and (cur["last"] is None or last > cur["last"]):
            cur["last"] = last
        if d.get("cod") not in (None, "", 0):
            cur["_cod"] = d.get("cod")
    devices = []
    for d in merged.values():
        d["kind"] = kind_of(d["name"], d.pop("_cod"))
        devices.append(d)
    devices.sort(key=lambda d: (not d["connected"], -(d["last"] or 0)))
    endpoints = raw.get("audio") or []
    endpoints = [str(a) for a in (endpoints if isinstance(endpoints, list) else [endpoints]) if a]
    # the Bluetooth ones: endpoints named after a connected Bluetooth speaker or headset ("Speakers (desk speaker D12)")
    on_air = [d["name"].lower() for d in devices if d["connected"] and d["kind"] == "audio"]
    audio = [e for e in endpoints if any(n in e.lower() for n in on_air)]
    radio = str(raw.get("radio") or "none").lower()
    return {"radio": radio if radio in ("on", "off", "disabled", "none") else "unknown", "devices": devices,
            "audio": audio, "default_out": str(raw.get("default_out") or "")}


def _ago(ts: float | None, now: float) -> str:
    if not ts:
        return ""
    s = max(0.0, now - ts)
    if s < 3600:
        return f"{int(s // 60)} min ago"
    if s < 86400:
        return f"{int(s // 3600)} h ago"
    return f"{int(s // 86400)} d ago"


class Bluetooth:
    """The PC's Bluetooth, scanned every two minutes in the background (and on demand)."""

    _exe: str | None = None  # found once: searching PATH on the loop stalled it 115-130 ms (Dec 12)

    def __init__(self, db: Any = None, bus: Any = None, clock: Any = None, runner: Any = None, platform: str = sys.platform,
                 time_fn: Any = time.time) -> None:
        self.db, self.bus, self.clock = db, bus, clock
        self._runner = runner  # for tests: async (script) -> stdout
        self.platform = platform
        self._time = time_fn
        self.snap: dict[str, Any] = {"radio": "unknown", "devices": [], "audio": []}
        self.scanned_at: float | None = None
        self.error = ""
        self._task: asyncio.Task[Any] | None = None
        self._lock = asyncio.Lock()
        self.enabled: Any = lambda: True  # the app ties this to the optional-integration switch

    @property
    def available(self) -> bool:
        return self.platform.startswith("win")

    # ------------------------------------------------------------------ reading
    async def _ps(self, script: str, timeout: float = 25) -> str:
        if self._runner is not None:
            return await self._runner(script)
        if self._exe is None:  # searching PATH is slow: off the event loop
            self._exe = await asyncio.to_thread(lambda: shutil.which("powershell") or shutil.which("pwsh"))
        exe = self._exe
        if exe is None:
            raise RuntimeError("PowerShell isn't available")
        encoded = base64.b64encode(script.encode("utf-16-le")).decode()
        # started on a worker thread (presence.output_of): creating a process on the loop stalls the voice. A scan that
        # overruns is killed, and there's no console flash.
        out = await output_of([exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                               "-EncodedCommand", encoded], timeout)
        return out.decode("utf-8", errors="replace").strip()

    async def scan(self) -> dict[str, Any]:
        if not self.enabled():
            return self.snap
        if not self.available:
            self.error = "Bluetooth is read on Windows only"
            return self.snap
        async with self._lock:
            before = {d["name"]: d["connected"] for d in self.snap["devices"]}
            speaker_before = (self.speaker() or {}).get("name")  # what sound played through until now
            try:
                out = await self._ps(_SCAN_PS)
                if "{" not in out:  # nothing came back: keep the last good one, or a speaker's return goes unseen
                    raise ValueError("the scan returned nothing")
                self.snap = parse(json.loads(out[out.find("{"):]))
                self.scanned_at, self.error = self._time(), ""
            except Exception as exc:  # noqa: BLE001 - a failed scan keeps the last good one
                self.error = f"couldn't read Bluetooth: {exc}"[:160]
                log.debug("bluetooth scan failed", exc_info=True)
                return self.snap
            changed = [d for d in self.snap["devices"] if d["name"] in before and before[d["name"]] != d["connected"]]
            if changed and self.bus is not None:
                await self.bus.publish("bluetooth.changed", {"devices": [{"name": d["name"], "connected": d["connected"],
                                                                          "kind": d["kind"]} for d in changed],
                                                             "speaker_before": speaker_before,
                                                             "default_out": self.snap.get("default_out", "")})
            return self.snap

    async def ensure(self, max_age: float = 60) -> dict[str, Any]:
        if self.scanned_at is None or self._time() - self.scanned_at > max_age:
            await self.scan()
        return self.snap

    # ------------------------------------------------------------------ what Basil makes of it
    def connected(self) -> list[dict[str, Any]]:
        return [d for d in self.snap["devices"] if d["connected"]]

    def speaker(self) -> dict[str, Any] | None:
        """The Bluetooth speaker or headset Windows is playing through right now (connected, and the default output),
        e.g. the main speaker D12 on the user's desk: Basil's own voice and this PC's Spotify go there. None when sound comes out
        of the PC itself."""
        out = str(self.snap.get("default_out") or "").lower()
        if not out:
            return None
        spk = next((d for d in self.connected() if d["kind"] == "audio" and d["name"].lower() in out), None)
        if spk is not None:
            self._last_speaker = (str(spk["name"]), self._time())
        return spk

    def music_speaker(self) -> dict[str, Any] | None:
        """The speaker music belongs on (the Edifier D12), while it's connected to this PC's Bluetooth, whether or not
        Windows plays through it right now: Dec 14, the LG monitor had become Windows' default and Spotify played there
        while the Edifier sat connected. Never a headset or earbuds, never the EMEET Basil talks through."""
        return next((d for d in self.connected() if d["kind"] == "audio" and not _NOT_FOR_MUSIC.search(d["name"])), None)

    _last_speaker: tuple[str, float] = ("", 0.0)  # the last speaker sound played through, and when it was seen

    def recent_speaker(self, within_s: float = 600.0) -> str:
        """The speaker sound played through until a few minutes ago, though it's off the PC's Bluetooth right now: Nov
        29, 10:39, the user carried the main speaker to the kitchen and it was gone for 100 s; "put the music back on the main speaker"
        then meant the phone. Its name, or ""."""
        if self.speaker() is not None:
            return self._last_speaker[0]
        name, at = self._last_speaker
        return name if name and self._time() - at <= within_s else ""

    def phone(self) -> dict[str, Any] | None:
        """The user's phone among the paired devices: the one he named, else the only phone paired."""
        phones = [d for d in self.snap["devices"] if d["kind"] == "phone"]
        named = (self.db.get_setting(PHONE_KEY, "") or "").strip().lower() if self.db is not None else ""
        if named:
            return next((d for d in phones if d["name"].lower() == named), None)
        return phones[0] if len(phones) == 1 else None

    async def phone_near(self) -> bool | None:
        """True when the user's phone is connected to this PC right now; False when it's paired but not connected; None
        when there's no phone to go by or Bluetooth can't be read (presence then decides without it)."""
        if not self.available:
            return None
        await self.ensure(max_age=90)
        if self.error or self.snap["radio"] not in ("on", "unknown"):
            return None
        p = self.phone()
        return None if p is None else bool(p["connected"])

    def low(self) -> list[dict[str, Any]]:
        """Devices in use (connected now, or within the last day) whose battery is at or under 20%."""
        now = self._time()
        return [d for d in self.snap["devices"] if d["battery"] is not None and d["battery"] <= LOW_PCT
                and (d["connected"] or (d["last"] and now - d["last"] < IN_USE_S))]

    def heads_up(self, now: Any = None) -> list[dict[str, Any]]:
        """Today's tiles: one per device running low ("HARPOON WL V2 battery: 15 percent")."""
        return [{"key": f"bluetooth:low:{re.sub(r'[^a-z0-9]+', '-', d['name'].lower())}", "kind": "bluetooth",
                 "icon": "battery", "text": f"{d['name']} battery: {d['battery']} percent",
                 "tone": "warn" if d["battery"] <= 10 else "", "rank": 5} for d in self.low()]

    def summary(self) -> str:
        """One spoken line: the radio, what's connected (with battery), what's playing audio."""
        if not self.available:
            return "I can only read Bluetooth on the Windows PC."
        r = self.snap["radio"]
        if r == "none":
            return "This PC doesn't have a Bluetooth radio I can see."
        if r in ("off", "disabled"):
            return "Bluetooth is off on the PC. Say \"turn Bluetooth on\" to switch it back on."
        on = self.connected()
        parts = []
        for d in on:
            parts.append(d["name"] + (f" at {d['battery']}%" if d["battery"] is not None else ""))
        head = ("Connected over Bluetooth: " + (", ".join(parts[:-1]) + " and " + parts[-1] if len(parts) > 1 else parts[0]) + "."
                if parts else "Bluetooth is on, with nothing connected right now.")
        spk = self.speaker()
        if spk:
            head += f" Sound, my voice included, plays through the {spk['name']}."
        elif self.snap["audio"]:
            head += f" Sound can play through {self.snap['audio'][0]}."
        low = [d for d in self.low() if not d["connected"]]
        if low:
            head += " " + "; ".join(f"{d['name']} was at {d['battery']}% when it was last on" for d in low[:2]) + "."
        paired = len(self.snap["devices"])
        return f"{head} {paired} device{'s' if paired != 1 else ''} paired."

    def status(self) -> dict[str, Any]:
        now = self._time()
        phone = self.phone()
        return {
            "available": self.available, "radio": self.snap["radio"], "error": self.error,
            "scanned_at": self.scanned_at, "audio": self.snap["audio"],
            "speaker": (self.speaker() or {}).get("name"), "default_out": self.snap.get("default_out", ""),
            "phone": {"name": phone["name"], "near": phone["connected"]} if phone else None,
            "devices": [{"name": d["name"], "kind": d["kind"], "connected": d["connected"], "battery": d["battery"],
                         "last": d["last"], "last_seen": "now" if d["connected"] else _ago(d["last"], now),
                         "low": d in self.low()} for d in self.snap["devices"]],
            "summary": self.summary() if self.scanned_at else "",
        }

    def systems_line(self) -> dict[str, Any]:
        if not self.available or self.snap["radio"] == "none":
            return {"key": "bluetooth", "label": "Bluetooth", "value": "no radio", "ok": False}
        if self.snap["radio"] in ("off", "disabled"):
            return {"key": "bluetooth", "label": "Bluetooth", "value": "off", "ok": False}
        n = len(self.connected())
        return {"key": "bluetooth", "label": "Bluetooth", "value": f"on · {n} connected" if n else "on", "ok": True}

    # ------------------------------------------------------------------ the radio (the user only)
    async def set_radio(self, on: bool, source: str) -> dict[str, Any]:
        if source not in PERSON_SOURCES:
            return {"ok": False, "reason": "Only the user switches Bluetooth on or off."}
        if not self.available:
            return {"ok": False, "reason": "Bluetooth is switched on the Windows PC only."}
        try:
            out = (await self._ps(_SET_PS % ("On" if on else "Off"))).splitlines()[-1:] or [""]
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "reason": f"Windows didn't take it: {exc}"[:160]}
        result = out[0].strip()
        if result == "none":
            return {"ok": False, "reason": "This PC doesn't have a Bluetooth radio I can switch."}
        if result != "Allowed":
            return {"ok": False, "reason": f"Windows said {result or 'no'} (check Settings, Bluetooth & devices)."}
        await asyncio.sleep(1.5)
        await self.scan()
        return {"ok": True, "radio": self.snap["radio"]}

    # ------------------------------------------------------------------ voice, in code
    _ASK = re.compile(r"^(?:what(?:'s| is)(?: on| connected to| connected over| connected on)? (?:my |the )?bluetooth"
                      r"|bluetooth(?: status| devices)?|what(?:'s| is) connected(?: over bluetooth)?"
                      r"|(?:is|are) (?:my |the )?(?P<dev>.+?) connected"
                      r"|how(?:'s| is) (?:my |the )?(?P<bat>.+?)(?:'s)? battery(?: doing| level)?)$", re.I)
    _SWITCH = re.compile(r"^(?:(?:turn|switch|put) (?:the )?bluetooth (?P<a>on|off)|(?:turn|switch) (?P<b>on|off) (?:the )?bluetooth)$",
                         re.I)

    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        """Instant answers (cos/instant.py extras): "what's on Bluetooth?", "is my mouse connected?", "how's the
        controller's battery?", and, for the user only, "turn Bluetooth off"."""
        if not self.available:
            return None
        m = self._SWITCH.match(t)
        if m:
            if not person:
                return None
            on = (m.group("a") or m.group("b")).lower() == "on"
            r = await self.set_radio(on, "voice")
            return (f"Bluetooth is {'on' if on else 'off'}." if r["ok"] else r["reason"]), "bluetooth_radio"
        m = self._ASK.match(t)
        if not m:
            return None
        await self.ensure()
        want = (m.group("dev") or m.group("bat") or "").strip().lower()
        if want and "bluetooth" not in want:
            d = self._find(want)
            if d is None:
                return None  # not a device Basil knows: let the brain answer
            if m.group("bat"):
                b = d["battery"]
                return (f"{d['name']} is at {b}%" + ("" if d["connected"] else " (its last reading)") + "."
                        if b is not None else f"{d['name']} doesn't report its battery to Windows."), "bluetooth_battery"
            return (f"Yes, {d['name']} is connected." if d["connected"]
                    else f"No, {d['name']} isn't connected" + (f"; it was last on {_ago(d['last'], self._time())}." if d["last"] else ".")), \
                "bluetooth_device"
        return self.summary(), "bluetooth"

    def _find(self, want: str) -> dict[str, Any] | None:
        words = [w for w in re.split(r"\W+", want) if w]
        for d in self.snap["devices"]:
            name = d["name"].lower()
            if want in name or d["kind"] in words or (words and all(w in name for w in words)):
                return d
        kinds = {"mouse": "input", "controller": "input", "keyboard": "input", "phone": "phone", "speaker": "audio",
                 "headphones": "audio", "earbuds": "audio", "watch": "wearable"}
        for w in words:
            if w in kinds:
                hits = [d for d in self.snap["devices"] if d["kind"] == kinds[w] and (w != "controller" or "controller" in d["name"].lower())
                        and (w != "mouse" or "mouse" in d["name"].lower() or "harpoon" in d["name"].lower())]
                if hits:
                    return hits[0]
        return None

    # ------------------------------------------------------------------ background
    def start(self) -> None:
        if not self.available:
            return

        async def loop() -> None:
            while True:
                try:
                    await self.scan()
                except Exception:  # noqa: BLE001
                    log.debug("bluetooth loop failed", exc_info=True)
                await asyncio.sleep(SCAN_EVERY_S)

        self._task = asyncio.get_running_loop().create_task(loop(), name="bluetooth")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)


def register_bluetooth_tools(registry: Any, bt: Bluetooth) -> None:
    from .skills.registry import Tool, ToolContext, obj_schema

    async def devices(a: dict[str, Any], c: ToolContext) -> Any:
        await bt.scan()
        return bt.status()

    async def radio(a: dict[str, Any], c: ToolContext) -> Any:
        return await bt.set_radio(bool(a.get("on")), str(getattr(c, "source", "") or ""))

    registry.register(Tool("bluetooth_devices", "The PC's Bluetooth: the radio, paired devices (phone, mice, speakers, "
                           "controllers), which are connected, battery levels, and which speaker or headset Windows "
                           "plays sound through.", obj_schema({}), devices, category="system"))
    registry.register(Tool("bluetooth_radio", "Switch the PC's Bluetooth radio on or off. Only when the user asks himself.",
                           obj_schema({"on": {"type": "boolean"}}, ["on"]), radio, category="system"))


def utc_iso(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat() if ts else None
