"""Missions: each of the user's ambitions as a living mission with an outcome, a metric, a target, a deadline, the
why, and the people, places and dates it touches. Its status (on track, behind, at risk) is computed from real
data (coaching clients, the move-and-launch list, training days), never guessed: a mission whose
metric has no real data yet, or no target, says so and has no status.

Basil seeds no missions in a new install; the user adds his own. A seeded mission stays proposed until the user confirms or edits them; proposed targets are marked as Basil's
suggestion, not the user's.

Two kinds of metric:
* "total": a count toward a target by a deadline (paying clients, list items). Status compares the
  share of the target reached with the share of the time used since the mission started.
* "rate": a weekly habit with no end (training days a week). Status compares this week's value with the target.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import re
from datetime import date, datetime, time, timedelta
from typing import Any, Callable

from ..localpack import L
from .nextmove import next_move

log = logging.getLogger(__name__)

KEY = "missions.list"
STATES = ("proposed", "active", "paused", "done", "dropped")
STATUSES = ("on_track", "behind", "at_risk", "done", "unknown")
LABEL = {"on_track": "on track", "behind": "behind", "at_risk": "at risk", "done": "done", "unknown": "no data yet"}
EDITABLE = ("name", "outcome", "unit", "target", "deadline", "why", "people", "places", "dates", "state")
# how far progress may trail the clock before a total mission is behind, then at risk
BEHIND_GAP, RISK_GAP = 0.10, 0.25

SEEDS: list[dict[str, Any]] = []  # a store starts with no missions
# Added to an existing board once, when the VA hub has something in it (the seeds above only fill an empty board).
VA_SEED: dict[str, Any] = {
    "id": "va", "name": "VA benefits", "outcome": "Every VA appointment kept and every VR&E step done on time",
    "metric": "va_steps", "kind": "total", "unit": "VR&E steps done", "target": None, "start": "2026-11-29",
    "deadline": None, "why": "The benefits he earned, kept moving without a missed exam or a late form.",
    "people": [], "places": [], "dates": [],
    "target_note": "the counselor's task list sets it: every VR&E task you add counts"}
VA_ADDED = "missions.va_added"
# Same, once GitHub has answered: a year-one goal of growing the owner's name.
NAME_SEED: dict[str, Any] = {
    "id": "my-name", "name": "Grow my name", "outcome": "More people knowing the owner's work, starting with Tactwell",
    "metric": "github_stars", "kind": "total", "unit": "GitHub stars", "target": None, "start": "2026-12-09",
    "deadline": None, "why": "Year one is about being known for what he builds.",
    "people": [], "places": [], "dates": [], "target_note": "the owner sets one when they want one"}
NAME_ADDED = "missions.name_added"

STEP_KEY = "missions.step_tasks"
_ID = re.compile(r"[^a-z0-9]+")


def _slug(text: str) -> str:
    return _ID.sub("-", text.lower()).strip("-")[:40] or "mission"


def judge_total(value: float, target: float, start: date, deadline: date, today: date) -> tuple[str, float]:
    """(status, share of time used) for a count toward a target by a deadline."""
    if value >= target:
        return "done", 1.0
    span = max(1, (deadline - start).days)
    used = min(1.0, max(0.0, (today - start).days / span))
    if today > deadline:
        return "at_risk", 1.0
    gap = used - value / target
    status = "on_track" if gap <= BEHIND_GAP else "behind" if gap <= RISK_GAP else "at_risk"
    return status, round(used, 3)


def judge_rate(value: float, target: float) -> str:
    """Status for a weekly habit: at target is on track, one short is behind, more is at risk."""
    return "on_track" if value >= target else "behind" if value >= target - 1 else "at_risk"


# ---------------------------------------------------------------------- pace projection
HIST_KEY = "missions.history"
HIST_DAYS = 90        # daily readings kept per mission
PACE_WINDOW = 21      # the trend is fitted over the last three weeks of readings
STEADY_DAYS = 7       # a pace measured over a week or more can call a mission behind
MIN_SPAN = 3          # a projection needs readings at least this many days apart; less is too early to say
TREND_DAYS = 14       # the trend line the HUD draws
CAL_TTL_S = 600       # today's calendar is re-read at most every 10 minutes
CAL_TIMEOUT_S = 6.0   # a slow calendar never holds up the board


def _day(d: date) -> str:
    return f"{d:%b} {d.day}"


def _need_text(per_day: float) -> str:
    if per_day >= 0.95:
        return f"about {max(1, round(per_day)):g} more a day"
    if per_day * 7 >= 0.95:
        return f"about {max(1, round(per_day * 7)):g} more a week"
    return f"about 1 every {max(2, round(1 / per_day))} days" if per_day > 0 else "nothing more"


def since_recount(samples: list[tuple[date, float]]) -> list[tuple[date, float]]:
    """The readings since the count last went down. A count of finished things only drops when the list itself was
    rebuilt, so what came before measures a different list ("no movement" beside 7 of 8 done)."""
    cut = 0
    for i in range(1, len(samples)):
        if samples[i][1] < samples[i - 1][1]:
            cut = i
    return samples[cut:]


def plan_steps(m: dict[str, Any]) -> list[str]:
    """The steps of a hand-logged mission whose target counts its plan's milestones; [] for any other mission."""
    steps = [str(s.get("what") or "") for s in (m.get("plan") or {}).get("milestones") or [] if isinstance(s, dict)]
    return steps if m.get("metric") == "manual" and steps and m.get("target") == len(steps) else []


