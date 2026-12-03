"""KPIs for the user and for Basil: one scorecard from real data, each with a target and a status.

Three groups:
* The user's: sleep, training days, habits, the school board signatures, Acme Coaching clients,
  coursework, promises he owes, the move-and-launch list.
* Basil's own: answer time, spend against the daily cap, errors, the nudges the user acts on, what's waiting
  on the user, and the overnight self-check.
* The staff's: jobs done and how many finished, what they cost, Basil's approvals, and how often
  Cayenne's spice lands.

Each KPI says how it's measured, its target and whether it's on track ("good"), worth a look ("watch")
or off track ("off"). A KPI with no real data yet says so and has no status: the simulator's sample
rows never count. The user can set his own targets ("my training goal is 4 days a week"); a day's values
are kept in kpi_history for the trend lines.
"""
from __future__ import annotations

import asyncio
import json
import logging
import statistics
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from ..brand import assistant

log = logging.getLogger(__name__)

DEMO = ("demo", "simulator", "sim")
NOT_PEOPLE = ("autonomous", "briefing", "scheduler", "skill", "scout", "review", "hold")
GROUPS = {"owner": "You", "basil": "The assistant", "staff": "Basil's staff"}
# what the user can set, with sane bounds and a default
TARGETS: dict[str, tuple[float, float, float, str]] = {
    "sleep": (4.0, 10.0, 7.0, "hours a night"),
    "training": (1, 7, 0, "days a week"),  # 0: his own 4-week average
    "habits": (10, 100, 80, "% of check-offs"),
    "answer_time": (1, 60, 5, "seconds"),
}
HISTORY_SCHEMA = """
CREATE TABLE IF NOT EXISTS kpi_history (
    day TEXT NOT NULL,
    key TEXT NOT NULL,
    value REAL NOT NULL,
    PRIMARY KEY (day, key)
);
"""


def grade(value: float | None, good: float, watch: float, better: str = "up") -> str:
    if value is None:
        return "none"
    if better == "up":
        return "good" if value >= good else "watch" if value >= watch else "off"
    return "good" if value <= good else "watch" if value <= watch else "off"


def _fmt(n: float, digits: int = 1) -> str:
    return f"{n:.{digits}f}".rstrip("0").rstrip(".") if isinstance(n, float) else str(n)


def kpi(key: str, group: str, label: str, value: float | None, display: str, *, status: str = "none",
        target: float | None = None, target_text: str = "", better: str = "up", note: str = "",
        delta: float | None = None, delta_text: str = "", kind: str = "tile", progress: float | None = None,
        source: str = "real") -> dict[str, Any]:
    return {"key": key, "group": group, "label": label, "value": value, "display": display, "status": status,
            "target": target, "target_text": target_text, "better": better, "note": note, "delta": delta,
            "delta_text": delta_text, "kind": kind,
            "progress": None if progress is None else max(0.0, min(1.0, progress)), "source": source}


