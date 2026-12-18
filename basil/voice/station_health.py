"""Wall tablet health: each station HUD checks in every few minutes with its battery and charging state.

Systems lists every station. Basil says once (per incident) when a station is under 20% and not charging, or
hasn't checked in for 30 minutes during waking hours; the incident clears when it's charging again (or back
over 25%) or checks in again, so the next one is said fresh. Heartbeats are kept in the settings table so a
restart doesn't forget them. Stations not heard from for a week drop off the list.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from typing import Any

from ..cos.checkins import in_quiet_hours
from .stations import clean_name

log = logging.getLogger(__name__)

STATE = "stations.health"
SAID = "stations.health_said"
LOW = 0.20
RECOVERED = 0.25
STALE_S = 30 * 60
FORGET_S = 7 * 86400
GRACE_S = 10 * 60  # after a start or a sleep: longer than a station's 4-minute check-in


def _ago(seconds: float) -> str:
    mins = int(seconds // 60)
    return "just now" if mins < 1 else f"{mins} min ago" if mins < 60 else f"{mins // 60} h ago"


def device_facts(raw: Any) -> dict[str, Any]:
    """What a station app says about itself, keeping only what's readable and short: it arrives from a web page."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    for key, limit in (("app", 20), ("network", 20), ("mic", 60)):
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            out[key] = " ".join(value.split())[:limit]
    temp = raw.get("temp_c")
    if isinstance(temp, (int, float)) and not isinstance(temp, bool) and -20 <= temp <= 100:
        out["temp_c"] = round(float(temp))
    return out


class StationHealth:
    def __init__(self, db: Any, clock: Any, notifier: Any = None, quiet_start: str = "22:00",
                 quiet_end: str = "08:00") -> None:
        self.db, self.clock, self.notifier = db, clock, notifier
        self.quiet_start, self.quiet_end = quiet_start, quiet_end
        self._task: asyncio.Task[Any] | None = None
        self._beat: float | None = None  # the loop's last pass
        self._hold_until = 0.0  # no "hasn't checked in" before this

    def _load(self, key: str) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(key, "{}") or "{}")
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    def _save(self, key: str, data: dict[str, Any]) -> None:
        self.db.set_setting(key, json.dumps(data))

    def heartbeat(self, station: str, battery: Any = None, charging: Any = None,
                  device: Any = None) -> dict[str, Any]:
        name = clean_name(station)
        if not name:
            raise ValueError("a heartbeat needs a station name")
        level = None
        if isinstance(battery, (int, float)) and not isinstance(battery, bool):
            level = round(min(1.0, max(0.0, float(battery))), 2)
        entry = {"ts": self.clock.now().timestamp(), "battery": level,
                 "charging": charging if isinstance(charging, bool) else None}
        data = self._load(STATE)
        # two senders per station: the page knows the battery, the app knows itself. Neither wipes the other.
        before = data.get(name) if isinstance(data.get(name), dict) else {}
        facts = device_facts(device)
        if facts:
            if level is None and entry["charging"] is None:
                entry.update(battery=before.get("battery"), charging=before.get("charging"))
        else:
            facts = device_facts(before)
        entry.update(facts)
        data[name] = entry
        self._save(STATE, data)
        return {"station": name, **entry}

    def stations(self) -> list[dict[str, Any]]:
        now = self.clock.now().timestamp()
        data = self._load(STATE)
        fresh = {k: v for k, v in data.items() if isinstance(v, dict) and now - float(v.get("ts") or 0) <= FORGET_S}
        if len(fresh) != len(data):
            self._save(STATE, fresh)
        out = []
        for name, v in sorted(fresh.items()):
            age = now - float(v.get("ts") or 0)
            out.append({"name": name, "battery": v.get("battery"), "charging": v.get("charging"),
                        "last_seen": v.get("ts"), "ago": _ago(age), "online": age <= STALE_S, **device_facts(v)})
        return out

    def systems_lines(self) -> list[dict[str, Any]]:
        lines = []
        for s in self.stations():
            bits = []
            if s["battery"] is not None:
                bits.append(f"{round(s['battery'] * 100)}%")
            if s["charging"] is not None:
                bits.append("charging" if s["charging"] else "on battery")
            if "app" in s:
                bits.append(f"app {s['app']}")
            if "temp_c" in s:
                bits.append(f"{s['temp_c']}°C")
            bits.extend(s[k] for k in ("network", "mic") if k in s)
            bits.append(s["ago"])
            low = s["battery"] is not None and s["battery"] < LOW and s["charging"] is False
            ok = s["online"] and not low
            line = {"name": f"Station · {s['name']}", "ok": ok, "detail": " · ".join(bits)}
            if not s["online"]:
                line["error"] = "hasn't checked in for 30+ minutes"
            elif low:
                line["error"] = "battery low and not charging"
            lines.append(line)
        return lines

    def beat(self, every_s: float) -> None:
        """One pass of the loop. The first, or one long after the last (the PC slept), gives the stations time to
        check in before their silence means anything: it was Basil who was away."""
        now = self.clock.now().timestamp()
        if self._beat is None or now - self._beat > every_s + GRACE_S:
            self._hold_until = now + GRACE_S
        self._beat = now

    def problems(self) -> list[tuple[str, str]]:
        """(incident key, what to say) for each station that needs a word now."""
        now = self.clock.now()
        waking = not in_quiet_hours(now, self.quiet_start, self.quiet_end)
        out = []
        for s in self.stations():
            label = "The tablet" if s["name"] == "tablet" else f"The {s['name']} tablet"
            if not s["online"]:
                if waking and now.timestamp() >= self._hold_until:
                    when = datetime.fromtimestamp(float(s["last_seen"]), now.tzinfo)
                    clock = when.strftime("%I:%M %p").lstrip("0")
                    out.append((f"stale:{s['name']}", f"{label} hasn't checked in since {clock}."))
                continue
            if s["battery"] is not None and s["battery"] < LOW and s["charging"] is False:
                out.append((f"low:{s['name']}", f"{label} is at {round(s['battery'] * 100)}% and not charging."))
        return out

    def _cleared(self, said: dict[str, Any]) -> dict[str, Any]:
        """Drop incidents that are over, so the next one is said fresh."""
        by_name = {s["name"]: s for s in self.stations()}
        keep = {}
        for key, ts in said.items():
            kind, _, name = key.partition(":")
            s = by_name.get(name)
            if s is None:
                continue
            if kind == "stale" and s["online"]:
                continue
            if kind == "low" and (s["charging"] or (s["battery"] is not None and s["battery"] >= RECOVERED)
                                  or not s["online"]):
                continue
            keep[key] = ts
        return keep

    async def tick(self) -> list[str]:
        said = self._cleared(self._load(SAID))
        out = []
        for key, text in self.problems():
            if key in said:
                continue
            said[key] = self.clock.now().timestamp()
            if self.notifier is not None:
                await self.notifier.notify("station", text)
            out.append(text)
        self._save(SAID, said)
        return out

    def start(self, every_s: float = 300.0) -> None:
        async def loop() -> None:
            await asyncio.sleep(60)
            while True:
                try:
                    self.beat(every_s)
                    await self.tick()
                except Exception:  # noqa: BLE001
                    log.exception("station health check failed")
                await asyncio.sleep(every_s)

        self._task = asyncio.get_running_loop().create_task(loop(), name="station-health")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