def fit_pace(samples: list[tuple[date, float]], today: date, window: int = PACE_WINDOW) -> tuple[float, int] | None:
    """(units per day, days the readings span) from a least-squares line through the last `window` days of
    daily readings, or None when they span fewer than MIN_SPAN days (too early to say)."""
    pts = sorted((d, v) for d, v in samples if 0 <= (today - d).days <= window)
    if len(pts) < 2:
        return None
    span = (pts[-1][0] - pts[0][0]).days
    if span < MIN_SPAN:
        return None
    xs = [(d - pts[0][0]).days for d, _ in pts]
    ys = [float(v) for _, v in pts]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    den = sum((x - mx) ** 2 for x in xs)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den if den else 0.0
    return slope, span


def project(samples: list[tuple[date, float]], value: float, target: float | None, deadline: date | None,
            today: date, unit: str) -> dict[str, Any]:
    """The plain forecast for a count toward a target: "at this pace, 112 pages by Jan 5; you need 150,
    about 4 more a day". Built only from real daily readings; with too few it says it's too early."""
    out: dict[str, Any] = {"per_day": None, "projected": None, "need_per_day": None, "reach": None,
                           "basis_days": 0, "line": ""}
    if target is None or value >= target:
        return out
    if deadline is not None and today > deadline:
        out["line"] = f"the {_day(deadline)} deadline has passed at {value:g} of {target:g}"
        return out
    days_left = (deadline - today).days if deadline else None
    if days_left is not None:
        out["need_per_day"] = round((target - value) / max(1, days_left), 2)
    fit = fit_pace(samples, today)
    if fit is None:
        n = len({d for d, _ in samples})
        out["line"] = (f"too early to project: {n} day{'s' if n != 1 else ''} of readings so far"
                       + (f"; {target:g} by {_day(deadline)} needs {_need_text(out['need_per_day'])}"
                          if deadline is not None else ""))
        return out
    per_day, span = fit
    out.update({"per_day": round(per_day, 3), "basis_days": span})
    if per_day <= 0.001:
        out["line"] = (f"no movement over the last {span} days"
                       + (f"; {target:g} {unit} by {_day(deadline)} needs {_need_text(out['need_per_day'])}"
                          if deadline is not None else ""))
        return out
    reach = today + timedelta(days=math.ceil((target - value) / per_day))
    out["reach"] = reach.isoformat()
    if deadline is None:
        out["line"] = f"at this pace, {target:g} {unit} by {_day(reach)}"
        return out
    projected = value + per_day * days_left
    out["projected"] = int(projected) if projected < target else target
    if reach <= deadline:
        early = (deadline - reach).days
        when = "right on the deadline" if early == 0 else f"{early} day{'s' if early != 1 else ''} before the deadline"
        out["line"] = f"at this pace, {target:g} {unit} by {_day(reach)}, {when}"
    else:
        out["line"] = (f"at this pace, {int(projected)} {unit} by {_day(deadline)}; you need {target:g}, "
                       f"{_need_text(out['need_per_day'])}")
    return out


def blockers(row: dict[str, Any], reading: dict[str, Any] | None) -> list[str]:
    """What stands between a mission and a real status, from its data only: no source yet, no target, items past
    their date, a deadline gone, the user's yes still pending. Short phrases for the Mission Control card."""
    if row.get("status") == "done":
        return []
    out: list[str] = []
    if reading is None:
        out.append(f"no {row.get('unit') or 'data'} on file yet")
    elif not row.get("target"):
        note = str(row.get("target_note") or "")
        out.append(f"no target yet ({note})" if note else "no target yet")
    overdue = int((reading or {}).get("overdue") or 0)
    if overdue:
        out.append(f"{overdue} item{'s' if overdue != 1 else ''} past {'its' if overdue == 1 else 'their'} date")
    left = row.get("days_left")
    if left is not None and left < 0:
        out.append(f"the deadline passed {-left} day{'s' if left != -1 else ''} ago")
    if row.get("proposed"):
        out.append("waiting for your yes")
    return out


# the words that name a mission besides its own name
ALIASES = {"business": "coaching", "clients": "coaching", "move": L("maple-ave"), "house": L("maple-ave"),
           "home": L("maple-ave"), "training": "strength", "gym": "strength", "lifting": "strength",
           "vr&e": "va", "veteran": "va", "benefits": "va"}


