"""The wake light's runner: reads the night, asks ``wakelight.decide`` what to do, and does it to the chosen light.

Fits the parts the app already has:

* the house is ``hardware.home``: with Home Assistant the chosen ``light.``/``switch.`` entity goes through
  ``call_service`` (the same path, the same "House automations" switch and the same refusals as every other
  command); on the simulator, a Hue bridge or Kasa devices it is a room light through ``set_light``;
* motion in every room comes from the senses history (``sense_events``) while senses is on, so a restart in the
  night keeps the evening; with senses off it is kept in memory from the event bus (``sensor.motion``) and a
  restart in the night loses it (that morning falls back to the watch or 11 PM). The watch's sleep start comes
  from the Garmin sync
  (setting ``watch.sleep_start``), recent nights from ``health_daily``, the first event from the calendar and
  the morning plan, nobody-home from presence and the house mode;
* the setting lives in the settings table and is off until the user turns it on; only a person may change it.

It only ever switches the one light each person picked: never another device, never a lock, garage, cover or
alarm, never an automation. A failed call is tried again on the next look, 30 seconds later.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from collections import deque
from dataclasses import asdict
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Awaitable, Callable

from . import wakelight as wl
from ._extra import extra

log = logging.getLogger(__name__)

KEY = "wakelight"                 # {"on": bool, "profiles": [...]}
RUN_KEY = "wakelight.run"         # {name: Run}
ASK_KEY = "wakelight.asks"        # {name: {"YYYY-MM-DD": {"skip": true} or {"until": "08:00"}}}
HIST_KEY = "wakelight.history"    # newest last
WATCH_KEY = "watch.sleep_start"   # {"YYYY-MM-DD": iso UTC}, written by the Garmin sync
HIST_KEEP = 60
MAX_PEOPLE = 2
PERSON = frozenset({"chat", "voice", "hud", "hud_button", "user", "cli"})
REAL = "COALESCE(source, '') NOT IN ('demo', 'simulator', 'sim')"
MORNING_FROM, MORNING_UNTIL = 3, 15   # 3 AM to 3 PM: a noon window plus two hours on still gets its "off"
CALENDAR_EVERY = timedelta(minutes=30)
UTC = timezone.utc


class Device:
    """The one chosen light or plug. Nothing here can reach any other entity."""

    def __init__(self, home: Any, entity: str, dimmable: bool | None = None) -> None:
        if not wl.entity_ok(entity):
            raise ValueError(f"{entity!r} isn't a light or plug the wake light may use")
        self.home, self.entity, self.forced = home, entity, dimmable

    @property
    def by_entity(self) -> bool:
        return not self.entity.startswith("room:")

    def _never(self) -> set[str]:
        """Mapped doors and the garage stay off limits even when one is wired as a switch."""
        m = getattr(self.home, "map", None) or {}
        entries = [*dict(m.get("locks") or {}).values(), m.get("garage"), m.get("alarm"), *extra("wakelight.never", ())]
        return {e for e in entries if isinstance(e, str)}

    def _guard(self) -> None:
        if self.entity in self._never():
            raise PermissionError("that device is a lock or the garage; the wake light never touches it")
        if self.by_entity and not (hasattr(self.home, "call_service") and hasattr(self.home, "states")):
            raise ValueError("a Home Assistant entity needs Home Assistant connected")

    async def read(self) -> tuple[bool | None, bool]:
        """(on, dimmable). on is None when it can't be read."""
        self._guard()
        if self.by_entity:
            st = (getattr(self.home, "states", {}) or {}).get(self.entity) or {}
            state = st.get("state")
            on = True if state == "on" else False if state == "off" else None
            attrs = st.get("attributes") or {}
            modes = set(attrs.get("supported_color_modes") or [])
            dim = self.entity.startswith("light.") and (bool(modes - {"onoff"}) if modes else "brightness" in attrs)
            return on, dim if self.forced is None else bool(self.forced) and self.entity.startswith("light.")
        state = await self.home.get_state()
        if state.get("connected") is False:
            return None, False
        room = (state.get("rooms") or {}).get(self.entity[5:]) or {}
        light = room.get("light")
        if not isinstance(light, dict):
            return None, False
        return bool(light.get("on")), True if self.forced is None else bool(self.forced)

    async def on(self, level: int, dimmable: bool) -> None:
        self._guard()
        level = max(1, min(100, int(level)))
        if self.by_entity:
            domain = self.entity.split(".", 1)[0]
            data: dict[str, Any] = {"entity_id": self.entity}
            if domain == "light" and dimmable:
                data["brightness_pct"] = level
            await self.home.call_service(domain, "turn_on", data)
            return
        await self.home.set_light(self.entity[5:], True, level if dimmable else None, None, source="scheduler")

    async def off(self) -> None:
        self._guard()
        if self.by_entity:
            await self.home.call_service(self.entity.split(".", 1)[0], "turn_off", {"entity_id": self.entity})
            return
        await self.home.set_light(self.entity[5:], False, None, None, source="scheduler")