class KPIs:
    skip: tuple[str, ...] = ()  # tiles a new install does not show

    def __init__(self, db: Any, clock: Any, *, health: Any = None, habits: Any = None, candidacy: Any = None,
                 crm: Any = None, coursework: Any = None, loops: Any = None, fresh: Any = None, tasks: Any = None,
                 usage: Any = None, budget: Callable[[], float] = lambda: 0.0, selfcheck: Any = None,
                 log_path: Path | None = None) -> None:
        self.db = db
        self.clock = clock
        self.health, self.habits, self.candidacy, self.crm = health, habits, candidacy, crm
        self.coursework, self.loops, self.fresh, self.tasks = coursework, loops, fresh, tasks
        self.usage, self.budget, self.selfcheck, self.log_path = usage, budget, selfcheck, log_path
        db.conn.executescript(HISTORY_SCHEMA)

    # ------------------------------------------------------------------ targets
    def target(self, key: str) -> float:
        lo, hi, default, _ = TARGETS[key]
        try:
            value = float(self.db.get_setting(f"kpi.target.{key}", "") or default)
        except ValueError:
            value = default
        return max(lo, min(hi, value)) if value else value

    def set_target(self, key: str, value: float | None) -> dict[str, Any]:
        if key not in TARGETS:
            raise ValueError(f"targets can be set for {', '.join(TARGETS)}")
        lo, hi, default, unit = TARGETS[key]
        if value is None:
            self.db.set_setting(f"kpi.target.{key}", "")
            return {"key": key, "target": default, "unit": unit, "reset": True}
        value = float(value)
        if not lo <= value <= hi:
            raise ValueError(f"a {key} target is between {_fmt(float(lo))} and {_fmt(float(hi))} {unit}")
        self.db.set_setting(f"kpi.target.{key}", str(value))
        return {"key": key, "target": value, "unit": unit}

    # ------------------------------------------------------------------ windows
    def _today(self) -> date:
        return self.clock.now().date()

    def _ts(self, day: date) -> float:
        tz = self.clock.now().tzinfo
        return datetime(day.year, day.month, day.day, tzinfo=tz).timestamp()

    # ------------------------------------------------------------------ The user
    def sleep(self) -> dict[str, Any] | None:
        today = self._today()
        rows = self.db.query("SELECT date, sleep_hours, source FROM health_daily WHERE date>=? AND date<=? "
                             "AND sleep_hours IS NOT NULL", ((today - timedelta(days=13)).isoformat(), today.isoformat()))
        if not rows:
            return kpi("sleep", "owner", "Sleep", None, "—", note="No sleep data yet: sync Garmin.", source="none")
        real = [r for r in rows if (r["source"] or "") not in DEMO]
        if not real:
            return kpi("sleep", "owner", "Sleep", None, "sample", source="demo",
                       note="Only the simulator's sample nights so far, not yours.")
        cut = (today - timedelta(days=6)).isoformat()
        week = [r["sleep_hours"] for r in real if r["date"] >= cut]
        before = [r["sleep_hours"] for r in real if r["date"] < cut]
        if not week:
            return kpi("sleep", "owner", "Sleep", None, "—", note="No nights from the watch this week.", source="none")
        avg = round(sum(week) / len(week), 1)
        target = self.target("sleep")
        delta = round(avg - sum(before) / len(before), 1) if before else None
        return kpi("sleep", "owner", "Sleep", avg, f"{_fmt(avg)} h", status=grade(avg, target, target - 1.0),
                   target=target, target_text=f"{_fmt(target)} h a night", note=f"Average of {len(week)} nights",
                   delta=delta, delta_text=f"{delta:+.1f} h vs the week before" if delta is not None else "")

    def _training_days(self, first: date, last: date) -> set[str]:
        a, b = first.isoformat(), last.isoformat()
        days = {r["date"] for r in self.db.query(
            "SELECT DISTINCT date FROM workouts WHERE date>=? AND date<=? AND COALESCE(source,'') NOT IN (?,?,?)",
            (a, b, *DEMO))}
        try:
            days |= {r["day"] for r in self.db.query("SELECT DISTINCT day FROM lift_sets WHERE day>=? AND day<=?", (a, b))}
        except Exception:  # noqa: BLE001 - no lift log yet
            pass
        return days

    def training(self) -> dict[str, Any] | None:
        today = self._today()
        week = len(self._training_days(today - timedelta(days=6), today))
        before = len(self._training_days(today - timedelta(days=13), today - timedelta(days=7)))
        month = len(self._training_days(today - timedelta(days=34), today - timedelta(days=7)))
        if not (week or before or month):
            return kpi("training", "owner", "Training", None, "—", source="none",
                       note="No workouts or logged sets yet.")
        usual = round(month / 4) if month else 0
        target = self.target("training") or max(2, usual)
        how = "your target" if self.target("training") else "your usual"
        return kpi("training", "owner", "Training", week, f"{week} day{'' if week == 1 else 's'}",
                   status=grade(week, target, target - 1),
                   target=target, target_text=f"{int(target)} days a week ({how})",
                   note="Days with a workout or logged sets, last 7 days", delta=float(week - before),
                   delta_text=f"{week - before:+d} vs the week before")

    def habits_kpi(self) -> dict[str, Any] | None:
        if self.habits is None:
            return None
        listed = self.habits.list(include_private=True)
        if not listed:
            return None
        today = self._today()
        window = {(today - timedelta(days=i)).isoformat() for i in range(7)}
        before = {(today - timedelta(days=i)).isoformat() for i in range(7, 14)}
        done = prev = 0
        for h in listed:
            days = self.habits.days(h["key"])
            done += len(days & window)
            prev += len(days & before)
        pct = round(100 * done / (7 * len(listed)))
        last = round(100 * prev / (7 * len(listed)))
        target = self.target("habits")
        return kpi("habits", "owner", "Habits", pct, f"{pct}%", status=grade(pct, target, target - 30),
                   target=target, target_text=f"{int(target)}% of check-offs",
                   note=f"{done} of {7 * len(listed)} check-offs across {len(listed)} habits, last 7 days",
                   delta=float(pct - last), delta_text=f"{pct - last:+d} pts vs the week before")

    def signatures(self) -> dict[str, Any] | None:
        if self.candidacy is None:
            return None
        kit = self.candidacy.kit()
        collected, target = kit["collected"], kit["target"]
        if not kit.get("show") and not collected:
            return None
        if target is None:
            return kpi("signatures", "owner", "Signatures", collected, str(collected), kind="meter", note=kit["status"])
        today = self._today()
        cut = (today - timedelta(days=6)).isoformat()
        pace7 = sum(int(s.get("count") or 0) for s in kit["sheets"] if s.get("date", "") >= cut) / 7
        need = kit["per_day"]
        if collected >= target or not need:
            status = "good"
        elif today.isoformat() < kit.get("collect_from", ""):
            status = "none"
        else:
            status = "good" if pace7 >= need else "watch" if pace7 >= 0.6 * need else "off"
        pace = f"; {_fmt(round(pace7, 1))} a day this week, {need} a day needed" if need else ""
        return kpi("signatures", "owner", "Signatures", collected, f"{collected} of {target}", status=status,
                   target=float(target), target_text=f"{target} by {kit['collect_by']}", kind="meter",
                   progress=collected / target if target else None, note=f"{kit['left']}{pace}")

    def clients(self) -> dict[str, Any] | None:
        if self.crm is None:
            return None
        board = self.crm.board()
        counts = board["counts"]
        if not sum(counts.values()):
            return kpi("clients", "owner", "Coaching clients", None, "—", source="none",
                       note="No one in the coaching CRM yet.")
        late = [d for d in board["due"] if d["late"] > 0]
        quiet = board["quiet"]
        status = "good" if not late and not quiet else "watch" if len(late) + len(quiet) <= 1 else "off"
        bits = [f"{counts.get('trial', 0)} in trial", f"{counts.get('lead', 0)} leads"]
        if late:
            bits.append(f"{len(late)} check-in{'s' if len(late) > 1 else ''} late")
        if quiet:
            bits.append(f"{len(quiet)} gone quiet")
        paying = counts.get("paying", 0)
        return kpi("clients", "owner", "Coaching clients", paying, f"{paying} paying", status=status,
                   target_text="every check-in on time", note=" · ".join(bits))

    async def coursework_kpi(self) -> dict[str, Any] | None:
        if self.coursework is None or not getattr(self.coursework, "enabled", False) or \
                getattr(self.coursework, "quiet", False):
            return None
        try:
            plan = await asyncio.wait_for(self.coursework.plan(14), timeout=4)
        except Exception:  # noqa: BLE001 - Brightspace slow or down: leave it off the card
            return None
        open_ = [i for i in plan["items"] if not i["done"]]
        crunch = [i for i in open_ if i["status"] == "crunch"]
        tight = [i for i in open_ if i["status"] in ("tight", "start today")]
        status = "off" if crunch else "watch" if tight else "good"
        return kpi("coursework", "owner", "Coursework", len(open_), f"{len(open_)} open", status=status,
                   better="down", target_text="nothing in a crunch",
                   note=plan["line"] or "Nothing due in the next two weeks")

    def promises(self) -> dict[str, Any] | None:
        if self.loops is None:
            return None
        today = self._today()
        owe = [x for x in self.loops.list("open") if x.get("direction") == "i_owe"]
        late = [x for x in self.loops.overdue(today) if x.get("direction") == "i_owe"]
        if not owe:
            return kpi("promises", "owner", "Promises you owe", 0, "0 late", status="good", better="down",
                       target_text="none late", note="Nothing you promised is open")
        return kpi("promises", "owner", "Promises you owe", len(late), f"{len(late)} late",
                   status=grade(len(late), 0, 2, "down"), better="down", target_text="none late",
                   note=f"{len(owe)} open: " + ", ".join(x["what"][:40] for x in (late or owe)[:2]))

    def move_and_launch(self) -> dict[str, Any] | None:
        if self.fresh is None or not getattr(self.fresh, "available", False):
            return None
        p = self.fresh.progress()
        total = p["total"] - p["skipped"]
        if total <= 0:
            return None
        return kpi("fresh_start", "owner", "Move and launch", p["done"], f"{p['done']} of {total}",
                   status=grade(p["overdue"], 0, 2, "down"), kind="meter", progress=p["done"] / total,
                   target_text="nothing past its date",
                   note=f"{p['overdue']} past date" if p["overdue"] else f"{p['open']} to go, nothing past its date")

    # ------------------------------------------------------------------ Basil
    def _answer_times(self, since: float, until: float) -> list[float]:
        rows = self.db.query("SELECT ts, session, role FROM episodes WHERE ts>=? AND ts<? ORDER BY ts, id",
                             (since - 600, until))
        asked: dict[str, float] = {}
        out: list[float] = []
        for r in rows:
            session = str(r["session"])
            if session.startswith(("zz-", "staff-")) or session in NOT_PEOPLE:
                continue
            if r["role"] == "user":
                asked[session] = float(r["ts"])
            elif r["role"] == "assistant" and session in asked:
                took = float(r["ts"]) - asked.pop(session)
                if 0 <= took < 600 and float(r["ts"]) >= since:
                    out.append(took)
        return out

    def answer_time(self) -> dict[str, Any]:
        today = self._today()
        end = self._ts(today + timedelta(days=1))
        week = self._answer_times(self._ts(today - timedelta(days=6)), end)
        before = self._answer_times(self._ts(today - timedelta(days=13)), self._ts(today - timedelta(days=6)))
        target = self.target("answer_time")
        if not week:
            return kpi("answer_time", "basil", "Answer time", None, "—", better="down", source="none",
                       target=target, target_text=f"under {_fmt(target)} s", note="No conversations this week.")
        med = round(statistics.median(week), 1)
        delta = round(med - statistics.median(before), 1) if before else None
        return kpi("answer_time", "basil", "Answer time", med, f"{_fmt(med)} s",
                   status=grade(med, target, target * 2, "down"), better="down", target=target,
                   target_text=f"under {_fmt(target)} s", note=f"Median of {len(week)} answers, last 7 days",
                   delta=delta, delta_text=f"{delta:+.1f} s vs the week before" if delta is not None else "")

    def spend(self) -> dict[str, Any] | None:
        if self.usage is None:
            return None
        s = self.usage.summary(7)
        today, week = float(s["today"]["cost"]), float(s["week_cost"])
        cap = float(self.budget() or 0)
        note = f"${week:.2f} over the last 7 days (an estimate from list prices)"
        if cap <= 0:
            return kpi("spend", "basil", "Spend today", today, f"${today:.2f}", better="down", note=note,
                       target_text="no daily cap set")
        return kpi("spend", "basil", "Spend today", today, f"${today:.2f} of ${cap:.0f}",
                   status=grade(today / cap, 0.7, 1.0, "down"), better="down", target=cap,
                   target_text=f"under ${cap:.0f} a day", kind="meter", progress=today / cap, note=note)

    def errors(self) -> dict[str, Any] | None:
        if self.log_path is None or not Path(self.log_path).is_file():
            return None
        path = Path(self.log_path)
        today = self._today().isoformat()
        n = 0
        # shortcut: reads the log and its rotated copies whole on each call; move off the loop past ~20 MB
        for part in path.parent.glob(path.name + "*"):
            with part.open(encoding="utf-8", errors="replace") as f:
                n += sum(1 for line in f if line.startswith(today) and " ERROR " in line[:60])
        return kpi("errors", "basil", "Errors today", n, str(n), status=grade(n, 0, 3, "down"), better="down",
                   target_text="none", note="From Basil's own log (Systems has the details)")

    def nudges(self) -> dict[str, Any] | None:
        since = self._ts(self._today() - timedelta(days=30))
        rows = self.db.query("SELECT outcome, COUNT(*) AS n FROM notice_feedback WHERE ts>=? GROUP BY outcome", (since,))
        counts = {r["outcome"]: r["n"] for r in rows}
        acted, total = counts.get("acted", 0), counts.get("acted", 0) + counts.get("dismissed", 0)
        if total < 5:
            return kpi("nudges", "basil", "Nudges you act on", None, "—", source="none", target_text="60% or more",
                       note=f"Too few answered nudges to tell yet ({total} in 30 days)")
        pct = round(100 * acted / total)
        return kpi("nudges", "basil", "Nudges you act on", pct, f"{pct}%", status=grade(pct, 60, 40),
                   target=60, target_text="60% or more", note=f"{acted} of {total} in the last 30 days")

    def waiting_on_you(self) -> dict[str, Any] | None:
        if self.tasks is None:
            return None
        waiting = self.tasks.counts().get("waiting_on_you", 0)
        since = self._ts(self._today() - timedelta(days=6))
        done = (self.db.one("SELECT COUNT(*) AS n FROM tasks WHERE state='done' AND done_at>=?", (since,)) or {}).get("n", 0)
        return kpi("waiting", "basil", "Waiting on you", waiting, str(waiting), status=grade(waiting, 2, 5, "down"),
                   better="down", target_text="2 or fewer",
                   note=f"{done} task{'' if done == 1 else 's'} closed in the last 7 days")

    def health_check(self) -> dict[str, Any] | None:
        report = self.selfcheck.last() if self.selfcheck is not None else None
        if not report:
            return None
        status = {"ok": "good", "warn": "watch", "bad": "off"}.get(report.get("status", ""), "none")
        return kpi("selfcheck", "basil", "Self-check", None, {"good": "OK", "watch": "Check", "off": "Problem"}.get(status, "—"),
                   status=status, target_text="all clear", note=str(report.get("summary", ""))[:140])

    # ------------------------------------------------------------------ the staff
    def staff(self) -> list[dict[str, Any]]:
        try:
            since = self._ts(self._today() - timedelta(days=6))
            rows = self.db.query("SELECT employee, kind, status, steps, cost_usd, response FROM staff_work "
                                 "WHERE started_at>=? AND status!='working'", (since,))
            spice_rows = self.db.query("SELECT response FROM staff_work WHERE kind='spice' AND status='done' "
                                       "AND started_at>=?", (self._ts(self._today() - timedelta(days=13)),))
        except Exception:  # noqa: BLE001 - no staff yet
            return []
        out = []
        done = sum(1 for r in rows if r["status"] == "done")
        failed = sum(1 for r in rows if r["status"] == "failed")
        if rows:
            rate = round(100 * done / (done + failed)) if done + failed else None
            out.append(kpi("staff_jobs", "staff", "Jobs done", done, str(done),
                           status=grade(rate, 90, 70) if done + failed >= 3 else "none", target_text="90% finished",
                           note=f"{rate}% finished, last 7 days" if rate is not None else "Last 7 days"))
            cost = sum(float(r["cost_usd"] or 0) for r in rows)
            out.append(kpi("staff_cost", "staff", "Staff cost", round(cost, 2), f"${cost:.2f}", better="down",
                           note=f"About ${cost / len(rows):.2f} a job, last 7 days"))
            verdicts = [s.get("verdict") for r in rows for s in json.loads(r["steps"] or "[]") if s.get("verdict")]
            if verdicts:
                yes = sum(1 for v in verdicts if v.get("approved"))
                out.append(kpi("approvals", "staff", "Basil's approvals", yes, f"{yes} OK · {len(verdicts) - yes} no",
                               note="Changes his staff asked for, last 7 days"))
        else:
            out.append(kpi("staff_jobs", "staff", "Jobs done", 0, "0", source="none",
                           note="No staff work in the last 7 days"))
        if spice_rows:
            took = sum(1 for r in spice_rows if r["response"] == "in")
            pct = round(100 * took / len(spice_rows))
            out.append(kpi("spice", "staff", "Spice you took", pct, f"{took} of {len(spice_rows)}",
                           status=grade(pct, 50, 25) if len(spice_rows) >= 3 else "none", target_text="half or more",
                           note="Cayenne's dares, last 14 days (she goes gentler after a run of passes)"))
        return out

    # ------------------------------------------------------------------ the scorecard
    async def scorecard(self) -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        sync: list[Callable[[], Any]] = [self.sleep, self.training, self.habits_kpi, self.signatures, self.clients,
                                         self.promises, self.move_and_launch]
        for fn in sync:
            items.append(self._safe(fn))
        items = [i for i in items if i and i["key"] not in self.skip]
        try:
            items.append(await self.coursework_kpi())
        except Exception:  # noqa: BLE001
            log.exception("coursework KPI failed")
        for fn in (self.answer_time, self.spend, self.errors, self.nudges, self.waiting_on_you, self.health_check):
            items.append(self._safe(fn))
        try:
            items.extend(self.staff())
        except Exception:  # noqa: BLE001
            log.exception("staff KPIs failed")
        items = [i for i in items if i]
        self._remember(items)
        groups = []
        for key, title in GROUPS.items():
            title = assistant() if key == "basil" else title
            mine = [i for i in items if i["group"] == key]
            if mine:
                groups.append({"key": key, "title": title, "kpis": mine, "line": self._line(mine)})
        trends = self._trends([i["key"] for i in items])
        for i in items:
            i["trend"] = trends.get(i["key"], [])
        return {"groups": groups, "as_of": self.clock.now().isoformat(timespec="minutes"),
                "say": " ".join(f"{g['title']}: {g['line']}" for g in groups)}

    def _safe(self, fn: Callable[[], Any]) -> dict[str, Any] | None:
        try:
            return fn()
        except Exception:  # noqa: BLE001 - one broken source never takes the card down
            log.exception("KPI %s failed", getattr(fn, "__name__", fn))
            return None

    @staticmethod
    def _line(items: list[dict[str, Any]]) -> str:
        rated = [i for i in items if i["status"] in ("good", "watch", "off")]
        if not rated:
            return "nothing to rate yet."
        good = sum(1 for i in rated if i["status"] == "good")
        off = [i["label"].lower() for i in rated if i["status"] == "off"]
        watch = [i["label"].lower() for i in rated if i["status"] == "watch"]
        line = f"{good} of {len(rated)} on track"
        if off:
            line += f"; off track: {', '.join(off)}"
        if watch:
            line += f"; worth a look: {', '.join(watch)}"
        return line + "."

    def _remember(self, items: list[dict[str, Any]]) -> None:
        day = self._today().isoformat()
        for i in items:
            if isinstance(i.get("value"), (int, float)) and i["source"] == "real":
                self.db.execute("INSERT INTO kpi_history(day, key, value) VALUES(?,?,?) ON CONFLICT(day, key) "
                                "DO UPDATE SET value=excluded.value", (day, i["key"], float(i["value"])))

    def _trends(self, keys: list[str], days: int = 14) -> dict[str, list[float]]:
        since = (self._today() - timedelta(days=days - 1)).isoformat()
        out: dict[str, list[float]] = {}
        for r in self.db.query("SELECT day, key, value FROM kpi_history WHERE day>=? ORDER BY day", (since,)):
            out.setdefault(r["key"], []).append(r["value"])
        return {k: v for k, v in out.items() if k in keys and len(v) >= 3}


