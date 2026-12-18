"""The automations engine (D16-7): keeps the user's rules, runs the ones that are on, and writes down why each
run happened or didn't.

- Triggers: ``device.changed`` and ``presence.changed`` from the bus; a minute loop for time, sunrise and sunset
  and calendar triggers; a mail check every few minutes.
- Each run: cooldown and hourly limits, quiet hours, conditions, the delay, the conditions again, then the actions
  in order. One history row per run or skip with the reason, and an undo entry for the house changes.
- Loop protection: every change a rule makes carries the source ``rule:<id>`` and never starts a device rule; a
  cooldown; at most 6 runs an hour per rule and 30 for all rules, after which the rule switches itself off and says so.
- Safety: the rule is checked again before every run, so a row edited on disk can't change a lock, the garage, the
  alarm or a camera, or put the house in away mode or take it out of it. A message or money action only puts a
  question to the user. Only their own words ("say") are spoken; mail, calendar and questions go to the screen and phone.
- A rule that a sensor or a mail starts never turns a light on while "Sensor lights" is off (how the house is shut
  off) or the house is away, the same as the app's own sensor lights.
- The event log (presence, device and mail events, and a daily house snapshot) is kept 15 days for the dry run. Mail is
  only read while there is a rule that starts from mail.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import secrets
import time
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable

from ..hal.offline import NotResponding, not_responding
from . import logic
from .rule import (MAX_TEXT, Refused, _device_text, action_text, condition_text, readable, resolve_rooms, trigger_text,
                   validate)

log = logging.getLogger(__name__)

SQL = """
CREATE TABLE IF NOT EXISTS automations(
    id TEXT PRIMARY KEY, data TEXT NOT NULL, sentence TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 0,
    checked TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', created REAL NOT NULL, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS automation_runs(
    id INTEGER PRIMARY KEY AUTOINCREMENT, rule_id TEXT NOT NULL, at REAL NOT NULL, outcome TEXT NOT NULL,
    why TEXT NOT NULL DEFAULT '', did TEXT NOT NULL DEFAULT '[]', undo_id INTEGER);
