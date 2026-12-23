"""Is the user home? Read from his phone's Tailscale connection, no extra hardware.

Tailscale already connects this PC and the phone. When the phone's direct connection comes
from this PC's own network (same IPv4 subnet, or the same IPv6 /64), it's home; when the
phone is online on the tailnet but somewhere else, it's away; when Tailscale on the phone is
off, it's unknown and nothing changes. A change has to hold for two checks before it counts.

Home or away (and since when) is saved, so after a restart the next sighting is compared with it: coming
home across a restart still restores the house and fires the arrive reminders. Until that sighting the
state reads unknown. A house step that fails doesn't stop the others, and Basil says what he couldn't do.

On arrival Basil says hello and, if the house is set to Away, switches it back to Home when
autonomy allows (otherwise it suggests it). On leaving, after a while away: with autonomy on
"act" he runs away mode himself (lights that are on go off, heat drops to the setback, mode
Away) and says exactly what he changed, with "undo" ready; otherwise he suggests it, naming
what's on. Coming home puts the heat back to where it was. Presence never locks or unlocks
anything.
"""
from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import json
import logging
import shutil
import socket
import subprocess
import time
from typing import Any
from .claude_runner import clean_env

log = logging.getLogger(__name__)
TAILSCALE = r"C:\Program Files\Tailscale\tailscale.exe"


def _local_networks() -> list[ipaddress._BaseNetwork]:
    """This PC's own LAN subnets (IPv4 /24 guesses and IPv6 /64s), from its interface addresses."""
    nets: list[ipaddress._BaseNetwork] = []
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None)
    except OSError:
        infos = []
    for info in infos:
        addr = info[4][0].split("%")[0]
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError:
            continue
        if ip.is_loopback or ip.is_link_local or str(ip).startswith("100."):  # 100.x is Tailscale itself
            continue
        nets.append(ipaddress.ip_network(f"{ip}/{24 if ip.version == 4 else 64}", strict=False))
    return nets


async def communicate(proc: asyncio.subprocess.Process, timeout: float) -> bytes:
    """The helper's output; a helper that overruns is stopped, so it never keeps running behind Basil."""
    try:
        return (await asyncio.wait_for(proc.communicate(), timeout))[0]
    except (asyncio.TimeoutError, asyncio.CancelledError):
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        raise