EventsFn = Callable[[date], Awaitable[list[dict[str, Any]]]]


class WakeLight:
    def __init__(self, db: Any, clock: Any, home: Any, bus: Any = None, google: Any = None,
                 morningplan: Any = None, away: Callable[[], bool] | None = None,
                 sunrise: Callable[[Any, date], Awaitable[dict[str, Any]]] | None = None,
                 senses: Callable[[], Any] | None = None) -> None:
        self.db, self.clock, self.home, self.bus = db, clock, home, bus
        self.google, self.morningplan = google, morningplan
        self.away_fn = away or (lambda: False)
        self.sunrise_fn = sunrise
        self.senses_fn = senses or (lambda: None)
        self.motion: deque[tuple[str, datetime]] = deque(maxlen=4000)
        self._calendar: dict[str, tuple[datetime, tuple[datetime, str] | None, datetime | None]] = {}
        self._sun: dict[str, tuple[datetime | None, bool]] = {}
        self._task: asyncio.Task[Any] | None = None
        self._unsub: Any = None

    # ------------------------------------------------------------------ settings
    def _load(self, key: str, default: Any) -> Any:
        try:
            data = json.loads(self.db.get_setting(key, "") or "null")
        except ValueError:
            return default
        return data if isinstance(data, type(default)) else default

    def _save(self, key: str, value: Any) -> None:
        self.db.set_setting(key, json.dumps(value, sort_keys=True))

    def config(self) -> dict[str, Any]:
        data = self._load(KEY, {})
        return {"on": data.get("on") is True, "profiles": [p for p in data.get("profiles") or [] if isinstance(p, dict)]}

    @property
    def on(self) -> bool:
        return self.config()["on"]

    def profiles(self) -> list[wl.Profile]:
        out = []
        for raw in self.config()["profiles"][:MAX_PEOPLE]:
            try:
                out.append(wl.Profile.from_dict(raw))
            except (TypeError, ValueError):
                log.warning("a saved wake-up couldn't be used and is skipped")
        return out

    def _store_profiles(self, profiles: list[wl.Profile], on: bool | None = None) -> None:
        cfg = self.config()
        self._save(KEY, {"on": cfg["on"] if on is None else bool(on), "profiles": [p.to_dict() for p in profiles]})

    async def choices(self) -> list[dict[str, str]]:
        """The lights and plugs the user may pick: never a lock, garage, cover or alarm."""
        home = self.home
        if hasattr(home, "call_service") and hasattr(home, "states"):
            never = Device(home, "light.placeholder")._never()
            found = []
            for eid, st in sorted((getattr(home, "states", {}) or {}).items()):
                if wl.entity_ok(eid) and eid not in never:
                    found.append({"entity": eid, "name": str((st.get("attributes") or {}).get("friendly_name") or eid)})
            return found
        try:
            rooms = await home.light_ids()
        except Exception:  # noqa: BLE001 - no house, no choices
            return []
        return [{"entity": f"room:{r}", "name": f"{r.replace('_', ' ')} light"} for r in rooms]

    async def save(self, data: dict[str, Any], source: str) -> dict[str, Any]:
        """Turn it on or off and pick each person's light. Only a person may; every light is checked."""
        if source not in PERSON:
            raise PermissionError("only you can change the wake light")
        cfg = self.config()
        raw = data.get("profiles", cfg["profiles"])
        if not isinstance(raw, list) or len(raw) > MAX_PEOPLE:
            raise ValueError(f"up to {MAX_PEOPLE} people, as a list")
        profiles = [wl.Profile.from_dict(dict(r)) for r in raw]
        names = [p.name.strip().lower() for p in profiles]
        if len(set(names)) != len(names):
            raise ValueError("each person needs their own name")
        allowed = {c["entity"] for c in await self.choices()}
        for p in profiles:
            if p.entity not in allowed:
                raise ValueError(f"{p.entity} isn't a light or plug this house has")
        on = data.get("on", cfg["on"])
        if not isinstance(on, bool):
            raise ValueError("on is true or false")
        if on and not profiles:
            raise ValueError("pick a light or plug first")
        self._save(KEY, {"on": on, "profiles": [p.to_dict() for p in profiles]})
        return self.status()

    def status(self) -> dict[str, Any]:
        cfg = self.config()
        return {"on": cfg["on"], "profiles": cfg["profiles"], "about": wl.WORDING}

    # ------------------------------------------------------------------ the night's inputs
    def _senses(self) -> Any:
        """Senses, when it is on and keeps the house's motion: then it is the one record, not a second copy here."""
        senses = self.senses_fn()
        return senses if senses is not None and getattr(senses, "on", False) and hasattr(senses, "history") else None

    def note_motion(self, room: str, when: datetime) -> None:
        if self._senses() is None:  # with senses on, its history has it already
            self.motion.append((str(room), when.astimezone(UTC)))

    def motion_since(self, since: datetime) -> list[tuple[str, datetime]]:
        """Every room's movements (when each started) since then: from senses' history, else from memory."""
        senses = self._senses()
        if senses is not None:
            try:
                rows = senses.history.since(since.timestamp())
                return [(str(r["key"]), datetime.fromtimestamp(float(r["at"]), UTC)) for r in rows
                        if r["kind"] == "motion" and r["state"] == "on"]
            except Exception:  # noqa: BLE001 - an unreadable history: what this run saw itself
                log.debug("wake light: senses history unread", exc_info=True)
        return [(r, t) for r, t in self.motion if t >= since]

    async def _on_motion(self, event: Any) -> None:
        data = getattr(event, "data", event) or {}
        if data.get("active") and data.get("room"):
            self.note_motion(str(data["room"]), self.clock.now())

    def _watch_asleep(self, day: date) -> datetime | None:
        value = self._load(WATCH_KEY, {}).get(day.isoformat())
        try:
            moment = datetime.fromisoformat(str(value)) if value else None
        except ValueError:
            return None
        return moment if moment is not None and moment.tzinfo is not None else None

    def _history(self) -> list[dict[str, Any]]:
        return [h for h in self._load(HIST_KEY, []) if isinstance(h, dict)]

    def _recent(self, p: wl.Profile, day: date) -> tuple[list[float], str]:
        """Nights before this one, newest first: the watch's, else the app's own record of past wake-ups."""
        if p.watch:
            try:
                rows = self.db.query(
                    f"SELECT date, sleep_hours FROM health_daily WHERE date<? AND date>=? AND sleep_hours>0 AND {REAL} "
                    "ORDER BY date DESC", (day.isoformat(), (day - timedelta(days=wl.LOOK_BACK)).isoformat()))
            except Exception:  # noqa: BLE001 - no health table, no watch nights
                rows = []
            hours = [float(r["sleep_hours"]) for r in rows]
            if len(hours) >= 2:
                return hours, "your watch"
        own = []
        for h in reversed(self._history()):
            if h.get("name") != p.name or not h.get("started_at") or not h.get("asleep"):
                continue
            if not (day - timedelta(days=wl.LOOK_BACK) <= date.fromisoformat(h["day"]) < day):
                continue
            span = datetime.fromisoformat(h["started_at"]) - datetime.fromisoformat(h["asleep"])
            own.append(round(span.total_seconds() / 3600, 2))
        return own, "my own record of past wake-ups"

    async def _first_event(self, day: date, tz: Any, now: datetime) -> tuple[tuple[datetime, str] | None, datetime | None]:
        cached = self._calendar.get(day.isoformat())
        if cached and now - cached[0] < CALENDAR_EVERY:
            return cached[1], cached[2]
        first: tuple[datetime, str] | None = None
        wake: datetime | None = None
        google = self.google
        if google is not None and getattr(google, "name", "") != "fixture":  # sample events aren't the user's day
            start = datetime.combine(day, time(0, 0), tzinfo=tz)
            try:
                events = await google.events(start, start + timedelta(days=1))
            except Exception:  # noqa: BLE001 - no calendar, no calendar reason
                events = []
                log.debug("wake light: calendar read failed", exc_info=True)
            timed = []
            for ev in events or []:
                if ev.get("all_day"):
                    continue
                try:
                    at = datetime.fromisoformat(str(ev["start"]).replace("Z", "+00:00"))
                except (KeyError, ValueError):
                    continue
                at = at if at.tzinfo else at.replace(tzinfo=tz)
                local = at.astimezone(tz)
                if local.date() == day and local.time() >= wl.EVENT_FROM:
                    timed.append((at, str(ev.get("title") or "your first event")))
            if timed:
                first = min(timed, key=lambda e: e[0])
            if first is not None and self.morningplan is not None:
                try:
                    plan = await self.morningplan.plan(day)
                    if plan and plan.get("wake_iso"):
                        wake = datetime.fromisoformat(plan["wake_iso"])
                except Exception:  # noqa: BLE001
                    log.debug("wake light: morning plan failed", exc_info=True)
        self._calendar[day.isoformat()] = (now, first, wake)
        return first, wake

    async def _sunrise(self, p: wl.Profile, day: date, tz: Any) -> tuple[datetime | None, bool]:
        """Today's sunrise, and whether the sunrise lamp automation is on for this same light (read once)."""
        key = f"{day.isoformat()}|{p.entity}"
        if key in self._sun:
            return self._sun[key]
        found: tuple[datetime | None, bool] = (None, False)
        reader = self.sunrise_fn
        if reader is None and getattr(self.home, "mode", "") == "live" and hasattr(self.home, "map"):
            async def reader(home: Any, _day: date) -> dict[str, Any]:
                from ..hal import sunrise_lamp

                return await sunrise_lamp.read(home)
        if reader is not None:
            try:
                info = await reader(self.home, day)
                same = bool(info.get("available") and info.get("on") and info.get("entity_id") == p.entity)
                rise = datetime.fromisoformat(str(info["next_sunrise"])) if info.get("next_sunrise") else None
                if rise is not None and rise.astimezone(tz).date() > day:
                    rise = wl.local_at(day, time(0, 0), tz)  # sun.sun shows tomorrow's: today's has passed
                found = (rise, same)
            except Exception:  # noqa: BLE001 - unread: no sunrise reason
                log.debug("wake light: sunrise lamp read failed", exc_info=True)
        self._sun[key] = found
        return found

    def _asks(self) -> dict[str, Any]:
        return self._load(ASK_KEY, {})

    async def night(self, p: wl.Profile, day: date, now: datetime, people: int) -> wl.Night:
        tz = now.tzinfo
        ask = (self._asks().get(p.name) or {}).get(day.isoformat()) or {}
        recent, recent_from = self._recent(p, day)
        first, wake = await self._first_event(day, tz, now) if p.calendar else (None, None)
        sunrise, same = await self._sunrise(p, day, tz)
        try:
            mode = (await self.home.get_state()).get("mode")
        except Exception:  # noqa: BLE001
            mode = None
        away = mode == "away" or (p.presence and bool(self.away_fn()))
        since = wl.local_at(day - timedelta(days=1), wl.WATCH_FROM, tz)
        motion = self.motion_since(since)
        if p.up_rooms is not None:
            up = [r for r in p.up_rooms if r != p.bedroom]
        else:  # with two people, someone else up and about doesn't mean this person is
            up = sorted({r for r, _ in motion} - {p.bedroom}) if people == 1 else []
        return wl.Night(day=day, tz=tz, watch_asleep=self._watch_asleep(day) if p.watch else None, motion=motion,
                        recent_hours=recent, recent_from=recent_from, first_event=first, plan_wake=wake,
                        sunrise=sunrise, sunrise_lamp_same=same, skip=bool(ask.get("skip")),
                        until=str(ask.get("until") or ""), away=away, up_rooms=up)

    # ------------------------------------------------------------------ each look
    def _runs(self) -> dict[str, Any]:
        return self._load(RUN_KEY, {})

    def _record(self, p: wl.Profile, run: wl.Run, dimmed: bool, target: datetime | None) -> None:
        hist = [h for h in self._history() if not (h.get("name") == p.name and h.get("day") == run.day)]
        hist.append({"name": p.name, "day": run.day, "started_at": run.started_at, "start_reason": run.start_reason,
                     "reasons": list(run.reasons), "asleep": run.asleep, "asleep_from": run.asleep_from,
                     "done_reason": run.done_reason, "dimmed": dimmed, "entity": p.entity,
                     "target": target.isoformat() if target else ""})
        self._save(HIST_KEY, hist[-HIST_KEEP:])

    async def _overdue(self, now: datetime) -> list[dict[str, Any]]:
        """A light this started and hasn't switched off yet goes off once its time is up: on any day, at any hour,
        with the wake light on or off, so a restart or a stopped app never leaves it on."""
        runs = self._runs()
        entities = {p.name: (p.entity, p.dimmable) for p in self.profiles()}
        out: list[dict[str, Any]] = []
        for name, raw in list(runs.items()):
            if not isinstance(raw, dict) or not raw.get("started_at") or raw.get("done"):
                continue
            try:
                started = datetime.fromisoformat(raw["started_at"]).astimezone(UTC)
                due = min(datetime.fromisoformat(raw.get("off_due") or raw["started_at"]).astimezone(UTC),
                          started + timedelta(minutes=wl.ON_MAX_MIN))
            except (TypeError, ValueError):
                continue
            if now.astimezone(UTC) < due:
                continue
            entity, dimmable = entities.get(name) or (raw.get("entity") or "", None)
            if not entity:
                continue
            device = Device(self.home, entity, dimmable)
            try:
                light_on, _ = await device.read()
                if light_on is not False:
                    await device.off()
            except Exception as exc:  # noqa: BLE001 - tried again on the next look
                log.warning("wake light: %s didn't switch off (%s); trying again", entity, str(exc) or type(exc).__name__)
                continue
            raw.update(done=True, done_reason=f"its {wl.minutes(wl.ON_MAX_MIN)} were up" if light_on is not False else "it was already off")
            runs[name] = raw
            self._save(RUN_KEY, runs)
            out.append({"name": name, "action": "off", "level": 0, "reason": raw["done_reason"], "entity": entity,
                        "at": now.isoformat()})
        return out

    async def tick(self) -> list[dict[str, Any]]:
        """One look at the morning. Returns what was done, for the log and the tests."""
        now = self.clock.now()
        done = await self._overdue(now)
        if not self.on:
            return done
        if not MORNING_FROM <= now.hour < MORNING_UNTIL:
            return done
        day = now.date()
        profiles = self.profiles()
        runs = self._runs()
        for p in profiles:
            run = wl.Run.from_dict(runs.get(p.name), day)
            if run.done:
                continue
            device = Device(self.home, p.entity, p.dimmable)
            try:
                light_on, dimmable = await device.read()
            except Exception as exc:  # noqa: BLE001 - a refused or missing light is never switched
                log.warning("wake light: %s can't be used (%s)", p.entity, type(exc).__name__)
                continue
            used_by = ""
            for other in profiles:
                if other.name != p.name and other.entity == p.entity:
                    o = wl.Run.from_dict(runs.get(other.name), day)
                    if o.started_at:
                        used_by = other.name
            night = await self.night(p, day, now, len(profiles))
            plan = wl.plan_morning(p, night, now)
            d = wl.decide(p, night, plan, run, wl.Live(light_on, dimmable, used_by), now)
            if d.action in ("wait", "nothing"):
                continue
            try:
                if d.action == "start":
                    await device.on(d.level, dimmable)
                    run.started_at = now.astimezone(UTC).isoformat()
                    on_for = min(int(p.stay_on_minutes), wl.ON_MAX_MIN)
                    run.off_due = (now.astimezone(UTC) + timedelta(minutes=on_for)).isoformat()
                    run.level, run.finished_ramp = d.level, d.level >= 100 or not dimmable
                    run.start_reason, run.reasons = d.reason, list(plan.reasons)
                    run.asleep, run.asleep_from = plan.asleep.isoformat(), plan.asleep_from
                    self._record(p, run, dimmable and int(p.ramp_minutes) > 0, plan.target)
                elif d.action == "ramp":
                    await device.on(d.level, dimmable)
                    run.level, run.finished_ramp = d.level, d.level >= 100
                elif d.action == "off":
                    await device.off()
                    run.done, run.done_reason = True, d.reason
                else:  # end
                    run.done, run.done_reason = True, d.reason
                    if not run.started_at:
                        run.reasons = list(plan.reasons)
                        self._record(p, run, False, plan.target)
            except Exception as exc:  # noqa: BLE001 - tried again on the next look
                log.warning("wake light: %s didn't take it (%s); trying again", p.entity, str(exc) or type(exc).__name__)
                continue
            runs[p.name] = asdict(run)
            self._save(RUN_KEY, runs)
            done.append({"name": p.name, "action": d.action, "level": d.level, "reason": d.reason,
                         "entity": p.entity, "at": now.isoformat()})
        return done

    # ------------------------------------------------------------------ what the user says
    def _pick(self, who: str) -> tuple[wl.Profile | None, str]:
        profiles = self.profiles()
        if who:
            found = [p for p in profiles if p.name.lower() == who.lower()]
            return (found[0], "") if found else (None, f"There's no wake-up for {who}. "
                                                        f"Set up: {', '.join(p.name for p in profiles) or 'nobody yet'}.")
        if len(profiles) == 1:
            return profiles[0], ""
        if not profiles:
            return None, "The wake light has no light picked yet."
        names = " or ".join(p.name for p in profiles)
        return None, f"Whose wake-up, {names}? Say it with the name, like \"not tomorrow for {profiles[0].name}\"."

    def _set_ask(self, p: wl.Profile, day: date, value: dict[str, Any] | None) -> None:
        asks = self._asks()
        mine = {d: v for d, v in (asks.get(p.name) or {}).items() if d >= (day - timedelta(days=7)).isoformat()}
        if value:
            mine[day.isoformat()] = value
        else:
            mine.pop(day.isoformat(), None)
        asks[p.name] = mine
        self._save(ASK_KEY, asks)

    def _today_record(self, p: wl.Profile, now: datetime) -> dict[str, Any]:
        mine = [h for h in self._history() if h.get("name") == p.name]
        return mine[-1] if mine else {}

    async def answer(self, text: str, source: str) -> str | None:
        """The wake light's phrases, answered in code. None: not one of them (the brain takes it)."""
        found = wl.parse(text)
        if found is None:
            return None
        kind, info = found
        if not self.on and kind != "switch":
            return None  # off: "not tomorrow" is someone else's business
        if kind in ("skip", "unskip", "until", "too_early", "reset", "switch") and source not in PERSON:
            return "Only you can change the wake light."
        now = self.clock.now()
        tz = now.tzinfo
        if kind == "switch":
            return await self._switch(bool(info["on"]), source)
        p, problem = self._pick(info.get("who", ""))
        if kind == "why" and p is None and not info.get("who"):
            woke = [q for q in self.profiles() if self._today_record(q, now).get("day") == now.date().isoformat()
                    and self._today_record(q, now).get("started_at")]
            p, problem = (woke[0], "") if len(woke) == 1 else (None, problem)
        if p is None:
            return problem
        name = p.name if len(self.profiles()) > 1 else ""
        who = f" for {p.name}" if name else ""
        if kind == "why":
            return wl.explain(self._today_record(p, now), tz, name) + " " + wl.WORDING
        if kind == "skip":
            day = wl.coming_morning(now, tz)
            self._set_ask(p, day, {"skip": True})
            return (f"Okay, no wake light{who} on {day.strftime('%A')} morning. "
                    "Say \"wake me tomorrow after all\" to put it back.")
        if kind == "unskip":
            day = wl.coming_morning(now, tz)
            self._set_ask(p, day, None)
            return f"Okay, the wake light is back on for {day.strftime('%A')} morning{who}."
        if kind == "until":
            at = info["at"]
            if not wl.until_ok(at):
                return "I can move the wake light to between 4 AM and noon. Say a time like \"until 8\"."
            local = now.astimezone(tz)
            run = wl.Run.from_dict(self._runs().get(p.name), local.date())
            today_ok = time(3, 0) <= local.time() < wl.hm(at) and not run.done
            day = local.date() if today_ok else wl.coming_morning(now, tz)
            self._set_ask(p, day, {"until": at})
            note = ""
            if today_ok and run.started_at:  # it's on now: off, and it comes back at the new time
                try:
                    await Device(self.home, p.entity, p.dimmable).off()
                except Exception:  # noqa: BLE001
                    note = " I couldn't switch the light off just now, so check it."
                runs = self._runs()
                runs[p.name] = asdict(wl.Run(day=day.isoformat()))
                self._save(RUN_KEY, runs)
            first, _ = await self._first_event(day, tz, now) if p.calendar else (None, None)
            until = wl.local_at(day, wl.hm(at), tz)
            if first is not None and first[0].astimezone(UTC) < until + timedelta(minutes=wl.EVENT_LEAD_MIN):
                note += f" Heads up: {first[1]} is at {wl.clock(first[0], tz)}."
            when = "this morning" if day == local.date() else f"on {day.strftime('%A')}"
            return f"Okay, I'll let you sleep until {wl.clock(until, tz)} {when}{who}.{note}"
        if kind == "too_early":
            rec = self._today_record(p, now)
            started = datetime.fromisoformat(rec["started_at"]) if rec.get("started_at") else None
            if started is None or now - started > timedelta(hours=18):
                return "I haven't turned the wake light on for you today, so there's nothing to move."
            before = int(p.later_minutes)
            p.later_minutes = min(wl.TOO_EARLY_MAX, before + wl.TOO_EARLY_STEP)
            self._store_profiles([p if q.name == p.name else q for q in self.profiles()])
            return wl.too_early_reply(before, p.later_minutes, p.window_end)
        if kind == "reset":
            p.later_minutes = 0
            self._store_profiles([p if q.name == p.name else q for q in self.profiles()])
            return f"Okay, wake-ups{who} go back to my plan's own time."
        # when
        local = now.astimezone(tz)
        run = wl.Run.from_dict(self._runs().get(p.name), local.date())
        day = local.date() if local.time() < wl.hm(p.window_end) and not run.done and local.hour >= 3 \
            else wl.coming_morning(now, tz)
        night = await self.night(p, day, now, len(self.profiles()))
        if night.skip:
            return f"No wake light on {day.strftime('%A')}{who}: you said not tomorrow."
        plan = wl.plan_morning(p, night, now)
        return (f"Right now it works out to {wl.clock(plan.target, tz)} on {day.strftime('%A')}{who}. "
                + " ".join(plan.reasons) + " I work it out again in the morning from how the night went.")

    async def _switch(self, on: bool, source: str) -> str:
        profiles = self.profiles()
        if on and not profiles:
            return "Pick the light or plug first: tell me which one, or use Settings."
        cfg = self.config()
        self._save(KEY, {"on": on, "profiles": cfg["profiles"]})
        if not on:
            return "The wake light is off. Nothing switches on in the morning until you turn it back on."
        lights = ", ".join(f"{p.name}: {p.entity} ({p.window_start} to {p.window_end})" for p in profiles)
        return f"The wake light is on. {lights}. {wl.WORDING}"

    # ------------------------------------------------------------------ lifecycle
    def attach(self) -> None:
        if self.bus is not None and self._unsub is None:
            self._unsub = self.bus.subscribe("sensor.motion", self._on_motion)

    def start(self, interval: float = 30.0) -> None:
        async def loop() -> None:
            while True:
                try:
                    await self.tick()
                except Exception:  # noqa: BLE001
                    log.exception("the wake light's look failed")
                await asyncio.sleep(interval)

        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(loop(), name="wake-light")

    async def stop(self) -> None:
        if self._unsub is not None:
            self._unsub()
            self._unsub = None
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None


