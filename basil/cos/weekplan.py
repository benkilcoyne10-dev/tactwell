"""Plan my week: "Basil, plan my week" lays out the whole week across missions, training and family, with
calendar holds that wait for the user's yes.

Everything is computed in code from real data, with no model call:

* the week: today through Sunday, or next Monday through Sunday when asked on a weekend; each day's events from
  the real calendar (a demo calendar is never planned around), booked against free waking hours, its key dates,
  and all-day events (a move, a trip) that make it a heavy day;
* missions: the next move of the three missions that need it most (the war council's ranking), each a 90-minute
  hold in the morning-most free stretch on its own day, light days first;
* training: the sessions already on the calendar against the user's weekly target (4 unless he set another), and
  60-minute holds for the gap, late afternoon first, never on back-to-back days;
* family: the family member Basil hasn't heard the user talk to the longest (only people he has told Basil about),
  one 30-minute evening hold with the days since they last talked as the reason.

Each hold carries the data behind it. Nothing goes on the calendar until the user says yes: a yes sends the hold
through the existing calendar write tool, which waits for his confirmation (and PIN when one is set) like every
calendar change. With read-only Google access a yes marks the hold accepted for him to add himself.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, time, timedelta
from typing import Any

from .capacity import booked_minutes
from .training import TRAINING_RE
from .weekend import WAKING, _clock, _parse, free_blocks

log = logging.getLogger(__name__)

KEY = "weekplan."                 # + the plan's Monday, ISO
TARGET_KEY = "weekplan.training_target"
AHEAD_KEY = "weekplan.ahead"     # the Monday of a "next week" plan the user asked for
DEFAULT_TRAINING = 4
MISSION_MIN, TRAIN_MIN, FAMILY_MIN = 90, 60, 30
HEAVY_SHARE = 0.7                 # a day booked past this share of waking hours is a crunch day
TRAIN_PREF = (time(16, 0), time(19, 30))   # training goes late afternoon when it can
FAMILY_PREF = (time(18, 0), time(21, 0))   # family time in the evening
FAMILY = {"girlfriend", "partner", "wife", "fiancee", "fiancée", "mom", "mother", "dad", "father", "sister",
          "brother", "grandma", "grandmother", "grandpa", "grandfather", "family"}
RANK = {"at_risk": 0, "behind": 1, "on_track": 2, "unknown": 3, "done": 4}
_ASK = re.compile(r"\b(plan|lay out|map out|block out|set up|organi[sz]e)\s+(my|the|this|next)\s+(?:whole\s+)?week\b")


def is_plan_request(text: str) -> bool:
    t = " ".join((text or "").lower().replace(",", " ").split())
    return bool(_ASK.search(t)) or t.rstrip("?.! ") in ("week plan", "my week plan", "plan the week")


_NUM = {"zero": 0, "no": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}
_TARGET = re.compile(r"\b(\d|zero|no|one|two|three|four|five|six|seven)\s+(?:training\s+)?"
                     r"(?:training sessions?|sessions?|workouts?|lifts?|trainings?)\b")


def asked_target(text: str) -> int | None:
    """'plan my week with 3 training sessions' -> 3; None when no number of sessions is said."""
    m = _TARGET.search((text or "").lower())
    if not m:
        return None
    n = _NUM.get(m.group(1), None) if not m.group(1).isdigit() else int(m.group(1))
    return n if n is not None and 0 <= n <= 7 else None


_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_DATED = re.compile(r"\b(" + "|".join(_MONTHS) + r")[a-z]*\.?\s+(\d{1,2})\b", re.I)


def dated(text: str, around: date) -> date | None:
    """The first month-day a move names ("move-in day (Tue Dec 1)"), in the year that puts it nearest ``around``."""
    m = _DATED.search(text or "")
    if not m:
        return None
    month, day = _MONTHS.index(m.group(1).lower()[:3]) + 1, int(m.group(2))
    best = None
    for year in (around.year - 1, around.year, around.year + 1):
        try:
            d = date(year, month, day)
        except ValueError:
            continue
        if best is None or abs((d - around).days) < abs((best - around).days):
            best = d
    return best


def asked_next_week(text: str) -> bool:
    return bool(re.search(r"\bnext\s+(?:whole\s+)?week\b", (text or "").lower()))


def week_days(today: date, ahead: bool = False) -> list[date]:
    """Today through Sunday on a weekday; next Monday through Sunday on a weekend or when ``ahead``."""
    start = today if today.weekday() < 5 and not ahead else today + timedelta(days=7 - today.weekday())
    return [start + timedelta(days=i) for i in range((6 - start.weekday()) + 1)]


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _label(d: date, today: date) -> str:
    if d == today:
        return "Today"
    if d == today + timedelta(days=1):
        return "Tomorrow"
    return f"{d:%a} {d:%b} {d.day}"


def _span(minutes: int) -> str:
    h, m = divmod(int(minutes), 60)
    return f"{h} h" if h and not m else f"{h} h {m} m" if h else f"{m} min"


def _inside(block: tuple[datetime, datetime], pref: tuple[time, time], minutes: int) -> datetime | None:
    """The earliest start inside ``pref`` where ``minutes`` fit in ``block``, or None."""
    s, e = block
    lo = max(s, s.replace(hour=pref[0].hour, minute=pref[0].minute))
    hi = min(e, e.replace(hour=pref[1].hour, minute=pref[1].minute) + timedelta(minutes=minutes))
    return lo if hi - lo >= timedelta(minutes=minutes) else None


class WeekPlan:
    def __init__(self, db: Any, clock: Any, google: Any = None, *, missions: Any = None, people: Any = None,
                 keydates: Any = None, registry: Any = None) -> None:
        self.db, self.clock, self.google = db, clock, google
        self.missions, self.people, self.keydates, self.registry = missions, people, keydates, registry

    # ------------------------------------------------------------------ storage
    def _key(self, monday: date) -> str:
        return f"{KEY}{monday.isoformat()}"

    def cached(self, today: date | None = None) -> dict[str, Any] | None:
        today = today or self.clock.now().date()
        return self._read(_monday(week_days(today)[0]))

    def upcoming(self) -> dict[str, Any] | None:
        """The next-week plan the user asked for, while it is still ahead of the week cached() reads."""
        monday = self.db.get_setting(AHEAD_KEY, "")
        usual = _monday(week_days(self.clock.now().date())[0]).isoformat()
        return self._read(date.fromisoformat(monday)) if monday > usual else None

    def shown(self) -> dict[str, Any] | None:
        """The plan on screen: the one the user asked for last."""
        return self.upcoming() or self.cached()

    def _read(self, monday: date) -> dict[str, Any] | None:
        raw = self.db.get_setting(self._key(monday), "")
        try:
            plan = json.loads(raw) if raw else None
        except ValueError:
            return None
        if plan and plan.get("days") and plan.get("training"):
            self._relabel(plan, self.clock.now().date())
        if plan and plan.get("holds"):  # an unanswered hold whose time has come is no longer a question
            now = self.clock.now()
            plan["holds"] = [h for h in plan["holds"] if h["state"] != "proposed"
                             or (_parse(h.get("start"), now.tzinfo) or now) >= now]
        return plan

    def current(self, today: date | None = None) -> dict[str, Any] | None:
        """cached(), or on a weekend with no new plan yet, the week that is ending: its holds still stand."""
        today = today or self.clock.now().date()
        return self.cached(today) or self.cached(_monday(today))

    def _relabel(self, plan: dict[str, Any], today: date) -> None:
        """"Today" and "Tomorrow" are counted from when the plan is read, not from when it was made."""
        rows = plan["days"]
        for r in rows:
            r["label"] = _label(date.fromisoformat(r["date"]), today)
        for h in plan.get("holds") or []:
            h["label"] = f"{_label(date.fromisoformat(h['date']), today)}, {h['label'].split(', ', 1)[-1]}"
        last = date.fromisoformat(rows[-1]["date"])
        plan["range"] = f"{rows[0]['label']} to {last:%a} {last:%b} {last.day}"
        plan["heavy"] = [r["label"] for r in rows if r["heavy"]]
        plan["due"] = [{"date": r["label"], "title": t} for r in rows for t in r["due"]]
        plan["summary"] = self._summary(rows, plan.get("holds") or [], plan["training"]["booked"],
                                        plan["training"]["target"], plan["free_min"])

    def _save(self, plan: dict[str, Any]) -> None:
        self.db.set_setting(self._key(date.fromisoformat(plan["monday"])), json.dumps(plan))

    def training_target(self) -> int:
        try:
            n = int(self.db.get_setting(TARGET_KEY, "") or DEFAULT_TRAINING)
        except ValueError:
            n = DEFAULT_TRAINING
        return max(0, min(7, n))

    def set_training_target(self, n: int) -> int:
        n = max(0, min(7, int(n)))
        self.db.set_setting(TARGET_KEY, str(n))
        return n

    # ------------------------------------------------------------------ inputs
    def _real_calendar(self) -> bool:
        g = self.google
        return g is not None and getattr(g, "name", "") != "fixture"

    async def _events(self, start: datetime, end: datetime) -> list[dict[str, Any]] | None:
        if not self._real_calendar():
            return None
        try:
            return list(await self.google.events(start, end) or [])
        except Exception:  # noqa: BLE001 - no calendar, no plan
            log.debug("week plan: calendar read failed", exc_info=True)
            return None

    def _bets(self, n: int = 3) -> list[dict[str, Any]]:
        if self.missions is None:
            return []
        try:
            rows = self.missions.board()["missions"]
        except Exception:  # noqa: BLE001
            log.debug("week plan: missions failed", exc_info=True)
            return []
        # a training mission's move ("Train today") is covered by the training holds, so it isn't a bet here
        open_ = [r for r in rows if r.get("status") != "done" and r.get("next_move")
                 and not TRAINING_RE.search(f"{r.get('name', '')} {r['next_move'].get('move', '')}")]
        open_.sort(key=lambda r: (RANK.get(r.get("status"), 3),
                                  r["days_left"] if r.get("days_left") is not None else 9999))
        picked = [{"mission": r["id"], "name": r["name"], "move": r["next_move"]["move"],
                   "why": r["next_move"].get("why") or r.get("line") or r.get("status_label", "")} for r in open_]
        council = getattr(self, "council", None)
        if council is not None:  # the bets the user took at the war council go first, in his words
            from .councilwalk import accepted_bets

            taken = [{"mission": b["mission"], "name": b.get("name", ""), "move": b["move"],
                      "why": "your war council bet"} for b in accepted_bets(council)]
            ids = {b["mission"] for b in taken}
            picked = taken + [p for p in picked if p["mission"] not in ids]
        return picked[:n]

    def _family(self) -> dict[str, Any] | None:
        """The family member the user told Basil about who's gone longest without a talk (never-logged first)."""
        if self.people is None:
            return None
        try:
            cards = [c for c in self.people.list() if str(c.get("relation") or "").lower().strip() in FAMILY]
        except Exception:  # noqa: BLE001
            log.debug("week plan: people failed", exc_info=True)
            return None
        if not cards:
            return None
        cards.sort(key=lambda c: -(c["days_since_talked"] if c.get("days_since_talked") is not None else 10_000))
        return cards[0]

    def _recovery(self) -> dict[int, dict[str, Any]]:
        """The user's readiness by weekday from his own history (set by the app as .recovery); {} with no pattern."""
        rw = getattr(self, "recovery", None)
        if rw is None:
            return {}
        try:
            return rw.pattern() or {}
        except Exception:  # noqa: BLE001 - no pattern, the plain order
            log.debug("week plan: recovery pattern failed", exc_info=True)
            return {}

    def _stretch(self, kind: str) -> tuple[int, str] | None:
        """The energy map's learned hours for "deep" or "training" (set by the app as .energy); None while thin."""
        energy = getattr(self, "energy", None)
        if energy is None:
            return None
        try:
            return energy.stretch(kind)
        except Exception:  # noqa: BLE001 - no map, the usual hours
            log.debug("week plan: energy map failed", exc_info=True)
            return None

    def _keydates(self, days: list[date]) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        if self.keydates is None:
            return out
        wanted = {d.isoformat() for d in days}
        try:
            for k in self.keydates.all():
                if k.get("date") in wanted and not k.get("routine"):  # a practice is no deadline
                    out.setdefault(k["date"], []).append(str(k.get("title") or ""))
        except Exception:  # noqa: BLE001
            log.debug("week plan: key dates failed", exc_info=True)
        return out

    # ------------------------------------------------------------------ the plan
    async def plan(self, refresh: bool = False, ahead: bool = False) -> dict[str, Any]:
        now = self.clock.now()
        days = week_days(now.date(), ahead)
        monday = _monday(days[0])
        if ahead or refresh:
            self.db.set_setting(AHEAD_KEY, monday.isoformat() if ahead else "")
        old = self._read(monday)
        if old is not None and not refresh:
            return old
        tz = now.tzinfo
        start = datetime.combine(days[0], time(0), tzinfo=tz)
        events = await self._events(start, datetime.combine(days[-1] + timedelta(days=1), time(0), tzinfo=tz))
        if events is None:
            return {"available": False, "monday": monday.isoformat(),
                    "reason": "I can't see your real calendar right now, so I won't plan around a guess."}
        from ..redact import strip_street_address

        due = self._keydates(days)
        day_rows: list[dict[str, Any]] = []
        free: dict[date, list[tuple[datetime, datetime]]] = {}
        trained: dict[date, int] = {}
        for d in days:
            todays = [e for e in events if self._on(e, d, tz)]
            cut = now if d == now.date() else None
            free[d] = sorted(free_blocks(d, todays, tz, WAKING, not_before=cut), key=lambda b: b[0])
            waking = int((datetime.combine(d, WAKING[1]) - datetime.combine(d, WAKING[0])).total_seconds() // 60)
            booked = booked_minutes(d, todays, tz)
            all_day = [strip_street_address(str(e.get("title") or ""))[:60] for e in todays if e.get("all_day")]
            trained[d] = sum(1 for e in todays if not e.get("all_day") and TRAINING_RE.search(str(e.get("title") or "")))
            items = []
            for e in sorted((e for e in todays if not e.get("all_day")), key=lambda e: str(e.get("start"))):
                s = _parse(e.get("start"), tz)
                items.append({"time": _clock(s) if s else "", "title": strip_street_address(str(e.get("title") or ""))[:70]})
            day_rows.append({
                "date": d.isoformat(), "label": _label(d, now.date()), "events": items, "all_day": all_day,
                "booked_min": booked, "free_min": sum(int((b[1] - b[0]).total_seconds() // 60) for b in free[d]),
                "heavy": bool(all_day) or (waking and booked / waking >= HEAVY_SHARE), "due": due.get(d.isoformat(), []),
                "training": trained[d]})
        heavy = {date.fromisoformat(r["date"]) for r in day_rows if r["heavy"]}
        holds: list[dict[str, Any]] = []
        taken: dict[date, list[tuple[datetime, datetime]]] = {d: [] for d in days}

        def room(d: date, minutes: int, pref: tuple[time, time] | None) -> datetime | None:
            for b in free[d]:
                segs = [b]
                for t0, t1 in sorted(taken[d]):  # carve out holds already placed this plan
                    nxt = []
                    for s, e in segs:
                        if t1 <= s or t0 >= e:
                            nxt.append((s, e))
                            continue
                        if t0 > s:
                            nxt.append((s, t0))
                        if t1 < e:
                            nxt.append((t1, e))
                    segs = nxt
                for seg in segs:
                    at = _inside(seg, pref, minutes) if pref else (seg[0] if seg[1] - seg[0] >= timedelta(minutes=minutes) else None)
                    if at is not None:
                        return at
            return None

        def place(kind: str, title: str, why: str, d: date, at: datetime, minutes: int, ref: str = "") -> None:
            end = at + timedelta(minutes=minutes)
            taken[d].append((at, end))
            holds.append({"id": f"{kind}-{ref or len(holds)}-{d.isoformat()}", "kind": kind, "title": title,
                          "why": why, "date": d.isoformat(), "start": at.isoformat(), "end": end.isoformat(),
                          "label": f"{_label(d, now.date())}, {_clock(at)} to {_clock(end)}", "minutes": minutes,
                          "state": "proposed"})

        order = sorted(days, key=lambda d: (d in heavy, days.index(d)))  # light days first
        used_mission: set[date] = set()
        deep = self._stretch("deep")
        deep_pref = (time(deep[0]), time(deep[0] + 1, 30)) if deep else None  # starts that stay in the stretch
        for bet in self._bets():
            by = dated(bet["move"], days[0])  # "Get ready for move-in day (Tue Dec 1)": only before that day
            for d in order:
                if d in used_mission or (by is not None and d >= by):
                    continue
                best_at = room(d, MISSION_MIN, deep_pref) if deep_pref else None
                at = best_at or room(d, MISSION_MIN, None)  # else the morning-most free stretch: deep work early
                if at is not None:
                    used_mission.add(d)
                    why = f"{bet['name']}: {bet['why']}".strip(": ")
                    if best_at is not None:
                        why += f"; {deep[1]} is when you finish the most"
                    place("mission", bet["move"], why, d, at, MISSION_MIN, bet["mission"])
                    break

        target = self.training_target()
        booked_sessions = sum(trained.values())
        gap = max(0, target - booked_sessions)
        train_days = {d for d, n in trained.items() if n}
        recovery = self._recovery() if gap else {}
        from .recoveryweek import rank_days, reason
        from .recoveryweek import table as recovery_table

        train_order = rank_days(order, recovery, heavy) if recovery else order  # best recovery days first
        usual = self._stretch("training") if gap else None
        usual_pref = (time(usual[0]), time(usual[0] + 2)) if usual else None

        def train_at(d: date) -> datetime | None:  # his usual training hours, then late afternoon, then any room
            return ((room(d, TRAIN_MIN, usual_pref) if usual_pref else None)
                    or room(d, TRAIN_MIN, TRAIN_PREF) or room(d, TRAIN_MIN, None))

        for _ in range(gap):
            best = None
            for d in train_order:
                if d in train_days or (d - timedelta(days=1)) in train_days or (d + timedelta(days=1)) in train_days:
                    continue
                at = train_at(d)
                if at is not None:
                    best = (d, at)
                    break
            if best is None:  # no rest day left between sessions: take any day without one
                for d in train_order:
                    if d in train_days:
                        continue
                    at = train_at(d)
                    if at is not None:
                        best = (d, at)
                        break
            if best is None:
                break
            d, at = best
            train_days.add(d)
            why = f"{booked_sessions} of {target} sessions on the calendar {'next' if ahead else 'this'} week"
            rec = reason(d, recovery)
            if usual and usual[0] <= at.hour <= usual[0] + 2:
                why += f"; you usually train {usual[1]}"
            place("training", "Hard session" if rec else "Training session", f"{why}; {rec}" if rec else why,
                  d, at, TRAIN_MIN)

        fam = self._family()
        if fam is not None:
            since = fam.get("days_since_talked")
            why = (f"last talked {since} days ago" if since is not None else "no talk with them logged yet")
            for d in sorted(days, key=lambda d: (d in heavy, -days.index(d))):  # later in the week, light days
                at = room(d, FAMILY_MIN, FAMILY_PREF)
                if at is not None:
                    place("family", f"Call {fam['name']}", f"{fam['name']} ({fam['relation']}): {why}", d, at,
                          FAMILY_MIN, str(fam.get("id", "")))
                    break

        old = self._read(monday) or old  # read again: he may have answered while the calendar was read
        if old:  # keep the user's answers on holds that are proposed again
            states = {h["id"]: h["state"] for h in old.get("holds", [])}
            for h in holds:
                h["state"] = states.get(h["id"], h["state"])
        holds.sort(key=lambda h: h["start"])
        total_free = sum(r["free_min"] for r in day_rows)
        plan = {"available": True, "monday": monday.isoformat(), "made_at": now.isoformat(),
                "range": f"{_label(days[0], now.date())} to {days[-1]:%a} {days[-1]:%b} {days[-1].day}",
                "days": day_rows, "holds": holds, "free_min": total_free,
                "training": {"booked": booked_sessions, "target": target,
                             **({"recovery": recovery_table(recovery)} if recovery else {})},
                "heavy": [r["label"] for r in day_rows if r["heavy"]],
                "due": [{"date": r["label"], "title": t} for r in day_rows for t in r["due"]],
                "summary": self._summary(day_rows, holds, booked_sessions, target, total_free)}
        self._save(plan)
        return plan

    @staticmethod
    def _on(ev: dict[str, Any], day: date, tz: Any) -> bool:
        if ev.get("all_day"):  # Google's all-day end is exclusive
            s, f = str(ev.get("start") or "")[:10], str(ev.get("end") or "")[:10]
            return bool(s) and (s <= day.isoformat() < f if f > s else s == day.isoformat())
        s, f = _parse(ev.get("start"), tz), _parse(ev.get("end"), tz)
        if s is None:
            return False
        f = f or s
        return s.date() <= day <= f.date() and not (f.date() == day and f.time() == time(0) and s.date() < day)

    @staticmethod
    def _summary(days: list[dict[str, Any]], holds: list[dict[str, Any]], booked: int, target: int,
                 free_min: int) -> str:
        parts = [f"{_span(free_min)} free across {len(days)} day{'s' if len(days) != 1 else ''}."]
        heavy = [d["label"] for d in days if d["heavy"]]
        if heavy:
            parts.append(f"Heavy: {', '.join(heavy)}.")
        due = [f"{t} ({d['label']})" for d in days for t in d["due"]]
        if due:
            parts.append(f"Due: {'; '.join(due[:3])}.")
        if target:
            parts.append(f"Training {booked} of {target} on the calendar.")
        if holds:
            parts.append(f"{len(holds)} hold{'s' if len(holds) != 1 else ''} proposed.")
        return " ".join(parts)

    # ------------------------------------------------------------------ The user's answers
    async def answer_hold(self, hold_id: str, yes: bool, source: str = "hud") -> dict[str, Any]:
        """The user's yes or no on a proposed hold. A yes goes through the calendar write tool, so it still waits for
        his confirmation (and PIN); with read-only access it's marked accepted for him to add himself."""
        from .hold import PERSON

        plan = self.current()
        later = self.upcoming()
        if later and (hold_id == "all" or any(h["id"] == hold_id for h in later.get("holds") or [])):
            plan = later  # the next-week plan on screen
        if plan is None or not plan.get("available"):
            raise KeyError("no week plan yet")
        targets = [h for h in plan["holds"] if h["state"] == "proposed"] if hold_id == "all" else \
            [h for h in plan["holds"] if h["id"] == hold_id]
        if not targets:
            raise KeyError(hold_id)
        note = ""
        for h in targets:
            if not yes:
                h["state"] = "declined"
                continue
            if source not in PERSON:
                raise PermissionError("only the user can say yes to a calendar hold")
            h["state"], why = await self._send(h, source)
            note = why or note
        self._save(plan)
        return {**plan, "note": note}

    async def _send(self, h: dict[str, Any], source: str) -> tuple[str, str]:
        if self.registry is None or not self._real_calendar() or not getattr(self.google, "can_write", False):
            return "accepted", "Basil has read-only calendar access, so add the accepted holds yourself."
        from ..skills.registry import ToolContext

        tz = self.clock.now().tzinfo
        strip = lambda v: datetime.fromisoformat(v).astimezone(tz).replace(tzinfo=None).isoformat(timespec="minutes")  # noqa: E731
        try:
            result = await self.registry.execute("create_calendar_event", {
                "title": f"Hold: {h['title']}"[:120], "start": strip(h["start"]), "end": strip(h["end"]),
                "description": f"Planned by Basil for the week: {h['why']}"[:500]},
                ToolContext(session="weekplan", source=source))
        except Exception:  # noqa: BLE001
            log.exception("week plan: calendar write failed")
            return "accepted", "I couldn't reach the calendar tool, so add it yourself."
        data = getattr(result, "data", result) or {}
        status = str(data.get("status") or "") if isinstance(data, dict) else ""
        if getattr(result, "is_error", False) or status in ("refused", "unavailable"):
            return "accepted", (data.get("reason") if isinstance(data, dict) else "") or "calendar writes are off"
        return "confirming", "Each one waits for your Confirm before it goes on the calendar."

    # ------------------------------------------------------------------ voice
    @staticmethod
    def spoken(plan: dict[str, Any]) -> str:
        if not plan.get("available"):
            return plan.get("reason") or "I can't plan the week right now."
        bits = [f"Your week, {plan['range']}: {plan['summary']}"]
        open_ = [h for h in plan["holds"] if h["state"] == "proposed"]
        if open_:
            bits.append("Proposed: " + "; ".join(f"{h['title']}, {h['label']}" for h in open_[:5]) + ".")
            bits.append("They wait for your yes on the Plan page.")
        return " ".join(bits)


def register_weekplan_tools(registry: Any, planner: WeekPlan) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    async def show(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "") not in PERSON_SOURCES and planner.cached() is None:
            return {"error": "the week is planned when the user asks"}
        if a.get("training_target") is not None and getattr(c, "source", "") in PERSON_SOURCES:
            planner.set_training_target(int(a["training_target"]))
        out = await planner.plan(refresh=bool(a.get("refresh") or a.get("training_target") is not None),
                                 ahead=bool(a.get("next_week")))
        note = ("Say the summary, then the holds with their reasons. Holds wait for the user's yes; nothing is on the "
                "calendar until he says yes and confirms.")
        manual = getattr(planner, "manual", None)  # The user's operating manual (cos/opmanual.py), set by the app
        lines = manual.lines() if manual is not None else []
        if lines:
            out = {**out, "manual": lines}
            note += (" Check the holds against his operating manual lines and say plainly if a hold goes against one "
                     "of them (his words win).")
        return {**out, "note": note}

    async def answer(a: dict[str, Any], c: Any) -> Any:
        src = getattr(c, "source", "")
        if src not in PERSON_SOURCES:
            return {"error": "only the user answers a week hold"}
        try:
            out = await planner.answer_hold(str(a["hold_id"]), bool(a["yes"]), source=src)
        except (KeyError, PermissionError) as exc:
            return {"error": str(exc).strip("'")}
        return {"holds": out["holds"], "note": out.get("note", "")}

    registry.register(Tool(
        "plan_my_week",
        "Lay out the user's week from his real calendar: free time per day, heavy days, what's due, and proposed holds "
        "for his mission bets, training sessions and family time, each with the data behind it. Holds wait for "
        "his yes.",
        obj_schema({"refresh": {"type": "boolean", "description": "re-plan from the latest calendar"},
                    "next_week": {"type": "boolean", "description": "The user asked for next week, not this one"},
                    "training_target": {"type": "integer", "description": "sessions per week the user wants (0-7)"}}),
        show, category="cos", skill_callable=False))
    registry.register(Tool(
        "answer_week_hold",
        "The user's yes or no on a proposed week-plan hold (or hold_id 'all' for every open one). A yes goes through "
        "the calendar confirmation like any calendar change.",
        obj_schema({"hold_id": {"type": "string"}, "yes": {"type": "boolean"}}, required=["hold_id", "yes"]),
        answer, category="cos", skill_callable=False))