async def output_of(argv: list[str], timeout: float) -> bytes:
    """A short helper program's output, started on a worker thread: Windows takes up to a second to start one
    (the loop watchdog named this for 988 ms), and on the loop that stalled the voice and the surround stream."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    done = await asyncio.to_thread(subprocess.run, argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, timeout=timeout, creationflags=flags, env=clean_env())
    return done.stdout


async def current_wifi() -> str | None:
    """The Wi-Fi network this PC is on (Windows), or None when it's wired / not on Wi-Fi."""
    if shutil.which("netsh") is None:
        return None
    try:
        out = await output_of(["netsh", "wlan", "show", "interfaces"], 10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = out.decode(errors="replace")
    if "State" in text and "connected" not in text.lower():
        return None
    for line in text.splitlines():
        key, _, value = line.partition(":")
        if key.strip() == "SSID":  # not "BSSID"
            return value.strip() or None
    return None


def recent_motion(state: dict[str, Any], now_ts: float, within_s: float = 600.0, ignore: Any = ()) -> bool:
    """True when any room's motion sensor is on, or last changed inside ``within_s``. ``ignore``: rooms whose sensor
    fires with nobody there. False with no sensors, so presence then goes by the phone alone."""
    from .autonomy.rules import _ts

    for key, room in (state.get("rooms") or {}).items():
        if key in ignore:
            continue
        if room.get("motion") or (_ts(room.get("last_motion")) or 0.0) > now_ts - within_s:
            return True
    return False


def classify(peer: dict[str, Any], local: list[ipaddress._BaseNetwork]) -> str:
    """home | away | unknown for one Tailscale peer."""
    if not peer.get("Online"):
        return "unknown"
    cur = str(peer.get("CurAddr") or "")
    if cur:
        host = cur.rsplit(":", 1)[0].strip("[]")
        try:
            ip = ipaddress.ip_address(host)
            if any(ip in n for n in local if n.version == ip.version):
                return "home"
        except ValueError:
            pass
    return "away"


class Presence:
    def __init__(self, bus: Any, clock: Any, home: Any, notifier: Any, device: str = "", autonomy: str = "suggest",
                 interval: float = 60.0, leave_minutes: float = 10.0, runner: Any = None, db: Any = None,
                 home_wifi: str = "", wifi_fn: Any = None, welcome_after_min: float = 15.0,
                 confirm_minutes: float = 15.0, door_window_minutes: float = 30.0) -> None:
        self.db = db
        # A laptop travels: "same network as this PC" only means home on a Wi-Fi marked as home.
        self._home_wifi_cfg = [s.strip() for s in home_wifi.split(",") if s.strip()]
        self._wifi_fn = wifi_fn or current_wifi
        self.welcome_after_min = welcome_after_min  # away at least this long before a "welcome home"
        self.report_fn: Any = None  # async () -> str: the spoken welcome-home status line (set by the app)
        self.bus = bus
        self.clock = clock
        self.home = home
        self.notifier = notifier
        self.device = device.strip().lower()
        self.autonomy = autonomy
        self.interval = interval
        self.leave_minutes = leave_minutes
        # Dec 10: 13 of 13 "away" spells had motion at home. A sleeping phone drops off Tailscale's direct path for
        # hours, so away now takes the phone gone for this long with the house quiet the whole time...
        self.confirm_minutes = confirm_minutes
        # ...and, in a house with door sensors, a door opened or closed within this long before the phone went
        self.door_window_minutes = door_window_minutes
        self._gone_since: float | None = None  # first check of the current "phone away" run
        self._runner = runner  # for tests: async () -> status dict
        self.state = "unknown"
        self.since = time.time()
        self._candidate: tuple[str, int] = ("unknown", 0)
        self._suggested_away = False
        self._task: asyncio.Task[Any] | None = None
        self.away_setback_f = 62.0  # heat target while nobody's home
        self.journal: Any = None  # the undo journal, so "undo" reverses away mode (set by the app)
        # The user's phone connected to this PC over Bluetooth (basil/bluetooth.py, set by the app): async () -> bool | None
        self.bt_near_fn: Any = None
        self.via = ""  # what the last sighting went by: "bluetooth", "tailscale" or "house" (its sensors)
        self.phone = "unknown"  # the phone's own reading, before the house has its say
        self.phone_since = time.time()
        # the house's own sensors saw someone in the last few minutes (set by the app): async () -> bool. The phone
        # drops off Bluetooth in the garage gym while the user is still here (Dec 4), so the phone alone never means away.
        self.occupied_fn: Any = None
        self._saved = self._load()  # home or away before the restart, used by the first sighting

    def _load(self) -> dict[str, Any] | None:
        if self.db is None:
            return None
        try:
            saved = json.loads(self.db.get_setting("presence.last", "") or "null")
        except ValueError:
            return None  # damaged: as after a first start, not an app that doesn't start
        return saved if isinstance(saved, dict) and saved.get("state") in ("home", "away") else None

    def _remember(self) -> None:
        if self.db is not None:
            self.db.set_setting("presence.last", json.dumps(
                {"state": self.state, "since": self.since, "suggested": self._suggested_away}))

    def changes(self) -> list[dict[str, Any]]:
        """The last arrivals and departures, oldest first: {"state", "at", "restarted"}."""
        if self.db is None:
            return []
        return json.loads(self.db.get_setting("presence.changes", "[]") or "[]")

    def _log_change(self, state: str, at: float, restarted: bool) -> None:
        # restarted: it happened while Basil was off, so "at" is only when he first saw it
        if self.db is not None:
            entry = {"state": state, "at": at, "restarted": restarted}
            self.db.set_setting("presence.changes", json.dumps([*self.changes(), entry][-40:]))

    async def _status(self) -> dict[str, Any] | None:
        if self._runner is not None:
            return await self._runner()
        exe = shutil.which("tailscale") or (TAILSCALE if shutil.which(TAILSCALE) else None)
        if exe is None:
            return None
        try:
            return json.loads(await output_of([exe, "status", "--json"], 10))
        except (OSError, ValueError, subprocess.TimeoutExpired):  # slow or broken: nothing known this round
            return None

    def _pick(self, status: dict[str, Any]) -> dict[str, Any] | None:
        peers = list((status.get("Peer") or {}).values())
        if self.device:
            for p in peers:
                if self.device in (str(p.get("HostName", "")).lower(), str(p.get("DNSName", "")).split(".")[0].lower()):
                    return p
            return None
        phones = [p for p in peers if str(p.get("OS", "")).lower() in ("android", "ios")]
        return phones[0] if len(phones) == 1 else None  # only guess when there's exactly one phone

    # ------------------------------------------------------------------ where "home" is
    def home_wifi(self) -> list[str]:
        saved = json.loads(self.db.get_setting("presence.home_wifi", "[]") or "[]") if self.db is not None else []
        return list(dict.fromkeys([*self._home_wifi_cfg, *saved]))

    async def pc_is_home(self) -> bool | None:
        """True when this PC is at home, False when it's on some other Wi-Fi, None if we can't tell yet
        (on Wi-Fi with no home network marked)."""
        ssid = await self._wifi_fn()
        if ssid is None:
            return True  # wired: a desktop that lives at the house
        known = self.home_wifi()
        if not known:
            return None
        return ssid in known

    async def mark_home_wifi(self) -> dict[str, Any]:
        ssid = await self._wifi_fn()
        if ssid is None:
            return {"saved": False, "reason": "This PC isn't on Wi-Fi, so there's nothing to mark; wired counts as home."}
        saved = json.loads(self.db.get_setting("presence.home_wifi", "[]") or "[]") if self.db is not None else []
        if ssid not in saved and self.db is not None:
            self.db.set_setting("presence.home_wifi", json.dumps([*saved, ssid]))
        return {"saved": True, "network": ssid}

    async def _bt_near(self) -> bool:
        if self.bt_near_fn is None:
            return False
        try:
            return bool(await self.bt_near_fn())
        except Exception:  # noqa: BLE001 - Bluetooth trouble never decides presence
            log.debug("bluetooth presence check failed", exc_info=True)
            return False

    async def _occupied(self) -> bool:
        if self.occupied_fn is None:
            return False
        try:
            return bool(await self.occupied_fn())
        except Exception:  # noqa: BLE001 - unreadable sensors never decide presence
            log.debug("house sensor presence check failed", exc_info=True)
            return False

    async def _left_by_door(self, gone_since: float) -> bool:
        """A door opened or closed shortly before the phone went (always True in a house with no door sensors). A door
        whose sensor hasn't changed in days (Dec 10: the front door read open since Dec 9) shows no way out, so the
        phone alone never means away there."""
        try:
            doors = (await self.home.get_state()).get("doors") or {}
        except Exception:  # noqa: BLE001 - an unreadable house shows no way out: nothing changes
            return False
        if not doors:
            return True
        from .autonomy.rules import _ts

        after = gone_since - self.door_window_minutes * 60
        return any((_ts(d.get("changed_at")) or 0.0) >= after for d in doors.values())

    async def check(self) -> str:
        status = await self._status()
        peer = self._pick(status) if status else None
        seen = classify(peer, _local_networks()) if peer else "unknown"
        via = "tailscale" if seen != "unknown" else ""
        pc_home = await self.pc_is_home() if seen != "unknown" or self.bt_near_fn is not None else None
        if seen != "unknown" and not pc_home:
            # The PC isn't at the house (or we don't know where home is): sharing its network means
            # nothing, so don't claim home or away.
            seen, via = "unknown", ""
        # The user's phone connected to this PC over Bluetooth means he's here, whatever Tailscale saw (a phone on cellular
        # data at home looks "away" to it). Positive only: a dropped link never means away, the phone may be across the
        # house. And not when this PC is on some other known Wi-Fi: a laptop at a café with the user beside it isn't home.
        if seen != "home" and pc_home is not False and await self._bt_near():
            seen, via = "home", "bluetooth"
        if seen != self.phone:
            self.phone, self.phone_since = seen, time.time()
        occupied = (seen == "away" or self.state == "away") and await self._occupied()
        if self.state == "away" and occupied:
            seen, via = "home", "house"  # someone moving in the house means he's still (or back) here
        elif seen == "away" and occupied:
            seen, via = "unknown", ""  # someone is moving in the house: nothing changes on the phone's word
        if seen == "away" and self.state != "away":
            now = time.time()
            self._gone_since = self._gone_since or now
            if now - self._gone_since < self.confirm_minutes * 60 or not await self._left_by_door(self._gone_since):
                seen, via = "unknown", ""  # not yet: several minutes of missed sightings, quiet, and a way out
        elif seen != "unknown" or occupied:
            self._gone_since = None  # seen home, or someone moved: the run of missed sightings starts over
        if via:
            self.via = via
        if seen == self.state:
            self._candidate = (seen, 0)
        else:
            name, count = self._candidate
            self._candidate = (seen, count + 1 if name == seen else 1)
            if self._candidate[1] >= 2 and seen != "unknown":
                await self._change(seen)
        if self.state == "away" and not occupied and not self._suggested_away \
                and time.time() - self.since > self.leave_minutes * 60:
            state = await self.home.get_state()
            if state.get("connected") is not False:  # no house, or a dropped one: wait until it can be read
                self._suggested_away = True
                # the simulator's pretend house has nothing to arm, so offering to set it to Away is noise
                if state.get("mode") == "home" and state.get("hardware") != "simulator":
                    await self._away(state)
        return self.state

    # ------------------------------------------------------------------ away mode
    def _away_plan(self, state: dict[str, Any]) -> dict[str, Any]:
        lights = [room for room, r in (state.get("rooms") or {}).items() if (r.get("light") or {}).get("on")]
        thermo = state.get("thermostat") or {}
        target = thermo.get("target_f")
        heat_down = (thermo.get("mode") in ("heat", "auto") and target is not None
                     and float(target) > self.away_setback_f)
        return {"lights": lights, "heat_from": float(target) if heat_down else None,
                "names": [str((state["rooms"][r] or {}).get("name") or r.replace("_", " ")).lower() for r in lights]}

    @staticmethod
    def _and(items: list[str]) -> str:
        return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]

    async def _away(self, state: dict[str, Any]) -> None:
        plan = self._away_plan(state)
        mins = int((time.time() - self.since) / 60)
        self._remember()  # a restart mustn't offer or run this a second time
        if self.autonomy != "act":
            what = []
            if plan["names"]:
                what.append(f"the {self._and(plan['names'])} light{'s are' if len(plan['names']) > 1 else ' is'} on")
            if plan["heat_from"] is not None:
                what.append(f"the heat's at {round(plan['heat_from'])}")
            detail = f" and {self._and(what)}" if what else ""
            offer = ("lights off, heat to " + f"{round(self.away_setback_f)}" if plan["heat_from"] is not None
                     else "lights off") if what else ""
            await self.notifier.notify("presence", f"Your phone's been away {mins} min{detail}. Want me to set the "
                                       f"house to Away{f' ({offer})' if offer else ''}?", speak=False)
            return
        before = None
        if self.journal is not None:
            try:
                before = await self.journal.snapshot()
            except Exception:  # noqa: BLE001 - no snapshot only means no undo
                log.exception("away mode: couldn't read the house for undo")
        off: list[str] = []
        dark: list[str] = []
        stuck: list[str] = []
        for room, name in zip(plan["lights"], plan["names"]):
            if await self._tried(self.home.set_light(room, False, source="autonomous")):
                off.append(room)
                dark.append(name)
            else:
                stuck.append(name)
        did: list[str] = []
        missed: list[str] = []
        if dark:
            did.append(f"turned off the {self._and(dark)} light{'s' if len(dark) > 1 else ''}")
        if stuck:
            missed.append(f"turn off the {self._and(stuck)} light{'s' if len(stuck) > 1 else ''}")
        heat_from = plan["heat_from"]
        if heat_from is not None:
            change = f"the heat from {round(heat_from)} to {round(self.away_setback_f)}"
            if await self._tried(self.home.set_thermostat(self.away_setback_f, None, source="autonomous")):
                did.append(f"set {change}")
                if self.db is not None:  # coming home puts it back where it was
                    self.db.set_setting("presence.away_heat_from", str(heat_from))
            else:
                missed.append(f"set {change}")
                heat_from = None
        if await self._tried(self.home.set_house_mode("away", source="autonomous")):
            did.append("put the house in Away")
        else:
            missed.append("put the house in Away")
        undo = False
        if did and self.journal is not None:
            try:
                undo = await self.journal.record_house("away mode", before, source="autonomous") is not None
            except Exception:  # noqa: BLE001 - the report still goes out
                log.exception("away mode: couldn't journal the undo")
        await self.bus.publish("presence.away_mode", {"lights": off, "heat_from": heat_from})
        said = [f"I {self._and(did)}"] if did else []
        if missed:
            said.append(f"I couldn't {self._or(missed)}")
        text = f"You've been out {mins} min, so {', but '.join(said)}."
        if undo:
            text += ' Say "undo" to put it back.'
        await self.notifier.notify("presence", text, speak=False)

    @staticmethod
    async def _tried(step: Any) -> bool:
        """One house step; a failure is logged and the rest still run."""
        try:
            await step
            return True
        except Exception:  # noqa: BLE001 - offline, unmapped or refused: reported to the user
            log.exception("house step failed")
            return False

    @staticmethod
    def _or(items: list[str]) -> str:
        return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " or " + items[-1]

    # ------------------------------------------------------------------ place reminders
    def place_reminders(self) -> list[dict[str, Any]]:
        if self.db is None:
            return []
        return list(json.loads(self.db.get_setting("presence.reminders", "[]") or "[]"))

    def _save(self, items: list[dict[str, Any]]) -> None:
        if self.db is not None:
            self.db.set_setting("presence.reminders", json.dumps(items))

    def add_place_reminder(self, text: str, when: str) -> dict[str, Any]:
        if when not in ("arrive", "leave"):
            raise ValueError("when must be 'arrive' (getting home) or 'leave' (leaving home)")
        if not text.strip():
            raise ValueError("say what to remind you about")
        items = self.place_reminders()
        item = {"id": max([i["id"] for i in items], default=0) + 1, "text": text.strip(), "when": when,
                "created": time.time()}
        self._save(items + [item])
        return item

    def cancel_place_reminder(self, reminder_id: int) -> bool:
        items = self.place_reminders()
        keep = [i for i in items if i["id"] != reminder_id]
        self._save(keep)
        return len(keep) != len(items)

    async def _fire(self, when: str) -> None:
        items = self.place_reminders()
        due = [i for i in items if i["when"] == when]
        if not due:
            return
        for item in due:
            # You asked for it yourself, so it speaks even in quiet hours (same as timed reminders).
            try:
                await self.notifier.notify("reminder", f"Reminder: {item['text']}", urgent=True)
            except Exception:  # noqa: BLE001 - kept for the next time; the others are still said
                log.exception("place reminder not delivered")
                continue
            # one-shot, removed only once said; re-read so one added meanwhile stays
            self._save([i for i in self.place_reminders() if i["id"] != item["id"]])

    async def _change(self, new: str) -> None:
        old, since, suggested = self.state, self.since, False
        saved, self._saved = self._saved, None
        restarted = old == "unknown" and bool(saved)
        if restarted:  # the first sighting after a restart
            old, since, suggested = saved["state"], saved["since"], bool(saved.get("suggested"))
        resumed = old == new  # still where he was before the restart: nothing happened
        away_for_min = (time.time() - since) / 60
        self.state, self.since = new, since if resumed else time.time()
        self._suggested_away = resumed and suggested
        self._remember()
        await self.bus.publish("presence.changed", {"state": new, "previous": "unknown" if resumed else old})
        if resumed:
            return
        if old in ("home", "away"):
            # leaving is timed from the first missed sighting, not from when it was confirmed
            self._log_change(new, (self._gone_since if new == "away" else None) or self.since, restarted)
        if old in ("home", "away"):  # a real transition, not the very first sighting
            await self._fire("arrive" if new == "home" else "leave")
        if new == "home" and old == "away" and away_for_min >= self.welcome_after_min:
            state = await self.home.get_state()
            lead = "Welcome home."
            away_mode = state.get("mode") == "away" and state.get("hardware") != "simulator"
            heat = self.db.get_setting("presence.away_heat_from") if self.db is not None else None
            target = (state.get("thermostat") or {}).get("target_f")
            # his own change on the thermostat stays; the setback is undone even if Away mode never took
            cold = bool(heat) and target is not None and float(target) == self.away_setback_f
            if self.autonomy == "act":
                did: list[str] = []
                missed: list[str] = []
                if away_mode:
                    ok = await self._tried(self.home.set_house_mode("home", source="autonomous"))
                    (did if ok else missed).append("the house back to Home")
                warmed = True
                if cold:
                    warmed = await self._tried(self.home.set_thermostat(float(heat), None, source="autonomous"))
                    (did if warmed else missed).append(f"the heat back to {round(float(heat))}")
                if heat and target is not None and warmed:  # unread or failed: kept for next time
                    self.db.set_setting("presence.away_heat_from", "")
                if did:
                    lead += f" I've set {self._and(did)}."
                if missed:
                    lead += f" I couldn't set {self._or(missed)}."
            elif away_mode:
                lead = "Welcome home. The house is still set to Away; want it on Home?"
            report = ""
            if self.report_fn is not None:
                try:
                    report = await self.report_fn()
                except Exception:  # noqa: BLE001
                    log.exception("welcome-home report failed")
            # across a restart the house is still put back and the notice kept, but nothing is said aloud: Basil
            # coming back up is not the user coming home (Dec 4: "random announcements ... every time it's reset")
            await self.notifier.notify("presence", f"{lead} {report}".strip(), speak=not restarted)

    def describe(self) -> str:
        if self.state == "unknown":
            return ""
        mins = int((time.time() - self.since) / 60)
        how = " (connected to this PC over Bluetooth)" if self.state == "home" and self.via == "bluetooth" else ""
        return f"the user's phone is {self.state}{how}" + (f" (for {mins} min)" if mins >= 1 else "")

    def register_tools(self, registry: Any) -> None:
        from .skills.registry import Tool, ToolContext, obj_schema

        async def remind(a: dict[str, Any], c: ToolContext) -> Any:
            item = self.add_place_reminder(str(a.get("text", "")), str(a.get("when", "arrive")))
            note = "" if self.state != "unknown" else (
                " Note: I can't see the phone right now (Tailscale off?), so this fires once I can.")
            return {**item, "note": "Saved." + note}

        async def listing(a: dict[str, Any], c: ToolContext) -> Any:
            return {"presence": self.state, "reminders": self.place_reminders()}

        async def cancel(a: dict[str, Any], c: ToolContext) -> Any:
            return {"cancelled": self.cancel_place_reminder(int(a["id"]))}

        async def mark_home(a: dict[str, Any], c: ToolContext) -> Any:
            return await self.mark_home_wifi()

        registry.register(Tool("mark_home_wifi", "Mark the Wi-Fi this PC is on right now as home, so Basil can tell "
                               "when the user's phone is home. Use when the user says this is their home network "
                               "(e.g. after moving in).", obj_schema({}), mark_home, category="reminders"))
        registry.register(Tool("remind_at_place", "Remind the user when they get home (when='arrive') or leave home "
                               "(when='leave'), using their phone's connection. One-shot.",
                               obj_schema({"text": {"type": "string", "minLength": 2},
                                           "when": {"type": "string", "enum": ["arrive", "leave"]}}, ["text", "when"]),
                               remind, category="reminders"))
        registry.register(Tool("list_place_reminders", "Whether the user is home or out, and their arrive/leave reminders.",
                               obj_schema({}), listing, category="reminders"))
        registry.register(Tool("cancel_place_reminder", "Cancel an arrive/leave reminder by id.",
                               obj_schema({"id": {"type": "integer"}}, ["id"]), cancel, category="reminders"))

    def start(self) -> None:
        async def loop() -> None:
            while True:
                try:
                    await self.check()
                except Exception:  # noqa: BLE001
                    log.exception("presence check failed")
                await asyncio.sleep(self.interval)

        self._task = asyncio.get_running_loop().create_task(loop(), name="presence")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