def register_wake_light_tools(registry: Any, wake: WakeLight) -> None:
    from ..skills.registry import Tool, obj_schema

    async def handle(a: dict[str, Any], c: Any) -> Any:
        action = str(a.get("action") or "status")
        source = getattr(c, "source", "")
        if action == "status":
            return {**wake.status(), "choices": await wake.choices()}
        if source not in PERSON:
            return {"status": "refused", "message": "Only the user can change the wake light."}
        if action == "setup":
            raw = {k: a[k] for k in ("name", "entity", "window_start", "window_end", "sleep_hours") if k in a}
            if "entity" not in raw:
                return {"error": "say which light or plug", "choices": await wake.choices()}
            raw.setdefault("name", "me")
            keep = [p.to_dict() for p in wake.profiles() if p.name.lower() != str(raw["name"]).lower()]
            try:
                return await wake.save({"on": True, "profiles": [*keep, raw]}, source)
            except (ValueError, PermissionError) as exc:
                return {"error": str(exc), "choices": await wake.choices()}
        phrase = {"off": "turn off the wake light", "on": "turn on the wake light", "explain": "why did you wake me",
                  "skip_tomorrow": "not tomorrow", "too_early": "that was too early",
                  "when": "when will you wake me"}.get(action)
        if action == "sleep_until" and a.get("until"):
            phrase = f"let me sleep until {a['until']}"
        if phrase is None:
            return {"error": f"unknown action {action}"}
        if a.get("name") and action not in ("off", "on"):
            phrase += f" for {a['name']}"
        said = await wake.answer(phrase, source)
        return {"text": said or "The wake light is off."}

    registry.register(Tool(
        "wake_light",
        "The wake light: one light or plug the user picked comes on gently in the morning, worked out from the sleep "
        "start the user's watch reports (or bedroom motion), recent short nights and the first calendar event. Off "
        "until the user turns it on. Actions: status, setup (entity, name, window_start, window_end, sleep_hours), "
        "on, off, explain (why it woke the user when it did), skip_tomorrow, sleep_until (until, like 08:00), "
        "too_early, when. It doesn't track sleep stages or cycles; never say it does, and give no health advice.",
        obj_schema({"action": {"type": "string", "enum": ["status", "setup", "on", "off", "explain", "skip_tomorrow",
                                                          "sleep_until", "too_early", "when"]},
                    "entity": {"type": "string"}, "name": {"type": "string"},
                    "window_start": {"type": "string"}, "window_end": {"type": "string"},
                    "sleep_hours": {"type": "number", "minimum": 4, "maximum": 11},
                    "until": {"type": "string"}}, ["action"]),
        handle, category="house", skill_callable=False))