class Missions:
    def __init__(self, db: Any, clock: Any, *, crm: Any = None, fresh: Any = None,
                 kpis: Any = None, google: Any = None, seeds: list[dict[str, Any]] | None = None) -> None:
        self.seeds = SEEDS if seeds is None else seeds
        self.db = db
        self.clock = clock
        self.crm, self.fresh, self.kpis = crm, fresh, kpis
        self.google = google
        self.strength_targets: Any = None  # set by the app: lift targets and their pace for the Strength card
        self.va: Any = None                # set by the app: the VA hub, for the VA benefits mission
        self.growth: Any = None            # set by the app: Tactwell's public numbers (cos/namegrowth)
        self.momentum: Any = None          # set by the app: each card's 7-day trend arrow (cos/momentum)
        # today's timed events, read async by refresh_calendar() so the sync status() can find free time
        self._cal: dict[str, Any] = {"day": None, "events": [], "at": None}
        self.metrics: dict[str, Callable[[], dict[str, Any] | None]] = {
            "paying_clients": self._clients, "move_list": self._move_list,
            "training_days": self._training, "va_steps": self._va,
            "github_stars": lambda: self.growth.reading() if self.growth is not None else None,
        }

    # ------------------------------------------------------------------ storage
    def _load(self) -> list[dict[str, Any]]:
        raw = self.db.get_setting(KEY, "")
        if not raw:
            seeded = [{**m, "state": "proposed", "target_by": "basil" if m["target"] is not None else "data"}
                      for m in self.seeds]
            self._save(seeded)
            return seeded
        try:
            data = json.loads(raw)
        except ValueError:
            return []
        missions = [m for m in data if isinstance(m, dict)] if isinstance(data, list) else []
        return self._maybe_add_name(self._maybe_add_va(missions))

    def _maybe_add_name(self, missions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Propose "Grow my name" once, when there is a real number for it."""
        if (self.growth is None or self.db.get_setting(NAME_ADDED, "") or self.growth.reading() is None
                or any(m.get("id") == NAME_SEED["id"] for m in missions)):
            return missions
        missions = [*missions, {**NAME_SEED, "state": "proposed", "target_by": "data"}]
        self._save(missions)
        self.db.set_setting(NAME_ADDED, self._today().isoformat())
        return missions

    def _maybe_add_va(self, missions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Propose the VA mission once, when the VA hub holds something real; never again after (dropped stays)."""
        if self.va is None or self.db.get_setting(VA_ADDED, "") or any(m.get("id") == "va" for m in missions):
            return missions
        try:
            has = self.db.one("SELECT COUNT(*) AS n FROM va_items")
        except Exception:  # noqa: BLE001 - no VA table yet
            return missions
        if not has or not has["n"]:
            return missions
        missions = [*missions, {**VA_SEED, "state": "proposed", "target_by": "data"}]
        self._save(missions)
        self.db.set_setting(VA_ADDED, self._today().isoformat())
        return missions

    def _save(self, missions: list[dict[str, Any]]) -> None:
        self.db.set_setting(KEY, json.dumps(missions))

    def get(self, mission_id: str) -> dict[str, Any] | None:
        return next((m for m in self._load() if m.get("id") == mission_id), None)

    def dropped_ids(self) -> set[str]:
        return {m["id"] for m in self._load() if m.get("state") == "dropped"}

    def find(self, text: str) -> dict[str, Any] | None:
        """A mission by id or by a word in its name ("business" and "coaching" both find coaching)."""
        t = (text or "").strip().lower()
        if not t:
            return None
        missions = self._load()
        for m in missions:
            if m["id"] == t or m["name"].lower() == t:
                return m
        for word, mid in ALIASES.items():
            if word in t:
                hit = next((m for m in missions if m["id"] == mid), None)
                if hit:
                    return hit
        return next((m for m in missions if t in m["name"].lower()), None)

    def update(self, mission_id: str, fields: dict[str, Any]) -> dict[str, Any]:
        missions = self._load()
        m = next((x for x in missions if x.get("id") == mission_id), None)
        if m is None:
            raise KeyError(mission_id)
        for key, value in fields.items():
            if key not in EDITABLE:
                raise ValueError(f"a mission's editable fields are {', '.join(EDITABLE)}")
            if key == "state":
                if value not in STATES:
                    raise ValueError(f"state must be one of {', '.join(STATES)}")
            elif key == "target":
                if value is not None:
                    value = float(value)
                    if value <= 0:
                        raise ValueError("a target is above zero")
                    value = int(value) if value.is_integer() else value
                m["target_by"] = "owner" if value is not None else "data"
            elif key == "deadline":
                if value:
                    date.fromisoformat(str(value))
                value = str(value) if value else None
            elif key in ("people", "places"):
                if not isinstance(value, list):
                    raise ValueError(f"{key} is a list")
                value = [str(v).strip()[:80] for v in value if str(v).strip()][:12]
            elif key == "dates":
                if not isinstance(value, list):
                    raise ValueError("dates is a list of {date, what}")
                clean = []
                for d in value[:12]:
                    date.fromisoformat(str(d.get("date")))
                    clean.append({"date": str(d["date"]), "what": str(d.get("what") or "")[:80]})
                value = clean
            else:
                value = " ".join(str(value).split())[:200]
                if key == "name" and not value:
                    raise ValueError("a mission needs a name")
            m[key] = value
        if m.get("state") == "proposed" and "state" not in fields:
            m["state"] = "active"  # editing a proposed mission is the user taking it on
        self._save(missions)
        return self.status(m)

    def confirm(self, mission_id: str) -> dict[str, Any]:
        return self.update(mission_id, {"state": "active"})

    def add(self, name: str, outcome: str, *, target: float | None = None, deadline: str | None = None,
            why: str = "", unit: str = "") -> dict[str, Any]:
        """A mission the user states himself. Its metric is logged by hand (value) until a data source is wired."""
        name = " ".join(str(name).split())[:80]
        if not name:
            raise ValueError("a mission needs a name")
        if deadline:
            date.fromisoformat(deadline)
        missions = self._load()
        mid, n = _slug(name), 2
        while any(m["id"] == mid for m in missions):
            mid, n = f"{_slug(name)}-{n}", n + 1
        m = {"id": mid, "name": name, "outcome": " ".join(str(outcome).split())[:200], "metric": "manual",
             "kind": "total", "unit": unit[:40] or "steps", "target": target, "start": self._today().isoformat(),
             "deadline": deadline, "why": why[:200], "people": [], "places": [], "dates": [], "state": "active",
             "target_by": "owner" if target is not None else "data", "value": 0, "target_note": ""}
        missions.append(m)
        self._save(missions)
        return self.status(m)

    def set_plan(self, mission_id: str, plan: dict[str, Any]) -> None:
        """A moonshot's drafted plan (milestones, metrics, first moves, risks, competes_with), kept on the mission."""
        missions = self._load()
        m = next((x for x in missions if x.get("id") == mission_id), None)
        if m is None:
            raise KeyError(mission_id)
        m["plan"] = {k: list(plan.get(k) or [])[:5] for k in
                     ("milestones", "metrics", "first_moves", "risks", "competes_with")}
        self._save(missions)

    def log_value(self, mission_id: str, value: float) -> dict[str, Any]:
        """Set the current value of a hand-logged mission (one with no data source)."""
        missions = self._load()
        m = next((x for x in missions if x.get("id") == mission_id), None)
        if m is None:
            raise KeyError(mission_id)
        if m.get("metric") != "manual":
            raise ValueError(f"{m['name']} is measured from real data ({m['unit']}); it can't be set by hand")
        if float(value) < 0:
            raise ValueError("a value is zero or more")
        m["value"] = float(value)
        m["value_at"] = self._today().isoformat()
        self._save(missions)
        return self.status(m)

    async def sync_steps(self, tasks: Any) -> None:
        """Keep a step mission's next step on the task board, and count a step when its task is done
        (on the board or by voice), so nobody logs it by hand."""
        try:
            links = json.loads(self.db.get_setting(STEP_KEY, "") or "{}")
        except ValueError:
            links = {}
        for m in self._load():
            steps = plan_steps(m)
            if not steps or m.get("state") != "active":
                continue
            done = int(m.get("value") or 0)
            link = links.get(m["id"])  # [task id, how many steps are done once it is]
            task = tasks.get(int(link[0])) if link else None
            if task and task["state"] == "done" and link[1] > done:
                done = int(link[1])
                self.log_value(m["id"], done)
            if done < len(steps) and (link is None or link[1] <= done):
                task = await tasks.add(steps[done][:140], note=f"Step {done + 1} of {len(steps)}: {m['name']}")
                links[m["id"]] = [task["id"], done + 1]
        self.db.set_setting(STEP_KEY, json.dumps(links))

    # ------------------------------------------------------------------ metrics from real data
    def _today(self) -> date:
        return self.clock.now().date()

    def _clients(self) -> dict[str, Any] | None:
        if self.crm is None:
            return None
        counts = self.crm.board()["counts"]
        if not sum(counts.values()):
            return None
        bits = [f"{counts.get(s, 0)} {s}" for s in ("trial", "lead") if counts.get(s)]
        return {"value": counts.get("paying", 0), "target": None,
                "detail": ", ".join(bits) or "no one in trial or leads", "source": "the coaching CRM"}

    def _move_list(self) -> dict[str, Any] | None:
        if self.fresh is None or not getattr(self.fresh, "available", False):
            return None
        p = self.fresh.progress()
        total = p["total"] - p["skipped"]
        if total <= 0:
            return None
        detail = f"{p['overdue']} overdue" if p["overdue"] else f"{p['open']} to go, nothing overdue"
        return {"value": p["done"], "target": total, "detail": detail, "source": "the move-and-launch list",
                "overdue": p["overdue"]}

    def _training(self) -> dict[str, Any] | None:
        if self.kpis is None:
            return None
        today = self._today()
        week = len(self.kpis._training_days(today - timedelta(days=6), today))
        month = len(self.kpis._training_days(today - timedelta(days=27), today))
        lifts: list[dict[str, Any]] = []
        if self.strength_targets is not None:
            try:
                lifts = self.strength_targets.card()
            except Exception:  # noqa: BLE001 - a broken target list never hides the training days
                log.debug("missions: strength targets failed", exc_info=True)
        if not month and not lifts:
            return None
        detail = f"{month} days in the last 4 weeks"
        if lifts:  # the card shows detail as is: "12 days in the last 4 weeks · bench press 200→225, on pace"
            detail += " · " + "; ".join(t["short"] for t in lifts[:2])
        return {"value": week, "target": None, "detail": detail, "source": "workouts and logged sets",
                "month": month, "lift_targets": lifts}

    def _va(self) -> dict[str, Any] | None:
        """VR&E steps done vs. all of them, the next VA appointment, what's past due: from the VA hub's own rows
        (appointment notices from VA mail and the user's own entries; the calendar's VA events come in via the hub page)."""
        if self.va is None:
            return None
        today = self._today().isoformat()
        rows = self.db.query("SELECT kind, title, on_date, status, source, note FROM va_items ORDER BY on_date, id")
        if not rows:
            return None
        tasks = [r for r in rows if r["kind"] == "vre" and r["source"] != "email"]
        done = sum(1 for t in tasks if t["status"] == "done")
        open_ = [t for t in tasks if t["status"] == "open"]
        late = [t for t in open_ if t["on_date"] and t["on_date"] < today]
        appts = [r for r in rows if r["kind"] == "appointment" and r["status"] == "open" and r["on_date"] >= today]
        bits = []
        if appts:
            d = date.fromisoformat(appts[0]["on_date"])
            bits.append(f"next appointment {_day(d)}")
        if open_:
            bits.append(f"{len(open_)} VR&E task{'s' if len(open_) != 1 else ''} open"
                        + (f", {len(late)} past due" if late else ""))
        claims = [r for r in rows if r["kind"] in ("claim", "appeal")]
        if claims:
            bits.append(f"latest {claims[-1]['kind']} {claims[-1]['on_date'][5:] or 'undated'}")
        evidence = [r for r in rows if r["kind"] == "evidence"]
        needed = sorted((e for e in evidence if e["status"] == "open"), key=lambda e: e["on_date"] or "9999")
        if evidence:
            bits.append(f"evidence {len(evidence) - len(needed)} of {len(evidence)} in")
        due = sorted((t for t in open_ if t["on_date"] and t["on_date"] >= today), key=lambda t: t["on_date"])
        return {"value": done, "target": len(tasks) or None, "detail": "; ".join(bits) or "nothing open",
                "source": "the VA hub", "overdue": len(late),
                "open": len(appts) + len(needed),  # an exam ahead or evidence owed: not "done", whatever the count
                "va_next_appt": {"title": appts[0]["title"], "date": appts[0]["on_date"]} if appts else None,
                "va_next_task": {"title": due[0]["title"], "date": due[0]["on_date"]} if due else None,
                "va_late": [t["title"] for t in late[:3]],
                "va_evidence": {"title": needed[0]["title"], "date": needed[0]["on_date"], "claim": needed[0]["note"],
                                "needed": len(needed)} if needed else None}

    # ------------------------------------------------------------------ today's calendar (for the free block)
    async def refresh_calendar(self, force: bool = False) -> bool:
        """Read today's events into the cache, at most every CAL_TTL_S seconds. Demo (fixture) calendars are never
        read: a free time from made-up events would pass as the user's. True when the cache holds today's real events."""
        g = self.google
        if g is None or getattr(g, "name", "") == "fixture":
            return False
        now = self.clock.now()
        day = now.date()
        at = self._cal.get("at")
        if (not force and self._cal.get("day") == day and at is not None
                and (now - at).total_seconds() < CAL_TTL_S):
            return True
        try:
            start = datetime.combine(day, time(0, 0), tzinfo=now.tzinfo)
            events = await asyncio.wait_for(g.events(start, start + timedelta(days=1)), CAL_TIMEOUT_S)
        except Exception:  # noqa: BLE001 - no calendar, no free-time move; the move stays "Train today"
            log.debug("missions: calendar read failed", exc_info=True)
            return self._cal.get("day") == day
        self._cal = {"day": day, "events": list(events or []), "at": now}
        return True

    def free_block(self) -> tuple[datetime, datetime] | None:
        """Today's longest free stretch from now on, from the cached real events; None when the cache isn't today's."""
        now = self.clock.now()
        if self._cal.get("day") != now.date():
            return None
        from .weekend import free_blocks
        blocks = free_blocks(now.date(), self._cal["events"], now.tzinfo, not_before=now)
        return blocks[0] if blocks else None

    # ------------------------------------------------------------------ daily readings (for the pace)
    def _history(self) -> dict[str, dict[str, float]]:
        try:
            data = json.loads(self.db.get_setting(HIST_KEY, "") or "{}")
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def _record(self, mission_id: str, value: float, today: date) -> list[tuple[date, float]]:
        """Keep today's reading (the latest one of the day wins) and return the mission's readings, oldest first."""
        hist = self._history()
        days = hist.get(mission_id) if isinstance(hist.get(mission_id), dict) else {}
        key = today.isoformat()
        if days.get(key) != float(value):
            days[key] = float(value)
            days = dict(sorted(days.items())[-HIST_DAYS:])
            hist[mission_id] = days
            self.db.set_setting(HIST_KEY, json.dumps(hist))
        out = []
        for k, v in sorted(days.items()):
            try:
                out.append((date.fromisoformat(k), float(v)))
            except (TypeError, ValueError):
                continue
        return out

    def replay(self, mission_id: str, events: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        """A mission's history for the card's scrubber: each day with a real reading (gaps are never filled in),
        where the straight line to the target stood that day, and the decisions, wins and setbacks in that span."""
        m = self.get(mission_id)
        if m is None:
            raise KeyError(mission_id)
        now = self.status(m)  # takes today's reading first
        target, deadline = now["target"], m.get("deadline")
        start = date.fromisoformat(m.get("start") or self._today().isoformat())
        span = (date.fromisoformat(deadline) - start).days if deadline else 0
        days = []
        for key, value in sorted((self._history().get(str(m["id"])) or {}).items()):
            try:
                d, value = date.fromisoformat(key), float(value)
            except (TypeError, ValueError):
                continue
            pace = None
            if target and m.get("kind") == "rate":
                pace = float(target)
            elif target and span > 0:  # the same line judge_total holds him to
                pace = round(float(target) * min(1.0, max(0.0, (d - start).days / span)), 1)
            days.append({"day": key, "value": value, "pace": pace})
        first = days[0]["day"] if days else ""
        return {"id": m["id"], "name": m["name"], "unit": m.get("unit", ""), "target": target, "days": days,
                "events": sorted(({"day": e["day"], "kind": e["kind"], "text": e["text"]} for e in events or []
                                  if e["kind"] in ("decision", "win", "setback") and days and e["day"] >= first),
                                 key=lambda e: e["day"])}

    # ------------------------------------------------------------------ status
    def status(self, m: dict[str, Any]) -> dict[str, Any]:
        today = self._today()
        out = {k: v for k, v in m.items()}
        steps = plan_steps(m)
        if steps:
            m = {**m, "unit": "steps"}
            out["unit"] = "steps"
        reading: dict[str, Any] | None
        if m.get("metric") == "manual":
            reading = {"value": m.get("value", 0), "target": None, "detail": "logged by hand", "source": "The user"}
        else:
            fn = self.metrics.get(str(m.get("metric")))
            try:
                reading = fn() if fn else None
            except Exception:  # noqa: BLE001 - a broken source leaves the mission unrated, never guessed
                log.debug("missions: %s failed", m.get("metric"), exc_info=True)
                reading = None
        # The user's own target wins; otherwise the data's (the list length); otherwise Basil's
        target = m.get("target") if m.get("target_by") not in (None, "data", "basil") else None
        if target is None and reading and reading.get("target") is not None:
            target = reading["target"]
        if target is None:
            target = m.get("target")
        deadline = date.fromisoformat(m["deadline"]) if m.get("deadline") else None
        out.update({"value": None, "target": target, "progress": None, "time_used": None, "status": "unknown",
                    "days_left": (deadline - today).days if deadline else None, "source": None, "detail": "",
                    "pace": None, "trend": [], "week_ago": None, "replay": False})
        if reading is None:
            out["line"] = f"{m['name']}: no real data yet."
        else:
            value = reading["value"]
            out.update({"value": value, "source": reading["source"], "detail": reading.get("detail", "")})
            if reading.get("lift_targets"):
                out["lift_targets"] = reading["lift_targets"]
            samples = self._record(str(m["id"]), float(value), today)
            out["trend"] = [v for d, v in samples if (today - d).days < TREND_DAYS]
            # the reading a week back (or up to two days older, if none was taken that day)
            out["week_ago"] = next((v for d, v in reversed(samples) if 7 <= (today - d).days <= 9), None)
            out["replay"] = len(samples) >= 2  # the card offers Replay once there is a history to scrub
            if m.get("kind") == "rate":
                if target and reading.get("month") is not None:
                    avg = round(float(reading["month"]) / 4, 1)
                    out["pace"] = {"per_week": avg, "basis_days": 28,
                                   "line": f"averaging {avg:g} {m['unit']} over the last 4 weeks; the target is {target:g}"}
            elif target:
                out["pace"] = project(since_recount(samples), float(value), float(target), deadline, today, str(m["unit"]))
            if not target:
                out["line"] = f"{m['name']}: {value:g} {m['unit']}; no target yet."
            elif m.get("kind") == "rate":
                out["status"] = judge_rate(float(value), float(target))
                out["progress"] = round(min(1.0, float(value) / float(target)), 3)
                out["line"] = f"{m['name']}: {value:g} of {target:g} {m['unit']}, {LABEL[out['status']]}."
            else:
                start = date.fromisoformat(m.get("start") or today.isoformat())
                if deadline is None:
                    out["status"] = "done" if value >= target and not reading.get("open") else "unknown"
                else:
                    out["status"], out["time_used"] = judge_total(float(value), float(target), start, deadline, today)
                if reading.get("overdue") and out["status"] == "on_track":
                    out["status"] = "behind"  # nothing late is allowed to pass as on track
                heading = (out["pace"] or {}).get("projected")
                if (out["status"] == "on_track" and heading is not None and heading < target
                        and out["pace"]["basis_days"] >= STEADY_DAYS):
                    out["status"] = "behind"  # early by the calendar, but this pace lands short
                out["progress"] = round(min(1.0, float(value) / float(target)), 3)
                left = f", {out['days_left']} days left" if out["days_left"] is not None and out["days_left"] >= 0 else ""
                out["line"] = f"{m['name']}: {value:g} of {target:g} {m['unit']}{left}, {LABEL[out['status']]}."
        if m.get("state") == "done":
            out["status"] = "done"
        if out.get("lift_targets"):  # the spoken line carries the lift targets too
            out["line"] = f"{out['line'].rstrip('.')}. " + "; ".join(t["text"] for t in out["lift_targets"][:3]) + "."
        out["status_label"] = LABEL[out["status"]]
        out["proposed"] = m.get("state") == "proposed"
        out["next_move"] = next_move(out, today, self._move_facts(m, reading))
        out["blockers"] = blockers(out, reading)
        return out

    def _move_facts(self, m: dict[str, Any], reading: dict[str, Any] | None) -> dict[str, Any]:
        """The few extra facts the next-move picker uses beyond the status row (overdue items, the CRM's funnel)."""
        facts: dict[str, Any] = {"overdue": (reading or {}).get("overdue") or 0}
        for k in ("va_next_appt", "va_next_task", "va_late", "va_evidence"):
            if (reading or {}).get(k):
                facts[k] = reading[k]  # type: ignore[index]
        steps = plan_steps(m)
        if steps:
            facts["steps"] = steps
        if m.get("kind") == "rate":
            try:
                block = self.free_block()
            except Exception:  # noqa: BLE001 - a bad event row never breaks the board
                log.debug("missions: free block failed", exc_info=True)
                block = None
            if block:
                facts["free"] = block
        if m.get("metric") == "paying_clients" and self.crm is not None:
            try:
                counts = self.crm.board()["counts"]
                facts.update({"trial": counts.get("trial", 0), "lead": counts.get("lead", 0)})
            except Exception:  # noqa: BLE001 - no funnel, no funnel move
                log.debug("missions: crm counts failed", exc_info=True)
        return facts

    def at_pace(self, times: float) -> dict[str, Any]:
        """Every mission's projection if its recent real pace ran ``times`` as fast (1.5 = half again as much).
        An assumption, said as one; a mission with no fitted pace is listed with why, never given a made-up date."""
        if not 0 <= times <= 5:  # also false for NaN
            raise ValueError("times is between 0 and 5: 1 is today's pace, 1.5 is half again as much")
        today = self._today()
        out = []
        for row in self.board()["missions"]:
            pace = row.get("pace") or {}
            item = {"id": row["id"], "name": row["name"], "moved": False, "now": pace.get("line") or "",
                    "then": ""}
            if row["status"] == "done":
                item["then"] = "already done"
            elif row.get("kind") == "rate":
                item["then"] = "a weekly habit: not projected"
            elif not row.get("target") or row.get("value") is None:
                item["then"] = "no target or no data yet: nothing to project"
            elif not pace.get("per_day") or pace["per_day"] <= 0.001:
                item["then"] = "no measured pace yet, so more or less time changes no date"
            else:
                value, target = float(row["value"]), float(row["target"])
                samples = self._record(str(row["id"]), value, today)
                scaled = [(d, value + (v - value) * times) for d, v in samples]  # same readings, slope times `times`
                deadline = date.fromisoformat(row["deadline"]) if row.get("deadline") else None
                moved = project(scaled, value, target, deadline, today, str(row.get("unit") or ""))
                item.update({"moved": True, "reach": moved["reach"], "projected": moved["projected"],
                             "then": f"with none of that pace, it stays at {value:g} of {target:g}" if times == 0
                             else moved["line"].replace("at this pace", f"at {times:g}x that pace")})
            out.append(item)
        return {"times": times, "missions": out,
                "note": "An assumption, not a forecast: it supposes each mission's progress moves in step with the "
                        "time put in. Say it that way, and leave the choice to the user."}

    def answer(self, text: str) -> str | None:
        """"How's coaching going?" or "full report": the spoken answer from real data, no model call; None when
        the words aren't about missions (the model takes them as usual)."""
        req = voice_request(text)
        if req is None:
            return None
        kind, mid = req
        if kind == "all":
            return spoken_board(self.board())
        if kind == "next" and mid is None:
            return spoken_move(self.board()["missions"])
        m = self.get(str(mid))
        if m is None or m.get("state") not in ("proposed", "active"):
            return None  # the user dropped or finished it: let the model answer in context
        if kind == "next":
            return spoken_move([self.status(m)])
        return spoken_one(self.status(m))

    def board(self, include_inactive: bool = False) -> dict[str, Any]:
        missions = self._load()
        rows = [self.status(m) for m in missions
                if include_inactive or m.get("state") in ("proposed", "active")]
        if self.momentum is not None:
            try:
                self.momentum.add(rows, self._history(), missions)
            except Exception:  # noqa: BLE001 - the board goes on without arrows
                log.debug("missions: momentum failed", exc_info=True)
        order = {"at_risk": 0, "behind": 1, "on_track": 2, "unknown": 3, "done": 4}
        rows.sort(key=lambda r: (order[r["status"]], r["days_left"] if r["days_left"] is not None else 9999))
        counts = {s: sum(1 for r in rows if r["status"] == s) for s in STATUSES}
        proposed = sum(1 for r in rows if r["proposed"])
        rated = [r for r in rows if r["status"] != "unknown"]
        say = " ".join(r["line"] for r in rows) if rows else "No missions yet."
        return {"missions": rows, "counts": counts, "proposed": proposed, "rated": len(rated), "say": say,
                "today": self._today().isoformat()}


# ---------------------------------------------------------------------- by voice, offline
# words that name a mission when spoken. "house", "home" and "gym" are left out on purpose: "how's the house" is
# the house's status (locks, garage), not the move.
_VOICE_TOPICS = {L(k): L(v) for k, v in {
    "coaching": "coaching", "acme coaching": "coaching", "coaching launch": "coaching",
    "acme coaching launch": "coaching", "coaching business": "coaching", "business": "coaching", "launch": "coaching",
    "clients": "coaching",
    "move": "maple-ave", "move in": "maple-ave", "maple ave": "maple-ave", "maple avenue": "maple-ave",
    "home base": "maple-ave",
    "strength": "strength", "training": "strength", "lifting": "strength",
}.items()}
_FULL = {"full report", "mission report", "missions report", "mission status", "missions status", "missions",
         "my missions", "how are my missions", "how are my missions going", "how are the missions",
         "how are the missions going", "how are we doing on the missions", "status of my missions",
         "mission update", "missions update", "give me the full report", "give me a full report"}
_ASK = re.compile(
    r"^(?:how(?:'s| is| are)|hows|what's the status (?:of|on)|whats the status (?:of|on)|status (?:of|on)|"
    r"update on|where are we (?:on|with)|where am i (?:on|with)|how am i doing (?:on|with)|how are we doing (?:on|with))"
    r" (?:the |my |our )?(.+?)(?: going| doing| coming along| looking)?$")
_NEXT = re.compile(r"^(?:what(?:'s| is|s) )?(?:(?:the |my )?next (?:best )?(?:move|step)|next) (?:for|on|with) "
                   r"(?:the |my |our )?(.+)$")
_TOP = {"what's my next best move", "whats my next best move", "what is my next best move", "next best move",
        "which mission needs me most", "which mission needs me", "what mission needs me most",
        "which mission needs attention"}
SPOKEN_WORDS = 80  # about 30 seconds at Basil's speaking pace


def _norm(text: str) -> str:
    t = re.sub(r"[^a-z' ]+", " ", (text or "").lower().replace("-", " "))
    t = re.sub(r"\s+", " ", t).strip()
    return re.sub(r"^(?:hey |ok |okay )?basil ", "", t).strip()


def voice_request(text: str) -> tuple[str, str | None] | None:
    """("all", None) for a full report, ("one", mission id) for one mission, ("next", mission id or None for
    whichever needs him most) for its next move, or None when it isn't about missions."""
    t = _norm(text)
    if t in _FULL:
        return "all", None
    if t in _TOP:
        return "next", None
    m = _NEXT.match(t)
    if m:
        mid = _VOICE_TOPICS.get(m.group(1).strip())
        return ("next", mid) if mid else None
    m = _ASK.match(t)
    if not m:
        return None
    topic = m.group(1).strip()
    mid = _VOICE_TOPICS.get(topic)
    return ("one", mid) if mid else None


def _sentence(text: str) -> str:
    text = text.strip()
    if not text:
        return ""
    text = text[0].upper() + text[1:]
    return text if text.endswith((".", "!", "?")) else text + "."


def spoken_one(row: dict[str, Any]) -> str:
    """One mission, numbers first: the status line, then the pace, then whether it's still Basil's proposal."""
    parts = [row["line"]]
    pace = row.get("pace") or {}
    if pace.get("line"):
        parts.append(_sentence(pace["line"]))
    mv = row.get("next_move")
    if mv and not (row.get("proposed") and mv["move"].startswith("Confirm or edit")):
        parts.append(f"Next move: {mv['move'][:1].lower()}{mv['move'][1:]}.")
    if row.get("proposed"):
        parts.append("It's still my proposal until you confirm it.")
    return " ".join(parts)


def spoken_move(rows: list[dict[str, Any]]) -> str:
    """The next move of the first mission (they arrive worst first) that has more to do than be confirmed."""
    rows = [r for r in rows if r.get("next_move") and r["status"] != "done"]
    if not rows:
        return "No mission has a next move today."
    row = next((r for r in rows if not r["next_move"]["move"].startswith("Confirm or edit")), rows[0])
    mv = row["next_move"]
    said = f"{row['name']}: {_sentence(mv['move'])} {_sentence(mv.get('why', ''))}".strip()
    return f"{said} It's still my proposal until you confirm it." if row.get("proposed") and not mv["move"].startswith("Confirm or edit") else said


def spoken_board(board: dict[str, Any], limit: int = SPOKEN_WORDS) -> str:
    """Every mission in about 30 seconds: the tally first, then the missions worst first. The pace is said for
    the ones behind or at risk, where it matters; sentences that would run past the limit are left off."""
    rows = board["missions"]
    if not rows:
        return "No missions yet."
    c = board["counts"]
    bits = [f"{c[s]} {LABEL[s]}" for s in ("at_risk", "behind", "on_track", "done", "unknown") if c.get(s)]
    n = len(rows)
    head = f"{n} mission{'s' if n != 1 else ''}: {', '.join(bits)}."
    p = board.get("proposed") or 0
    tail = "" if not p else ("All of them still wait for your yes." if p == n and n > 1 else
                             f"{p} still wait for your yes." if p > 1 else "One still waits for your yes.")
    limit -= len(tail.split())  # the tail is kept: it's the one thing only the user can change
    out, words = [head], len(head.split())
    for r in rows:
        line = r["line"]
        p_ = r.get("pace") or {}
        # only a real forecast earns words here; "too early to project" waits for the one-mission answer
        pace = p_.get("line") if p_.get("per_day") is not None or p_.get("per_week") is not None else None
        if pace and r["status"] in ("at_risk", "behind"):
            line = f"{line} {_sentence(pace)}"
        w = len(line.split())
        if words + w > limit:
            if words + len(r["line"].split()) > limit:
                break
            line, w = r["line"], len(r["line"].split())
        out.append(line)
        words += w
    if tail:
        out.append(tail)
    return " ".join(out)


def register_mission_tools(registry: Any, missions: Missions) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    async def show(a: dict[str, Any], c: Any) -> Any:
        await missions.refresh_calendar()
        which = str(a.get("mission") or "").strip()
        if which:
            m = missions.find(which)
            if m is None:
                return {"error": f"no mission matches '{which}'",
                        "missions": [x["name"] for x in missions.board()["missions"]]}
            return {**missions.status(m), "note": "Numbers first, one or two lines. Status comes from the data. "
                    "If pace.line is set, say it as given (it's fitted from real daily readings); never "
                    "make up a forecast when it says it's too early. next_move is the one action picked in code "
                    "from the data, with its reason: offer it as given, don't swap in your own."}
        out = missions.board()
        out["note"] = ("Numbers first. A mission with no data says so; never invent a status. Proposed missions "
                       "wait for the user to confirm or edit them. Each mission's next_move is picked in code from "
                       "its data; offer it as given.")
        return out

    async def update(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "") not in PERSON_SOURCES:
            return {"error": "The user confirms and edits his own missions"}
        m = missions.find(str(a.get("mission") or ""))
        if m is None:
            return {"error": "no such mission"}
        fields = {k: a[k] for k in EDITABLE if k in a}
        try:
            if a.get("confirm"):
                fields.setdefault("state", "active")
            if "value" in a:
                out = missions.log_value(m["id"], float(a["value"]))
                if not fields:
                    return out
            out = missions.update(m["id"], fields) if fields else missions.status(m)
        except (ValueError, TypeError, KeyError) as exc:
            return {"error": str(exc)}
        return out

    registry.register(Tool(
        "missions",
        L("The user's missions (Acme Coaching, Maple Ave as home base, strength, and any he ")+
        "adds): each one's outcome, metric against target, deadline and status (on track, behind, at risk) "
        "computed from real data. Pass a mission name for just that one.",
        obj_schema({"mission": {"type": "string", "description": "a name or word, e.g. 'coaching'"}}),
        show, category="cos"))
    registry.register(Tool(
        "mission_update",
        "Confirm or edit one of the user's missions when he says so: confirm a proposed one, set its target, deadline, "
        "outcome or why, pause or finish it, or log the value of a hand-logged mission.",
        obj_schema({"mission": {"type": "string"}, "confirm": {"type": "boolean"},
                    "target": {"type": "number"}, "deadline": {"type": "string", "description": "YYYY-MM-DD"},
                    "outcome": {"type": "string"}, "why": {"type": "string"}, "name": {"type": "string"},
                    "state": {"type": "string", "enum": list(STATES)}, "value": {"type": "number"}},
                   ["mission"]), update, category="cos", skill_callable=False))
