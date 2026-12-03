"""Missions compete for hours (BACKLOG §23): when two missions want the same hours this week, the trade-off.

Demand is what "plan my week" set aside per mission that hasn't been done yet (planned minus the hours "where did
my hours go?" already credited). Supply is the free waking time left this week on the real calendar, plus the
"Hold: …" events the user already accepted (those are the missions' own hours). When what's owed is more than what's
left, the two missions owed the most compete: Basil lays out, in hours and outcomes, what each choice means and
asks which wins. The user's answer is kept for the week (and logged as a decision); Basil never moves or declines a
hold himself.

Plain code, no model call. A demo calendar is never read, so made-up events never pass as the user's free time.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any

from .weekend import WAKING, free_blocks

log = logging.getLogger(__name__)

KEY = "hourtrade:"  # + the week's Monday: {"winner": id, "over": id, "at": iso}
CAL_TIMEOUT_S = 8.0
_HOLD = re.compile(r"^\s*hold:", re.I)

_ASK = re.compile(r"^(?:basil[, ]+)?(?:(?:do|will) my missions fit(?: this week)?|missions? (?:compete|competing|"
                  r"trade-?off|clash)(?: for hours)?(?: this week)?|which mission wins(?: this week)?|"
                  r"(?:hours|time) trade-?off(?: this week)?|what's competing for my (?:hours|time)(?: this week)?)\??$")
_PICK = re.compile(r"^(?:basil[, ]+)?(?:let |make )?(?:the )?(.+?) wins?(?: (?:the hours|this week))*\.?$")


def _mins(n: int) -> str:
    h, m = divmod(int(n), 60)
    if not h:
        return f"{m} min"
    return f"{h} h" if not m else f"{h} h {m:02d}"


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _naive(d: datetime) -> datetime:
    return d.astimezone().replace(tzinfo=None) if d.tzinfo else d


def free_left(now: datetime, events: list[dict[str, Any]]) -> tuple[int, int]:
    """(free waking minutes from now to Sunday night, minutes of upcoming accepted "Hold:" events)."""
    tz = now.tzinfo
    monday = _monday(now.date())
    free = held = 0
    for i in range((monday + timedelta(days=6) - now.date()).days + 1):
        d = now.date() + timedelta(days=i)
        for s, f in free_blocks(d, events, tz, WAKING, not_before=now if i == 0 else None):  # a hold is busy
            free += int((f - s).total_seconds() // 60)
    for e in events:
        if not _HOLD.match(str(e.get("title") or "")) or e.get("all_day"):
            continue
        try:
            s = datetime.fromisoformat(str(e.get("start")).replace("Z", "+00:00"))
            f = datetime.fromisoformat(str(e.get("end")).replace("Z", "+00:00"))
        except ValueError:
            continue
        s, f, n = _naive(s), _naive(f), _naive(now)
        s = max(s, n)
        if f > s:
            held += int((f - s).total_seconds() // 60)
    return free, held


def split(free: int, first: dict[str, Any], second: dict[str, Any]) -> dict[str, int]:
    """If ``first`` wins: it gets what it's owed (up to all of the free time), ``second`` gets what's left."""
    a = min(first["owed_min"], free)
    b = min(second["owed_min"], max(0, free - a))
    return {first["id"]: a, second["id"]: b}


class HourTrade:
    def __init__(self, db: Any, clock: Any, missions: Any, week_fn: Any, google: Any = None,
                 decisions: Any = None) -> None:
        self.db, self.clock, self.missions = db, clock, missions
        self.week_fn, self.google, self.decisions = week_fn, google, decisions

    # ------------------------------------------------------------------ inputs
    async def _events(self, start: datetime, end: datetime) -> list[dict[str, Any]] | None:
        g = self.google
        if g is None or getattr(g, "name", "") == "fixture":
            return None
        try:
            return list(await asyncio.wait_for(g.events(start, end), CAL_TIMEOUT_S) or [])
        except Exception:  # noqa: BLE001 - no calendar, no trade-off: never guess free time
            log.debug("hourtrade: calendar read failed", exc_info=True)
            return None

    def _status(self) -> dict[str, dict[str, Any]]:
        try:
            return {str(r.get("id")): r for r in self.missions.board().get("missions", [])}
        except Exception:  # noqa: BLE001
            log.debug("hourtrade: board failed", exc_info=True)
            return {}

    def _choice(self, monday: date) -> dict[str, Any] | None:
        if self.db is None:
            return None
        raw = self.db.get_setting(KEY + monday.isoformat())
        try:
            return json.loads(raw) if raw else None
        except ValueError:
            return None

    # ------------------------------------------------------------------ the report
    async def report(self) -> dict[str, Any]:
        now = self.clock.now()
        monday = _monday(now.date())
        week = await self.week_fn()
        status = self._status()
        rows = []
        for r in week.get("missions", []):
            planned = int(r.get("planned_min") or 0)
            if not planned:
                continue
            owed = max(0, planned - int(r.get("minutes") or 0))
            st = status.get(str(r["id"]), {})
            rows.append({"id": str(r["id"]), "name": r.get("name", ""), "planned_min": planned,
                         "done_min": int(r.get("minutes") or 0), "owed_min": owed,
                         "outcome": st.get("outcome") or "", "status": st.get("status") or "unknown",
                         "status_label": st.get("status_label") or "", "days_left": st.get("days_left"),
                         "next_move": (st.get("next_move") or {}).get("text", "") if isinstance(st.get("next_move"), dict)
                         else str(st.get("next_move") or "")})
        rows.sort(key=lambda r: -r["owed_min"])
        owed = sum(r["owed_min"] for r in rows)
        out: dict[str, Any] = {"week_of": monday.isoformat(), "missions": rows, "owed_min": owed,
                               "free_min": None, "held_min": 0, "calendar": False, "conflict": False,
                               "contenders": [], "options": [], "choice": self._choice(monday)}
        if not rows:
            out["say"] = "No mission hours planned this week, so nothing is competing. \"Plan my week\" sets them aside."
            return out
        tz = now.tzinfo
        end = datetime.combine(monday + timedelta(days=7), datetime.min.time(), tzinfo=tz)
        events = await self._events(now, end)
        if events is None:
            out["say"] = ("I couldn't read your real calendar, so I can't tell whether the missions fit; "
                          f"they still want {_mins(owed)} this week.")
            return out
        free, held = free_left(now, events)
        supply = free + held
        out.update({"calendar": True, "free_min": free, "held_min": held})
        competing = [r for r in rows if r["owed_min"]]
        if owed <= supply or len(competing) < 2:
            out["say"] = (f"The missions fit: they want {_mins(owed)} more this week and you have {_mins(supply)} "
                          "free or held." if owed else "Every mission hour planned this week is done.")
            return out
        a, b = competing[0], competing[1]
        out["conflict"] = True
        out["shortfall_min"] = owed - supply
        out["contenders"] = [a["id"], b["id"]]
        for win, lose in ((a, b), (b, a)):
            got = split(supply, win, lose)
            out["options"].append({"winner": win["id"], "winner_name": win["name"], "loser": lose["id"],
                                   "loser_name": lose["name"], "winner_min": got[win["id"]],
                                   "loser_min": got[lose["id"]],
                                   "line": self._option_line(win, lose, got)})
        out["say"] = self._say(out, a, b, supply)
        return out

    @staticmethod
    def _stake(r: dict[str, Any]) -> str:
        bits = []
        if r.get("status_label"):
            bits.append(r["status_label"])
        if isinstance(r.get("days_left"), int) and r["days_left"] >= 0:
            bits.append(f"{r['days_left']} day{'s' if r['days_left'] != 1 else ''} to its deadline")
        return ", ".join(bits)

    @staticmethod
    def _option_line(win: dict[str, Any], lose: dict[str, Any], got: dict[str, int]) -> str:
        short = lose["owed_min"] - got[lose["id"]]
        tail = f"; {lose['name']} gets {_mins(got[lose['id']])}, {_mins(short)} short" if short else ""
        return f"{win['name']} wins: it gets its {_mins(got[win['id']])}{tail}."

    def _say(self, out: dict[str, Any], a: dict[str, Any], b: dict[str, Any], supply: int) -> str:
        head = (f"Two missions want the same hours: they're owed {_mins(out['owed_min'])} this week and you have "
                f"{_mins(supply)} free or held, {_mins(out['shortfall_min'])} short.")
        parts = []
        for r in (a, b):
            stake = self._stake(r)
            outcome = f" ({r['outcome']})" if r.get("outcome") else ""
            parts.append(f"{r['name']}{outcome} is owed {_mins(r['owed_min'])}" + (f", {stake}" if stake else ""))
        body = " ".join(o["line"] for o in out["options"])
        choice = out.get("choice")
        if choice and choice.get("winner") in (a["id"], b["id"]):
            name = a["name"] if choice["winner"] == a["id"] else b["name"]
            return f"{head} {'; '.join(parts)}. You picked {name} this week."
        return f"{head} {'; '.join(parts)}. {body} Which wins this week: {a['name']} or {b['name']}?"

    # ------------------------------------------------------------------ The user's answer
    async def choose(self, mission: str) -> dict[str, Any]:
        rep = await self.report()
        if not rep["conflict"]:
            raise ValueError("nothing is competing for hours this week")
        hit = self.missions.find(mission) if hasattr(self.missions, "find") else None
        wid = str(hit["id"]) if hit else str(mission)
        if wid not in rep["contenders"]:
            names = " or ".join(r["name"] for r in rep["missions"] if r["id"] in rep["contenders"])
            raise ValueError(f"this week it's {names}")
        lid = next(c for c in rep["contenders"] if c != wid)
        opt = next(o for o in rep["options"] if o["winner"] == wid)
        choice = {"winner": wid, "over": lid, "at": self.clock.now().isoformat(timespec="minutes")}
        if self.db is not None:
            self.db.set_setting(KEY + rep["week_of"], json.dumps(choice))
        if self.decisions is not None:
            try:
                self.decisions.add(f"{opt['winner_name']} wins the hours this week over {opt['loser_name']}",
                                   why=opt["line"], topic="missions")
            except Exception:  # noqa: BLE001 - the choice still stands without the log line
                log.debug("hourtrade: decision log failed", exc_info=True)
        return {"choice": choice, "say": f"Got it: {opt['line']} I'll put it first when I plan around your hours."}

    async def answer(self, text: str) -> str | None:
        t = re.sub(r"\s+", " ", str(text or "").strip().lower().rstrip("!?."))
        if _ASK.match(t + "?") or _ASK.match(t):
            return (await self.report())["say"]
        m = _PICK.match(t)
        if not m or not hasattr(self.missions, "find") or self.missions.find(m.group(1)) is None:
            return None
        try:
            return (await self.choose(m.group(1)))["say"]
        except ValueError:
            return None  # not a live trade-off: let the rest of Basil hear it


def register_hourtrade_tools(registry: Any, trade: HourTrade) -> None:
    from ..skills.registry import Tool, obj_schema

    async def show(a: dict[str, Any], c: Any) -> Any:
        return await trade.report()

    async def pick(a: dict[str, Any], c: Any) -> Any:
        try:
            return await trade.choose(str(a.get("mission") or ""))
        except ValueError as exc:
            return {"error": str(exc)}

    registry.register(Tool(
        "mission_hour_tradeoff", "Whether the user's missions fit this week: hours each is still owed from the week plan "
                                 "against free time left on the real calendar, and when two compete, what each choice "
                                 "means in hours and outcomes.", obj_schema({}), show, category="info", timeout_s=15))
    registry.register(Tool(
        "pick_mission_for_hours", "Record which mission wins this week's competing hours, only after the user says so. "
                                  "mission: its name or id.",
        obj_schema({"mission": {"type": "string"}}, required=["mission"]), pick, category="general", timeout_s=15))