def register_kpi_tools(registry: Any, kpis: KPIs) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    async def scorecard(a: dict[str, Any], c: Any) -> Any:
        card = await kpis.scorecard()
        group = a.get("group")
        groups = [g for g in card["groups"] if not group or g["key"] == group]
        return {"groups": [{"title": g["title"], "line": g["line"], "kpis": [
                    {k: i[k] for k in ("label", "display", "status", "target_text", "note", "delta_text", "source")}
                    for i in g["kpis"]]} for g in groups],
                "note": "Real numbers only; a 'demo' source is the simulator's sample data, never the user's. Lead with "
                        "what's off track and one concrete next move; skip the rest unless asked."}

    async def set_target(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "") not in PERSON_SOURCES:
            return {"error": "The user sets his own targets"}
        try:
            return kpis.set_target(a["key"], a.get("target"))
        except (ValueError, KeyError) as exc:
            return {"error": str(exc)}

    registry.register(Tool(
        "kpi_scorecard", "The scorecard: KPIs for the user (sleep, training, habits, signatures, clients, coursework, "
        "promises, the move and launch list), for you, Basil (answer time, spend, errors, nudges he acts on, what's "
        "waiting on him) and your staff (jobs done, cost, approvals, Cayenne's spice). Each has a target and a status. "
        "Use for 'how am I doing', 'my KPIs', 'how are you doing at your job'.",
        obj_schema({"group": {"type": "string", "enum": list(GROUPS)}}), scorecard, category="info"))
    registry.register(Tool(
        "kpi_set_target", "Set one of the user's own KPI targets when he says so ('my sleep goal is 7.5 hours', 'training "
        "4 days a week', 'answer me in under 4 seconds'). key: sleep (hours), training (days a week), habits "
        "(percent), answer_time (seconds); target null puts the default back.",
        obj_schema({"key": {"type": "string", "enum": list(TARGETS)}, "target": {"type": ["number", "null"]}}, ["key"]),
        set_target, category="info", skill_callable=False))