CREATE INDEX IF NOT EXISTS automation_runs_rule ON automation_runs(rule_id, at);
CREATE TABLE IF NOT EXISTS automation_events(
    id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, kind TEXT NOT NULL, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS automation_events_at ON automation_events(at);
"""

MAX_RULES = 50
PER_RULE_HOUR, ALL_HOUR = 6, 30
KEEP_EVENTS_DAYS = 15
KEEP_RUNS = 2000
MAIL_EVERY_S = 300
CATCH_UP_MIN = 5  # minutes a late minute loop still runs, so a busy moment doesn't skip 7:00
ECHO_S = 120  # a device that reports a rule's change back without the rule's source (Home Assistant does)
CALENDAR_EVERY_S = 600
KEEP_EVENT_ROWS = 100_000
SOURCE = "rule:"

Sleep = Callable[[float], Awaitable[None]]
ModelCall = Callable[[str, str, int], Awaitable[str]]


def digest(rule: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(rule, sort_keys=True).encode()).hexdigest()[:16]


def _room_names(house: dict[str, Any]) -> dict[str, str]:
    return {k: str(v.get("name") or k) for k, v in (house.get("rooms") or {}).items()}


def _rule_of(row: dict[str, Any]) -> dict[str, Any]:
    try:
        rule = json.loads(row["data"])
    except ValueError:
        return {}
    return rule if isinstance(rule, dict) else {}


class NotFound(KeyError):
    pass


class Automations:
    def __init__(self, db: Any, bus: Any, clock: Any, home: Any, notifier: Any, undo: Any = None,
                 presence: Callable[[], str] = lambda: "unknown", lat: float | None = None, lon: float | None = None,
                 google: Any = None, usps: Any = None, time_fn: Callable[[], float] = time.time,
                 sleep: Sleep = asyncio.sleep, sensor_lights: Callable[[], bool] = lambda: True) -> None:
        self.db, self.bus, self.clock, self.home = db, bus, clock, home
        self.notifier, self.undo, self.presence = notifier, undo, presence
        self.lat, self.lon, self.google, self.usps = lat, lon, google, usps
        self._time, self._sleep, self.sensor_lights = time_fn, sleep, sensor_lights
        self.db.conn.executescript(SQL)
        self._states: dict[tuple[str, str], str] = {}  # last known device states, for edge triggers
        self._presence = "unknown"
        self._last_minute: datetime | None = None
        self._snapshot_day = ""
        self._seen_mail: set[str] | None = None
        self._unsubs: list[Callable[[], None]] = []
        self._tasks: list[asyncio.Task[Any]] = []
        self._pending: set[asyncio.Task[Any]] = set()
        self._asked: dict[tuple[str, str], tuple[str, float]] = {}  # what rules just asked the house for
        self._busy: set[str] = set()  # rules waiting in a delay or partway through their actions
        self._calendar: tuple[float, list[dict[str, Any]]] = (0.0, [])

    # ------------------------------------------------------------------ rules
    async def _house(self) -> dict[str, Any]:
        """The house now, or {} when it can't be read: an offline house's "closed" and "home" are made up."""
        try:
            state = await self.home.get_state()
        except Exception:  # noqa: BLE001
            return {}
        return {} if state.get("connected") is False else state

    async def rooms(self) -> dict[str, str]:
        return _room_names(await self._house())

    async def save(self, rule: dict[str, Any], sentence: str = "", rule_id: str = "") -> dict[str, Any]:
        """Check and save a rule as a draft (off). Editing a rule switches it off until its new dry run."""
        rules = validate(rule)
        house = await self._house()
        rooms = _room_names(house)
        rules = resolve_rooms(rules, rooms)
        for a in rules["actions"]:
            if a["type"] == "light" and (house.get("rooms") or {}).get(a["room"], {}).get("no_light"):
                raise ValueError(f"There's no bulb in the {rooms[a['room']]} yet, so there's nothing to switch there.")
        now = self._time()
        if rule_id:
            self.get(rule_id)
            self.db.execute("UPDATE automations SET data=?, sentence=COALESCE(NULLIF(?, ''), sentence), active=0, "
                            "checked='', note='', updated=? WHERE id=?",
                            (json.dumps(rules), sentence[:MAX_TEXT], now, rule_id))
        else:
            count = self.db.one("SELECT COUNT(*) AS n FROM automations")
            if count and count["n"] >= MAX_RULES:
                raise ValueError(f"You can keep {MAX_RULES} rules. Remove one first.")
            rule_id = "r" + secrets.token_hex(4)
            self.db.execute("INSERT INTO automations(id, data, sentence, created, updated) VALUES(?,?,?,?,?)",
                            (rule_id, json.dumps(rules), sentence[:MAX_TEXT], now, now))
        return self.get(rule_id, rooms)

    def _row(self, rule_id: str) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM automations WHERE id=?", (rule_id,))
        if row is None:
            raise NotFound(rule_id)
        return row

    def get(self, rule_id: str, rooms: dict[str, str] | None = None) -> dict[str, Any]:
        row = self._row(rule_id)
        rule = _rule_of(row)
        try:
            text = readable(rule, rooms)
        except (KeyError, TypeError, ValueError, IndexError, AttributeError):
            text = "This rule can't be read. Remove it and make it again."
        return {"id": row["id"], "rule": rule, "text": text, "sentence": row["sentence"],
                "on": bool(row["active"]), "checked": row["checked"] == digest(rule), "note": row["note"],
                "created": row["created"], "updated": row["updated"]}

    def all(self, rooms: dict[str, str] | None = None) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT id FROM automations ORDER BY created")
        return [self.get(r["id"], rooms) for r in rows]

    def delete(self, rule_id: str) -> None:
        self._row(rule_id)
        self.db.execute("DELETE FROM automations WHERE id=?", (rule_id,))
        self.db.execute("DELETE FROM automation_runs WHERE rule_id=?", (rule_id,))

    def mark_checked(self, rule_id: str, rule: dict[str, Any]) -> None:
        """The dry run of exactly this rule was shown. Only then can it be switched on."""
        self.db.execute("UPDATE automations SET checked=? WHERE id=? AND data=?",
                        (digest(rule), rule_id, json.dumps(rule)))

    def switch(self, rule_id: str, on: bool) -> dict[str, Any]:
        item = self.get(rule_id)
        if on and not item["checked"]:
            raise PermissionError("Run the dry run first, so you can see when this rule would have run.")
        if on:
            validate(item["rule"])  # a row changed on disk is refused here too
        self.db.execute("UPDATE automations SET active=?, note='', updated=? WHERE id=?",
                        (1 if on else 0, self._time(), rule_id))
        return self.get(rule_id)

    def active(self) -> list[tuple[str, dict[str, Any]]]:
        """The rules that are on. One that can't be read never starts."""
        out = []
        for row in self.db.query("SELECT id, data FROM automations WHERE active=1 ORDER BY created"):
            rule = _rule_of(row)
            if isinstance(rule.get("trigger"), dict):
                out.append((row["id"], rule))
        return out

    async def draft(self, sentence: str, model_call: ModelCall | None = None) -> dict[str, Any]:
        """A sentence in the user's words becomes a draft rule (off). The plain parser first; the model only for a
        sentence it can't read, and the model's answer passes the same validator."""
        from .parse import NotUnderstood, parse, parse_with_model

        sentence = " ".join(str(sentence or "").split())
        if not sentence:
            raise ValueError("Say what the rule should do.")
        if len(sentence) > MAX_TEXT:
            raise ValueError(f"Keep it under {MAX_TEXT} characters.")
        try:
            rule = parse(sentence)
        except NotUnderstood:
            if model_call is None:
                raise
            rule = await parse_with_model(sentence, model_call)
        return await self.save(rule, sentence)

    async def preview(self, rule_id: str) -> dict[str, Any]:
        """What the card shows before anything is switched on: what starts the rule, what the house says right now
        (read, never changed), and what the rule would do. Looking at it changes nothing and arms nothing."""
        rule = validate(self.get(rule_id)["rule"])
        world = await self._world()
        parts = [p for p in [rule["trigger"], *rule["conditions"]] if p["type"] == "device"]
        now: list[str] = []
        for part in parts:
            state = logic.device_state(part["kind"], part["id"], world.house)
            words = _device_text({**part, "is": state}, state, world.rooms, False) if state else ""
            line = f"{words[:1].upper()}{words[1:]} right now." if words else \
                f"I can't read the {str(part['id']).replace('_', ' ')} {part['kind'].replace('_', ' ')} right now."
            if line not in now:
                now.append(line)
        if any(c["type"] in ("dark", "light") for c in rule["conditions"]):
            now.append("It's dark out right now." if logic.is_dark(world.moment, self.lat, self.lon)
                       else "It's light out right now.")
        if any(c["type"] == "presence" for c in rule["conditions"]):
            now.append({"home": "Someone is home right now.", "away": "Nobody is home right now."}.get(
                world.presence, "I can't tell whether anyone is home right now."))
        ok, why = logic.check_all(rule["conditions"], world)
        head = trigger_text(rule["trigger"], world.rooms)
        conds = [condition_text(c, world.rooms) for c in rule["conditions"]]
        acts = [action_text(a, world.rooms) for a in rule["actions"]]
        return {"id": rule_id, "trigger": head + (", if " + " and ".join(conds) if conds else ""), "now": now,
                "would": [a[:1].upper() + a[1:] for a in acts],
                "if_now": "It would run if it were checked right now." if ok else
                          f"It would not run right now: {why.replace(' was ', ' is ').replace(' were ', ' are ')}.",
                "changes_house": any(a["type"] in ("light", "thermostat", "house_mode") for a in rule["actions"])}

    async def dry_run(self, rule_id: str) -> dict[str, Any]:
        """What this rule would have done over the last 14 days. Seeing it is what allows switching it on."""
        from . import dryrun

        item = self.get(rule_id)
        rule = validate(item["rule"])
        now = self.clock.now()
        calendar: list[dict[str, Any]] = []
        if rule["trigger"]["type"] == "calendar" and self.google is not None:
            try:
                calendar = await self.google.events(now - timedelta(days=dryrun.DAYS), now)
            except Exception:  # noqa: BLE001
                calendar = []
        events = self.events_since(now.timestamp() - KEEP_EVENTS_DAYS * 86400)
        quiet = (str(getattr(self.notifier, "quiet_start", "22:00") or "22:00"),
                 str(getattr(self.notifier, "quiet_end", "08:00") or "08:00"))
        rooms = await self.rooms()
        result = await asyncio.to_thread(  # 20,160 minutes to look at: never on the app's own loop
            lambda: dryrun.run(rule, events, now, lat=self.lat, lon=self.lon, calendar=calendar, rooms=rooms,
                               quiet=quiet))
        self.mark_checked(rule_id, item["rule"])
        return {**result, "id": rule_id}

    # ------------------------------------------------------------------ history
    def _history(self, rule_id: str, outcome: str, why: str, did: list[str] | None = None,
                 undo_id: int | None = None) -> dict[str, Any]:
        cur = self.db.execute("INSERT INTO automation_runs(rule_id, at, outcome, why, did, undo_id) VALUES(?,?,?,?,?,?)",
                              (rule_id, self._time(), outcome, why[:400], json.dumps(did or []), undo_id))
        self.db.execute("DELETE FROM automation_runs WHERE id NOT IN (SELECT id FROM automation_runs ORDER BY id DESC "
                        "LIMIT ?)", (KEEP_RUNS,))
        return {"id": int(cur.lastrowid), "rule_id": rule_id, "outcome": outcome, "why": why, "did": did or [],
                "undo_id": undo_id}

    def history(self, rule_id: str = "", limit: int = 50) -> list[dict[str, Any]]:
        sql, args = "SELECT * FROM automation_runs", list[Any]()
        if rule_id:
            sql, args = sql + " WHERE rule_id=?", [rule_id]
        rows = self.db.query(sql + " ORDER BY id DESC LIMIT ?", (*args, max(1, min(limit, 200))))
        return [{**r, "did": json.loads(r["did"] or "[]")} for r in rows]

    def _ran_since(self, seconds: float, rule_id: str = "") -> int:
        args: list[Any] = [self._time() - seconds]
        sql = "SELECT COUNT(*) AS n FROM automation_runs WHERE outcome IN ('ran', 'failed') AND at>?"
        if rule_id:
            sql, args = sql + " AND rule_id=?", [*args, rule_id]
        row = self.db.one(sql, args)
        return int(row["n"]) if row else 0

    async def undo_run(self, run_id: int) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM automation_runs WHERE id=?", (run_id,))
        if row is None or not row.get("undo_id") or self.undo is None:
            raise NotFound(run_id)
        entry = self.undo.pending(int(row["undo_id"]))
        inverse = entry["inverse"] if entry else {}
        for room, light in (inverse.get("lights") or {}).items():  # taking a rule back never starts another one
            self._note_ask("light", room, "on" if light.get("on") else "off")
        if inverse.get("mode"):
            self._note_ask("house_mode", "house", str(inverse["mode"]))
        if (inverse.get("thermostat") or {}).get("mode"):
            self._note_ask("thermostat", "thermostat", str(inverse["thermostat"]["mode"]))
        return dict(await self.undo.undo(int(row["undo_id"])))

    # ------------------------------------------------------------------ event log (for the dry run)
    def log_event(self, kind: str, data: dict[str, Any], at: float | None = None) -> None:
        self.db.execute("INSERT INTO automation_events(at, kind, data) VALUES(?,?,?)",
                        (self._time() if at is None else at, kind, json.dumps(data)))

    def events_since(self, since: float) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT at, kind, data FROM automation_events WHERE at>=? ORDER BY at, id", (since,))
        return [{**json.loads(r["data"]), "at": r["at"], "event": r["kind"]} for r in rows]

    def prune(self) -> None:
        self.db.execute("DELETE FROM automation_events WHERE at<?", (self._time() - KEEP_EVENTS_DAYS * 86400,))
        self.db.execute("DELETE FROM automation_events WHERE id NOT IN (SELECT id FROM automation_events ORDER BY id "
                        "DESC LIMIT ?)", (KEEP_EVENT_ROWS,))

    async def snapshot(self) -> None:
        """Once a day the dry run gets a starting point for the house state."""
        state = await self._house()
        if not state:
            return
        self.log_event("snapshot", {"house": logic.compact_house(state), "presence": self.presence()})
        self._snapshot_day = self.clock.now().date().isoformat()

    # ------------------------------------------------------------------ triggers
    async def on_device(self, event: Any) -> None:
        data = event.data if hasattr(event, "data") else dict(event)
        parsed = logic.from_device_event(data)
        if parsed is None:
            return
        kind, ident, state = parsed
        before = self._states.get((kind, ident))
        self._states[(kind, ident)] = state
        source = str(data.get("source") or "")
        if not source.startswith(SOURCE) and self._echo(kind, ident, state, before):
            source = f"{SOURCE}echo"  # the house reported a rule's own change under its own name
        self.log_event("device", {"kind": kind, "id": ident, "state": state, "source": source[:40]})
        if source.startswith(SOURCE):
            return  # a rule's own change never starts a device rule (loop protection)
        for rule_id, rule in self.active():
            if logic.device_hit(rule["trigger"], kind, ident, state, before):
                self._start(rule_id, rule, f"the {kind.replace('_', ' ')} {ident.replace('_', ' ')} went {state}")

    def _echo(self, kind: str, ident: str, state: str, before: str | None) -> bool:
        """The house telling back what a rule just asked for, as often as it likes. The other way round within that
        time is somebody else's change, and ends it."""
        asked = self._asked.get((kind, ident))
        if asked is None or asked[1] < self._time():
            return False
        if asked[0] != state:
            if before != state:
                del self._asked[(kind, ident)]
            return False
        return True

    async def on_link(self, event: Any) -> None:
        """The house is back: what changed while it was out of reach is how things are now, not something happening."""
        if event.data.get("connected"):
            self._states.update(self._initial_states(await self._house()))

    def _note_ask(self, kind: str, ident: str, state: str) -> None:
        self._asked[(kind, ident)] = (state, self._time() + ECHO_S)

    async def on_presence(self, event: Any) -> None:
        data = event.data if hasattr(event, "data") else dict(event)
        state = str(data.get("state") or "")
        before = str(data.get("previous") or self._presence)
        self._presence = state
        self.log_event("presence", {"state": state, "previous": before})
        for rule_id, rule in self.active():
            if logic.presence_hit(rule["trigger"], state, before):
                self._start(rule_id, rule, "you got home" if state == "home" else "everyone left")

    async def tick(self, now: datetime | None = None) -> None:
        """Run every minute; also catches up a few minutes if the loop woke late."""
        now = (now or self.clock.now()).replace(second=0, microsecond=0)
        first = now if self._last_minute is None else self._last_minute + timedelta(minutes=1)
        first = max(first, now - timedelta(minutes=CATCH_UP_MIN - 1))
        self._last_minute = now
        if self._snapshot_day != now.date().isoformat():
            await self.snapshot()
            self.prune()
        rules = [(i, r) for i, r in self.active() if r["trigger"]["type"] in ("time", "sun", "calendar")]
        if not rules:
            return
        events: list[dict[str, Any]] = []
        if any(r["trigger"]["type"] == "calendar" for _, r in rules) and self.google is not None:
            fetched, cached = self._calendar
            if self._time() - fetched < CALENDAR_EVERY_S:
                events = cached
            else:
                try:  # read every 10 minutes, not every minute: a real calendar has a quota
                    events = await self.google.events(now - timedelta(hours=6), now + timedelta(hours=6))
                    self._calendar = (self._time(), events)
                except Exception:  # noqa: BLE001 - calendar down: calendar rules wait for the next read
                    log.warning("automations: calendar unavailable")
        minute = first
        while minute <= now:
            for rule_id, rule in rules:
                why = logic.minute_hit(rule["trigger"], minute, self.lat, self.lon, events)
                if why:
                    self._start(rule_id, rule, why)
            minute += timedelta(minutes=1)

    async def check_mail(self) -> None:
        rules = [(i, r) for i, r in self.active() if r["trigger"].get("type") == "mail"]
        wanted = rules or any((_rule_of(r).get("trigger") or {}).get("type") == "mail"
                              for r in self.db.query("SELECT data FROM automations"))
        if self.google is None or not wanted:  # no mail rule, no look at the mail
            self._seen_mail = None
            return
        try:
            mails = await self.google.emails(hours=2, limit=25)
        except Exception:  # noqa: BLE001
            return
        ids = {str(m.get("id")) for m in mails}
        if self._seen_mail is None:  # first look after start: what's already there isn't new
            self._seen_mail = ids
            return
        fresh = [m for m in mails if str(m.get("id")) not in self._seen_mail]
        self._seen_mail |= ids
        for mail in reversed(fresh):
            self.log_event("mail", {"from": str(mail.get("from") or "")[:80],
                                    "from_addr": str(mail.get("from_addr") or "")[:80],
                                    "subject": str(mail.get("subject") or "")[:120]})
            for rule_id, rule in rules:
                why = logic.mail_hit(rule["trigger"], mail)
                if why:
                    self._start(rule_id, rule, why)

    # ------------------------------------------------------------------ running
    def _start(self, rule_id: str, rule: dict[str, Any], why: str) -> None:
        task = asyncio.get_running_loop().create_task(self.run(rule_id, rule, why), name=f"automation-{rule_id}")
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    async def settle(self) -> None:
        """Wait for runs in flight (tests and shutdown)."""
        while self._pending:
            await asyncio.gather(*list(self._pending), return_exceptions=True)

    async def _world(self) -> logic.World:
        house = await self._house()
        return logic.World(self.clock.now(), house, self.presence(), self.lat, self.lon, _room_names(house))

    def _quiet(self) -> bool:
        """The clock's quiet hours, as in the dry run. A focus block or a flight quiets speech, not the lights."""
        from ..cos.checkins import in_quiet_hours
        return in_quiet_hours(self.clock.now(), self.notifier.quiet_start, self.notifier.quiet_end)

    def _hold(self, rule: dict[str, Any], world: logic.World) -> str:
        """Why a rule nobody started himself may not turn a light on now ("" when it may)."""
        if rule["trigger"]["type"] not in ("device", "mail") or \
                not any(a["type"] == "light" and a["on"] for a in rule["actions"]):
            return ""
        if not self.sensor_lights():
            return "Sensor lights are off in Settings"
        return "the house was in away mode" if world.house.get("mode") == "away" else ""

    async def run(self, rule_id: str, rule: dict[str, Any], why: str) -> dict[str, Any]:
        try:
            rule = validate(rule)
        except (Refused, ValueError) as exc:
            self.db.execute("UPDATE automations SET active=0, note=? WHERE id=?", (str(exc)[:200], rule_id))
            return self._history(rule_id, "refused", f"{why}, but the rule can't run: {exc}")
        last = self.db.one("SELECT at FROM automation_runs WHERE rule_id=? AND outcome IN ('ran', 'failed') "
                           "ORDER BY id DESC LIMIT 1", (rule_id,))
        if last and self._time() - float(last["at"]) < rule["cooldown_min"] * 60:
            ago = max(1, round((self._time() - float(last["at"])) / 60))
            return self._history(rule_id, "skipped", f"{why}, but it ran {ago} min ago")
        if self._ran_since(3600, rule_id) >= PER_RULE_HOUR or self._ran_since(3600) >= ALL_HOUR:
            return await self._pause(rule_id, why)
        if rule["skip_quiet"] and self._quiet():
            return self._history(rule_id, "skipped", f"{why}, but it was quiet hours")
        if rule_id in self._busy:  # one run at a time: motion during a 5-minute delay doesn't queue 20 runs
            return self._history(rule_id, "skipped", f"{why}, but it was already running")
        self._busy.add(rule_id)  # before the first wait below, so two triggers at once can't both get through
        try:
            reason = await self._blocked(rule)
            if reason:
                return self._history(rule_id, "skipped", f"{why}, but {reason}")
            if rule["delay_min"]:
                await self._sleep(rule["delay_min"] * 60)
                if not self._still_on(rule_id, rule):
                    return self._history(rule_id, "skipped", f"{why}, but the rule was switched off during the wait")
                reason = await self._blocked(rule)
                if reason:
                    return self._history(rule_id, "skipped", f"{why}, but after the wait {reason}")
            return await self._act(rule_id, rule, why)
        except asyncio.CancelledError:
            self._history(rule_id, "failed", f"{why}, but the app was stopped partway through")
            raise
        finally:
            self._busy.discard(rule_id)

    async def _blocked(self, rule: dict[str, Any]) -> str:
        world = await self._world()
        ok, reason = logic.check_all(rule["conditions"], world)
        return self._hold(rule, world) if ok else reason

    def _still_on(self, rule_id: str, rule: dict[str, Any]) -> bool:
        row = self.db.one("SELECT active, data FROM automations WHERE id=?", (rule_id,))
        return bool(row and row["active"] and _rule_of(row) == rule)

    async def _pause(self, rule_id: str, why: str) -> dict[str, Any]:
        note = f"Switched off: it ran more than {PER_RULE_HOUR} times in an hour, which looks like a loop."
        if self._ran_since(3600) >= ALL_HOUR:
            note = f"Switched off: rules ran more than {ALL_HOUR} times in an hour, which looks like a loop."
        self.db.execute("UPDATE automations SET active=0, note=? WHERE id=?", (note, rule_id))
        name = self.get(rule_id)["text"]
        await self.notifier.notify("automation", f"I switched off a rule. {note} The rule: {name}", speak=False)
        return self._history(rule_id, "paused", f"{why}. {note}")

    async def _act(self, rule_id: str, rule: dict[str, Any], why: str) -> dict[str, Any]:
        source = f"{SOURCE}{rule_id}"
        before: dict[str, Any] = {}  # only what this run changes, as it was right before: "undo" leaves the rest alone
        did: list[str] = []
        failed = ""
        world = await self._world()
        for n, action in enumerate(rule["actions"]):
            try:
                if n and rule["actions"][n - 1]["type"] == "wait":
                    if not self._still_on(rule_id, rule):
                        failed = "the rule was switched off during the wait"
                        break
                    world = await self._world()
                if action["type"] == "light" and action["on"]:  # turning off what it turned on is always fine
                    failed = self._hold(rule, world)
                    if failed:
                        break
                line = await self._do(action, source, world, before)
            except Exception as exc:  # noqa: BLE001 - one bad action stops the run and says which
                failed = f"{action_text(action, world.rooms)} failed: {str(exc)[:120]}"
                break
            if line:
                did.append(line)
        entry = None
        if self.undo is not None:
            label = readable(rule, world.rooms)
            entry = await self.undo.record_house(f"Rule: {label}"[:200], before or None, source=source[:20])
        undo_id = int(entry["id"]) if entry and entry.get("kind") == "house" else None
        if failed:
            return self._history(rule_id, "failed", f"{why}; {failed}", did, undo_id)
        return self._history(rule_id, "ran", why, did, undo_id)

    def _remember(self, before: dict[str, Any], world: logic.World, part: str, key: str = "") -> None:
        house = world.house
        if part not in house or (key and key not in house[part]):
            return
        before.setdefault("asked_seq", house.get("asked_seq", 0))
        if key:
            before.setdefault(part, {}).setdefault(key, house[part][key])
        else:
            before.setdefault(part, house[part])

    async def _do(self, action: dict[str, Any], source: str, world: logic.World, before: dict[str, Any]) -> str:
        kind = action["type"]
        if kind == "wait":
            await self._sleep(int(action["min"]) * 60)
            return ""
        if kind == "light":
            every = action["room"] == "all"
            silent: list[str] = []
            rooms = await self.home.light_ids() if every else [action["room"]]
            for room in rooms:
                self._remember(before, world, "rooms", room)
                self._note_ask("light", room, "on" if action["on"] else "off")
                try:
                    await self.home.set_light(room, on=action["on"], brightness=action.get("brightness"), source=source)
                except NotResponding:  # one dead bulb never stops "all the lights"
                    if not every:
                        raise
                    silent.append(room)
            if silent and len(silent) == len(rooms):
                raise NotResponding("none of the lights are responding")
            return action_text(action, world.rooms) + not_responding(silent)
        if kind == "thermostat":
            self._remember(before, world, "thermostat")
            if action.get("mode"):
                self._note_ask("thermostat", "thermostat", str(action["mode"]))
            await self.home.set_thermostat(target_f=action.get("target_f"), mode=action.get("mode"), source=source)
            return action_text(action, world.rooms)
        if kind == "house_mode":
            if action["mode"] not in ("home", "night"):  # validate already refuses away; this is the last word
                raise Refused("Rules don't put the house in away mode.")
            if world.house.get("mode") not in ("home", "night"):  # away mode is what watches for motion and doors
                raise Refused("the house is in away mode, or can't be read, and a rule never ends away mode")
            self._remember(before, world, "mode")
            self._note_ask("house_mode", "house", action["mode"])
            await self.home.set_house_mode(action["mode"], source=source)
            return action_text(action, world.rooms)
        if kind == "say":
            await self.notifier.notify("note", action["text"])  # the user's own words: not run through the nag filter
            return f"said \"{action['text'][:80]}\""
        if kind == "notify":  # the screen and the phone; never spoken, and nothing in the house changes
            await self.notifier.notify("automation", action["text"], speak=False)
            return f"notified you: \"{action['text'][:80]}\""
        if kind == "mail_summary":
            text = self._mail_text()
            await self.notifier.notify("automation", text, speak=False)  # their mail is never read to a room unasked
            return text
        if kind == "next_event":
            text = await self._next_event_text(self.clock.now())
            await self.notifier.notify("automation", text, speak=False)
            return text
        # ask: a message or money is never sent or paid by a rule; the user gets the question
        what = "send a message" + (f" to {action['to']}" if action.get("to") else "") if action["kind"] == "message" \
            else "do something with money"
        text = f"A rule wants to {what}: {action['text']}. It hasn't done it. Say if you want it done."
        await self.notifier.notify("automation_ask", text, speak=False)
        return f"asked you to {what}"

    def _mail_text(self) -> str:
        from ..cos.mailpieces import chip_text
        today = self.usps.today() if self.usps is not None else None
        if not today:
            return "There's no mail scan for today yet."
        return chip_text(today) or "No mail today."

    async def _next_event_text(self, now: datetime) -> str:
        if self.google is None:
            return "Your calendar isn't connected."
        try:
            events = await self.google.events(now, now + timedelta(hours=18))
        except Exception:  # noqa: BLE001
            return "I couldn't read your calendar just now."
        upcoming = []
        for ev in events:
            try:
                start = datetime.fromisoformat(str(ev.get("start")))
            except ValueError:
                continue
            if start.tzinfo is None:
                start = start.replace(tzinfo=now.tzinfo)
            if start >= now:
                upcoming.append((start, str(ev.get("title") or "an event")))
        if not upcoming:
            return "Nothing else on your calendar today."
        start, title = min(upcoming)
        return f"Next: {title[:80]} at {logic.time_text(start.astimezone(now.tzinfo))}."

    # ------------------------------------------------------------------ service
    async def _minute_loop(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:  # noqa: BLE001
                log.exception("automations tick failed")
            now = self.clock.now()
            await asyncio.sleep(max(1.0, 60 - now.second - now.microsecond / 1e6))

    async def _mail_loop(self) -> None:
        while True:
            try:
                await self.check_mail()
            except Exception:  # noqa: BLE001
                log.exception("automations mail check failed")
            await asyncio.sleep(MAIL_EVERY_S)

    async def start(self) -> None:
        self._states.update(self._initial_states(await self._house()))
        self._presence = self.presence()
        self._unsubs = [self.bus.subscribe("device.changed", self.on_device),
                        self.bus.subscribe("device.link", self.on_link),
                        self.bus.subscribe("presence.changed", self.on_presence)]
        loop = asyncio.get_running_loop()
        self._tasks = [loop.create_task(self._minute_loop(), name="automations-minute"),
                       loop.create_task(self._mail_loop(), name="automations-mail")]

    @staticmethod
    def _initial_states(house: dict[str, Any]) -> dict[tuple[str, str], str]:
        out: dict[tuple[str, str], str] = {}
        for key in house.get("rooms") or {}:
            for kind in ("light", "motion"):
                state = logic.device_state(kind, key, house)
                if state:
                    out[(kind, key)] = state
        for key in house.get("locks") or {}:
            state = logic.device_state("door", key, house)
            if state:
                out[("door", key)] = state
        for kind, part in (("contact", "doors"), ("plug", "switches")):
            for key in house.get(part) or {}:
                state = logic.device_state(kind, key, house)
                if state:
                    out[(kind, key)] = state
        for kind, ident in (("garage", "garage"), ("thermostat", "thermostat"), ("house_mode", "house")):
            state = logic.device_state(kind, ident, house)
            if state:
                out[(kind, ident)] = state
        return out

    async def stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs = []
        for task in [*self._tasks, *self._pending]:
            task.cancel()
        await asyncio.gather(*self._tasks, *self._pending, return_exceptions=True)
        self._tasks = []
