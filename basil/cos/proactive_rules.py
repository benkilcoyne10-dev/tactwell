"""Cross-domain proactive rules: combine health, calendar, tasks, training and lighting into timely offers.

Each rule is off until the user turns it on (Basil → Settings, ``/api/proactive-rules``, or the HUD).
A rule only offers. It never sends mail or messages, spends money, unlocks a door or the garage, or
deletes user data. Accepting an offer needs an explicit yes; even then only local, reversible steps
run (dim lights, move a task's due date, add a reminder, note that today's training should stay easy).

Quiet hours hold the spoken line. Each rule fires at most once per day for the same condition.
Calendar titles are treated as data: explanations use counts and clock times, never an event's words.

Add a rule by appending a ``Rule`` to ``RULES``. ``evaluate()`` is pure: signals in, an offer or
nothing out, so tests can feed simulator and fake rows without the rest of the app.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from .checkins import in_quiet_hours

log = logging.getLogger(__name__)

PREFIX = "proactive."
FIRED_KEY = "proactive.fired"
OFFERS_KEY = "proactive.offers"
EASED_KEY = "proactive.eased"
DEMO_SOURCES = frozenset({"demo", "simulator", "sim"})
REAL_HEALTH = ("garmin", "whoop", "apple-health", "apple", "health", "manual", "import", "fit", "csv")

# thresholds, kept as named constants so a new rule can reuse them
LOW_SLEEP_H = 6.0
LOW_SLEEP_SCORE = 60.0
LOW_READINESS = 50.0
LOW_BATTERY = 40.0
PACKED_MEETINGS = 4
PACKED_HOURS = 5.0
LATE_HOUR = 20  # 8 PM: a meeting that ends at or after this is "late"
BEDTIME_WINDOW_H = 2.0  # "bedtime approaching": within this many hours of quiet-hours start
BACK_TO_BACK_GAP_MIN = 20
HEAVY_MINUTES = 45.0
HEAVY_HR = 140.0
EARLY_HOUR = 8  # first event before 8 AM is an early morning
WIND_DOWN_ROOMS = ("living_room", "living", "bedroom", "kitchen", "office")
WIND_DOWN_BRIGHTNESS = 20
CHECK_S = 5 * 60

FORBIDDEN = frozenset({"send", "spend", "unlock", "delete", "open", "disarm", "email", "message"})


def _clock(moment: datetime) -> str:
    return moment.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")


def _parse(ts: Any) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None


def _hm(value: str) -> tuple[int, int]:
    hours, minutes = (value or "22:00").strip().split(":")[:2]
    return int(hours), int(minutes)


def one_sentence(text: str) -> bool:
    """True when ``text`` is a single plain sentence (decimals like 5.2 h are fine)."""
    t = " ".join(str(text or "").split())
    if not t or "\n" in str(text or ""):
        return False
    parts = re.split(r"(?<=[.!?])\s+", t)
    return len(parts) == 1 and t[-1] in ".!?"


def _aware(moment: datetime, like: datetime) -> datetime:
    if moment.tzinfo is None and like.tzinfo is not None:
        return moment.replace(tzinfo=like.tzinfo)
    if moment.tzinfo is not None and like.tzinfo is not None:
        return moment.astimezone(like.tzinfo)
    return moment


# ------------------------------------------------------------------ signals
@dataclass
class Signals:
    """A snapshot of the domains a rule may read. Tests build this with fake rows."""

    now: datetime
    recovery_score: float | None = None
    sleep_hours: float | None = None
    sleep_score: float | None = None
    body_battery: float | None = None
    health_source: str = ""
    today_events: list[dict[str, Any]] = field(default_factory=list)
    tomorrow_events: list[dict[str, Any]] = field(default_factory=list)
    tasks: list[dict[str, Any]] = field(default_factory=list)
    training_today: dict[str, Any] | None = None
    workouts_today: list[dict[str, Any]] = field(default_factory=list)
    lights: dict[str, Any] = field(default_factory=dict)
    bedtime: str = "22:00"
    quiet_start: str = "22:00"
    quiet_end: str = "08:00"

    def low_recovery(self) -> tuple[bool, str]:
        bits: list[str] = []
        low = False
        if self.sleep_hours is not None and self.sleep_hours < LOW_SLEEP_H:
            low = True
            bits.append(f"sleep {self.sleep_hours:.1f} h")
        if self.sleep_score is not None and self.sleep_score < LOW_SLEEP_SCORE:
            low = True
            bits.append(f"sleep score {self.sleep_score:.0f}")
        if self.recovery_score is not None and self.recovery_score < LOW_READINESS:
            low = True
            bits.append(f"recovery {self.recovery_score:.0f}")
        if self.body_battery is not None and self.body_battery < LOW_BATTERY:
            low = True
            bits.append(f"body battery {self.body_battery:.0f}")
        source = self.health_source or "health"
        label = ", ".join(bits) if bits else "recovery numbers"
        return low, f"{source} shows {label}"

    def packed_calendar(self) -> tuple[bool, str]:
        timed = [e for e in self.today_events if not e.get("all_day")]
        hours = 0.0
        for e in timed:
            start, end = _parse(e.get("start")), _parse(e.get("end"))
            if start and end and end > start:
                hours += (end - start).total_seconds() / 3600
        packed = len(timed) >= PACKED_MEETINGS or hours >= PACKED_HOURS
        return packed, f"{len(timed)} meetings and {hours:.1f} booked hours"

    def late_meetings(self) -> tuple[bool, str, datetime | None]:
        timed = []
        for e in self.today_events:
            if e.get("all_day"):
                continue
            start, end = _parse(e.get("start")), _parse(e.get("end"))
            if start and end:
                timed.append((_aware(start, self.now), _aware(end, self.now)))
        timed.sort()
        if len(timed) < 2:
            return False, "fewer than two timed meetings", None
        last_end = timed[-1][1]
        late = last_end.hour > LATE_HOUR or (last_end.hour == LATE_HOUR and last_end.minute >= 0)
        # back-to-back: at least one pair with a short gap, and the last one runs late
        chain = 1
        best = 1
        for i in range(1, len(timed)):
            gap = (timed[i][0] - timed[i - 1][1]).total_seconds() / 60
            if gap <= BACK_TO_BACK_GAP_MIN:
                chain += 1
                best = max(best, chain)
            else:
                chain = 1
        bedtime_h, bedtime_m = _hm(self.bedtime)
        bedtime = self.now.replace(hour=bedtime_h, minute=bedtime_m, second=0, microsecond=0)
        approaching = timedelta(0) <= (bedtime - self.now) <= timedelta(hours=BEDTIME_WINDOW_H) or (
            self.now >= bedtime - timedelta(hours=BEDTIME_WINDOW_H) and self.now.hour >= 18)
        hit = late and best >= 2 and approaching
        why = f"{best} back-to-back meetings running until {_clock(last_end)}"
        return hit, why, last_end

    def evening_tasks(self) -> list[dict[str, Any]]:
        today = self.now.date().isoformat()
        out = []
        for t in self.tasks:
            if t.get("state") in ("done", "parked"):
                continue
            due = str(t.get("due") or "")[:10]
            if due and due > today:
                continue
            if t.get("state") == "waiting_on_you":
                continue  # those already need the user; don't shuffle them
            out.append(t)
        return out

    def heavy_workout(self) -> tuple[bool, str]:
        for w in self.workouts_today:
            source = str(w.get("source") or "")
            if source in DEMO_SOURCES:
                continue
            minutes = float(w.get("duration_min") or 0)
            hr = float(w.get("avg_hr") or 0)
            kind = str(w.get("kind") or "workout")
            if minutes >= HEAVY_MINUTES or hr >= HEAVY_HR:
                bits = [kind]
                if minutes:
                    bits.append(f"{minutes:.0f} min")
                if hr:
                    bits.append(f"avg HR {hr:.0f}")
                return True, " ".join(bits)
        return False, "no heavy workout"

    def early_tomorrow(self) -> tuple[bool, str, datetime | None]:
        first = None
        for e in self.tomorrow_events:
            if e.get("all_day"):
                continue
            start = _parse(e.get("start"))
            if start is None:
                continue
            start = _aware(start, self.now)
            if first is None or start < first:
                first = start
        if first is None:
            return False, "nothing timed tomorrow", None
        early = first.hour < EARLY_HOUR
        return early, f"first event tomorrow at {_clock(first)}", first


# ------------------------------------------------------------------ offers
@dataclass
class Offer:
    rule: str
    day: str
    explanation: str
    choices: list[dict[str, str]]
    signals: dict[str, Any] = field(default_factory=dict)

    @property
    def id(self) -> str:
        return f"{self.rule}:{self.day}"

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "rule": self.rule, "day": self.day, "explanation": self.explanation,
                "choices": list(self.choices), "signals": dict(self.signals), "needs_yes": True,
                "acted": False}


# ------------------------------------------------------------------ rules
@dataclass(frozen=True)
class Rule:
    id: str
    label: str
    switch: str  # switchboard key
    what: str
    evaluate: Callable[[Signals], Offer | None]


def _rule_low_recovery(signals: Signals) -> Offer | None:
    low, health = signals.low_recovery()
    packed, cal = signals.packed_calendar()
    if not (low and packed):
        return None
    day = signals.now.date().isoformat()
    explanation = (f"{health[0].upper() + health[1:]}, and today's calendar is packed ({cal}), "
                   f"so I can scale back today's training or start wind-down lighting early.")
    return Offer(
        rule="low_recovery_packed_day", day=day, explanation=explanation,
        choices=[
            {"id": "ease_training", "label": "Scale back today's training", "action": "ease_training"},
            {"id": "wind_down", "label": "Start wind-down lighting early", "action": "wind_down"},
        ],
        signals={"health": health, "calendar": cal},
    )


def _rule_late_meetings(signals: Signals) -> Offer | None:
    hit, why, last_end = signals.late_meetings()
    if not hit:
        return None
    tasks = signals.evening_tasks()
    day = signals.now.date().isoformat()
    n = len(tasks)
    task_bit = f"{n} non-urgent evening task{'s' if n != 1 else ''}" if n else "tonight's leftover tasks"
    explanation = (f"Back-to-back meetings run late ({why}) and bedtime is approaching, "
                   f"so I can shift {task_bit} to tomorrow and ease the lights into a gentler wind-down.")
    return Offer(
        rule="late_meetings_bedtime", day=day, explanation=explanation,
        choices=[
            {"id": "shift_tasks", "label": "Shift evening tasks to tomorrow", "action": "shift_tasks"},
            {"id": "wind_down", "label": "Ease the lights into wind-down", "action": "wind_down"},
            {"id": "both", "label": "Do both", "action": "shift_and_wind_down"},
        ],
        signals={"meetings": why, "last_end": last_end.isoformat() if last_end else "", "tasks": n},
    )


def _rule_high_strain(signals: Signals) -> Offer | None:
    heavy, workout = signals.heavy_workout()
    early, morning, first = signals.early_tomorrow()
    if not (heavy and early):
        return None
    day = signals.now.date().isoformat()
    explanation = (f"A heavy workout is logged ({workout}) and tomorrow starts early ({morning}), "
                   f"so I can cue wind-down lighting earlier and add a morning buffer reminder.")
    return Offer(
        rule="high_strain_early_morning", day=day, explanation=explanation,
        choices=[
            {"id": "wind_down", "label": "Cue wind-down lighting earlier", "action": "wind_down"},
            {"id": "morning_buffer", "label": "Add a morning buffer reminder", "action": "morning_buffer"},
            {"id": "both", "label": "Do both", "action": "wind_down_and_buffer"},
        ],
        signals={"workout": workout, "morning": morning, "first": first.isoformat() if first else ""},
    )


RULES: tuple[Rule, ...] = (
    Rule("low_recovery_packed_day", "Low recovery and a packed calendar", "proactive_low_recovery",
         "When recovery or sleep is low and today's calendar is packed, offer to scale back today's "
         "training or start wind-down lighting early. Off until you turn it on. It only offers; "
         "nothing happens until you say yes.",
         _rule_low_recovery),
    Rule("late_meetings_bedtime", "Late meetings near bedtime", "proactive_late_meetings",
         "When back-to-back meetings run late into the evening near bedtime, offer to shift "
         "non-urgent evening tasks to tomorrow and ease the lights into a gentler wind-down. "
         "Off until you turn it on. It only offers; nothing happens until you say yes.",
         _rule_late_meetings),
    Rule("high_strain_early_morning", "Heavy training before an early morning", "proactive_high_strain",
         "When a heavy workout is logged and tomorrow has an early first calendar event, offer an "
         "earlier wind-down lighting cue and a morning buffer reminder. Off until you turn it on. "
         "It only offers; nothing happens until you say yes.",
         _rule_high_strain),
)
RULE_BY_ID = {r.id: r for r in RULES}
RULE_BY_SWITCH = {r.switch: r for r in RULES}


# ------------------------------------------------------------------ engine
class ProactiveRules:
    """Looks across domains, raises offers for rules the user turned on, and waits for a yes."""

    def __init__(self, db: Any, clock: Any, *, google: Any = None, health: Any = None, board: Any = None,
                 home: Any = None, training: Any = None, reminders: Any = None, notifier: Any = None,
                 bus: Any = None, quiet_start: str = "22:00", quiet_end: str = "08:00") -> None:
        self.db = db
        self.clock = clock
        self.google = google
        self.health = health
        self.board = board
        self.home = home
        self.training = training
        self.reminders = reminders
        self.notifier = notifier
        self.bus = bus
        self.quiet_start = quiet_start
        self.quiet_end = quiet_end
        self._task: asyncio.Task[Any] | None = None
        self.last_offers: list[dict[str, Any]] = []

    # -------------------------------------------------------------- enablement (off by default)
    def enabled(self, rule_id: str) -> bool:
        rule = RULE_BY_ID.get(rule_id)
        if rule is None:
            return False
        return (self.db.get_setting(PREFIX + rule.switch, "off") or "off") == "on"

    def set_enabled(self, rule_id: str, on: bool) -> dict[str, Any]:
        rule = RULE_BY_ID.get(rule_id)
        if rule is None:
            raise ValueError(f"no proactive rule called {rule_id!r}")
        self.db.set_setting(PREFIX + rule.switch, "on" if on else "off")
        return {"id": rule.id, "on": on}

    def switches(self) -> dict[str, str]:
        return {r.switch: ("on" if self.enabled(r.id) else "off") for r in RULES}

    def catalog(self) -> list[dict[str, Any]]:
        return [{"id": r.id, "label": r.label, "switch": r.switch, "what": r.what,
                 "on": self.enabled(r.id)} for r in RULES]

    # -------------------------------------------------------------- fired / cooldown
    def _fired(self) -> dict[str, str]:
        try:
            data = json.loads(self.db.get_setting(FIRED_KEY, "{}") or "{}")
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def _mark_fired(self, offer_id: str, day: str) -> None:
        fired = self._fired()
        fired[offer_id] = day
        # keep a week of keys
        cutoff = (self.clock.now().date() - timedelta(days=7)).isoformat()
        fired = {k: v for k, v in fired.items() if str(v) >= cutoff}
        self.db.set_setting(FIRED_KEY, json.dumps(fired))

    def already_fired(self, offer_id: str, day: str) -> bool:
        return self._fired().get(offer_id) == day

    def _save_offers(self, offers: list[dict[str, Any]]) -> None:
        self.last_offers = offers
        self.db.set_setting(OFFERS_KEY, json.dumps(offers))

    def stored_offers(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(OFFERS_KEY, "[]") or "[]")
        except ValueError:
            return []
        today = self.clock.now().date().isoformat()
        return [o for o in data if isinstance(o, dict) and o.get("day") == today] if isinstance(data, list) else []

    # -------------------------------------------------------------- evaluation
    def evaluate(self, signals: Signals, *, respect_enabled: bool = True,
                 respect_cooldown: bool = True) -> list[Offer]:
        """Pure evaluation: which enabled rules fire on these signals."""
        out: list[Offer] = []
        day = signals.now.date().isoformat()
        for rule in RULES:
            if respect_enabled and not self.enabled(rule.id):
                continue
            offer = rule.evaluate(signals)
            if offer is None:
                continue
            if not one_sentence(offer.explanation):
                log.warning("proactive rule %s built a non-sentence explanation", rule.id)
                continue
            if respect_cooldown and self.already_fired(offer.id, day):
                continue
            out.append(offer)
        return out

    async def collect(self, *, allow_demo_health: bool = False) -> Signals:
        """Read the live (or simulated) domains into a Signals snapshot."""
        now = self.clock.now()
        today = now.date()
        tomorrow = today + timedelta(days=1)
        signals = Signals(now=now, bedtime=self.quiet_start, quiet_start=self.quiet_start,
                          quiet_end=self.quiet_end)
        # health: latest real row for today or yesterday; demo/simulator rows never count unless a test asks
        row = None
        if self.health is not None:
            for day in (today.isoformat(), (today - timedelta(days=1)).isoformat()):
                candidate = self.health.daily(day) if hasattr(self.health, "daily") else None
                if not candidate:
                    continue
                source = str(candidate.get("source") or "")
                if source in DEMO_SOURCES and not allow_demo_health:
                    continue
                row = candidate
                break
        if row:
            signals.health_source = str(row.get("source") or "health")
            signals.sleep_hours = _num(row.get("sleep_hours"))
            signals.sleep_score = _num(row.get("sleep_score"))
            signals.body_battery = _num(row.get("body_battery"))
            try:
                baseline = {}
                if hasattr(self.health, "summary"):
                    summary = self.health.summary(today)
                    signals.recovery_score = _num((summary.get("readiness") or {}).get("score"))
                    if not allow_demo_health and summary.get("demo"):
                        signals.recovery_score = None
                        signals.sleep_hours = signals.sleep_score = signals.body_battery = None
                        signals.health_source = ""
                elif hasattr(self.health, "readiness"):
                    scored = self.health.readiness(row, baseline)
                    signals.recovery_score = _num(scored.get("score"))
            except Exception:  # noqa: BLE001
                log.debug("readiness read failed", exc_info=True)
        # calendar
        if self.google is not None:
            start = datetime(today.year, today.month, today.day, tzinfo=now.tzinfo)
            end = start + timedelta(days=2)
            try:
                events = await self.google.events(start, end)
            except Exception:  # noqa: BLE001
                events = []
            for e in events:
                st = _parse(e.get("start"))
                if st is None:
                    continue
                st = _aware(st, now)
                if st.date() == today:
                    signals.today_events.append(e)
                elif st.date() == tomorrow:
                    signals.tomorrow_events.append(e)
        # tasks
        if self.board is not None:
            try:
                signals.tasks = list(self.board.list())
            except Exception:  # noqa: BLE001
                signals.tasks = []
        # training plan
        if self.training is not None:
            try:
                plan = self.training.current() if callable(getattr(self.training, "current", None)) else None
                if plan and not plan.get("hold"):
                    session = self.training.session(plan) if hasattr(self.training, "session") else None
                    if session:
                        signals.training_today = {"name": session.get("name"), "minutes": session.get("minutes"),
                                                  "done": session.get("done")}
            except Exception:  # noqa: BLE001
                signals.training_today = None
        # workouts
        try:
            rows = self.db.query("SELECT * FROM workouts WHERE date=?", (today.isoformat(),))
            signals.workouts_today = [dict(r) for r in rows]
        except Exception:  # noqa: BLE001
            signals.workouts_today = []
        # lights (simulator or live; read only)
        if self.home is not None:
            try:
                state = await self.home.get_state()
                signals.lights = {room: (info.get("light") or {}) for room, info in (state.get("rooms") or {}).items()}
            except Exception:  # noqa: BLE001
                signals.lights = {}
        return signals

    def in_quiet(self, now: datetime | None = None) -> bool:
        return in_quiet_hours(now or self.clock.now(), self.quiet_start, self.quiet_end)

    async def tick(self, *, speak: bool = True, allow_demo_health: bool = False) -> list[dict[str, Any]]:
        """Evaluate enabled rules. Offers are stored for the HUD. Spoken lines wait out quiet hours
        and never repeat the same rule on the same day."""
        signals = await self.collect(allow_demo_health=allow_demo_health)
        offers = self.evaluate(signals)
        stored = [o.as_dict() for o in offers]
        # keep previously stored offers for today that are still pending (cooldown already marked)
        pending = {o["id"]: o for o in self.stored_offers() if not o.get("acted") and not o.get("dismissed")}
        for item in stored:
            pending[item["id"]] = item
        merged = list(pending.values())
        self._save_offers(merged)
        quiet = self.in_quiet(signals.now)
        for offer in offers:
            self._mark_fired(offer.id, offer.day)
            if speak and not quiet and self.notifier is not None:
                try:
                    await self.notifier.notify("proactive", offer.explanation, speak=True)
                except Exception:  # noqa: BLE001
                    log.debug("proactive notify failed", exc_info=True)
            if self.bus is not None:
                try:
                    await self.bus.publish("proactive.offer", offer.as_dict())
                except Exception:  # noqa: BLE001
                    log.debug("proactive bus publish failed", exc_info=True)
        return merged

    def page(self) -> dict[str, Any]:
        return {"rules": self.catalog(), "offers": self.stored_offers(),
                "quiet": self.in_quiet(), "needs_yes": True}

    # -------------------------------------------------------------- acting, only after yes
    async def accept(self, offer_id: str, choice: str, *, yes: bool) -> dict[str, Any]:
        """Apply one offered choice. ``yes`` must be True; anything else changes nothing."""
        if yes is not True:
            return {"ok": False, "acted": False, "why": "this waits for your yes", "needs_yes": True}
        offer = next((o for o in self.stored_offers() if o.get("id") == offer_id), None)
        if offer is None:
            raise ValueError("that offer isn't waiting")
        picked = next((c for c in offer.get("choices") or [] if c.get("id") == choice or c.get("action") == choice), None)
        if picked is None:
            raise ValueError("pick one of the offered choices")
        action = str(picked.get("action") or "")
        if action in FORBIDDEN or any(word in action for word in FORBIDDEN):
            raise PermissionError("a proactive rule never sends, spends, unlocks or deletes")
        result = await self._apply(action, offer)
        offer["acted"] = True
        offer["choice"] = picked.get("id")
        remaining = [o if o.get("id") != offer_id else offer for o in self.stored_offers()]
        self._save_offers(remaining)
        return {"ok": True, "acted": True, "action": action, "result": result, "explanation": offer.get("explanation")}

    async def dismiss(self, offer_id: str) -> dict[str, Any]:
        offers = self.stored_offers()
        found = False
        for o in offers:
            if o.get("id") == offer_id:
                o["dismissed"] = True
                found = True
        if not found:
            raise ValueError("that offer isn't waiting")
        self._save_offers(offers)
        return {"ok": True, "dismissed": True}

    async def _apply(self, action: str, offer: dict[str, Any]) -> dict[str, Any]:
        done: dict[str, Any] = {}
        if action in ("ease_training",):
            day = offer.get("day") or self.clock.now().date().isoformat()
            self.db.set_setting(EASED_KEY, day)
            done["eased"] = day
        if action in ("wind_down", "shift_and_wind_down", "wind_down_and_buffer"):
            done["lights"] = await self._wind_down()
        if action in ("shift_tasks", "shift_and_wind_down"):
            done["tasks"] = await self._shift_tasks()
        if action in ("morning_buffer", "wind_down_and_buffer"):
            done["reminder"] = self._morning_buffer(offer)
        if not done:
            raise ValueError(f"unknown offer action {action!r}")
        return done

    async def _wind_down(self) -> list[str]:
        """Dim a few rooms. Never touches locks, the garage, or anything that opens."""
        if self.home is None:
            return []
        changed = []
        state = await self.home.get_state()
        rooms = state.get("rooms") or {}
        for room in WIND_DOWN_ROOMS:
            if room not in rooms:
                continue
            await self.home.set_light(room, True, WIND_DOWN_BRIGHTNESS, "warm", source="user")
            changed.append(room)
        return changed

    async def _shift_tasks(self) -> list[int]:
        if self.board is None:
            return []
        tomorrow = (self.clock.now().date() + timedelta(days=1)).isoformat()
        moved = []
        today = self.clock.now().date().isoformat()
        for t in self.board.list():
            if t.get("state") in ("done", "parked", "waiting_on_you"):
                continue
            due = str(t.get("due") or "")[:10]
            if due and due > today:
                continue
            await self.board.update(int(t["id"]), due=tomorrow)
            moved.append(int(t["id"]))
        return moved

    def _morning_buffer(self, offer: dict[str, Any]) -> dict[str, Any] | None:
        if self.reminders is None:
            return None
        first = _parse((offer.get("signals") or {}).get("first"))
        now = self.clock.now()
        if first is None:
            when = (now + timedelta(days=1)).replace(hour=6, minute=30, second=0, microsecond=0)
        else:
            first = _aware(first, now)
            when = first - timedelta(minutes=30)
        if when <= now:
            when = now + timedelta(minutes=5)
        return self.reminders.add("Leave a little extra buffer this morning.", when)

    # -------------------------------------------------------------- background
    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop(), name="proactive-rules")

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:  # noqa: BLE001
                log.debug("proactive rules stop failed", exc_info=True)

    async def _loop(self) -> None:
        while True:
            try:
                if any(self.enabled(r.id) for r in RULES):
                    await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.exception("proactive rules tick failed")
            await asyncio.sleep(CHECK_S)


def _num(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
