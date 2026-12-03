"""Leading indicators (BACKLOG §23): for each mission, the inputs that predict its outcome, this week against last.

Outcomes (signatures filed, paying clients, the move done, strength) move slowly; the inputs that drive them show
progress days earlier. Each is counted from what Basil already logs, and the ones with no source yet are one-tap
logged here ("log a door knocked"):

* School board seat: voter conversations (cos/voter_talks.py) and signature outings (candidacy sheets).
* Acme Coaching: trials started (cos/trials.py) and coaching conversations (notes on the client CRM).
* Strength: sets logged and volume lifted (cos/lifts.py).
* Any mission: doors knocked, calls, outreach, or anything the user names, logged by hand.

"This week" is the last 7 days including today, against the 7 before, so Monday isn't always a zero. Facts only:
the numbers and the comparison, never a judgment. Plain code, read-only over other modules' tables.
"""
from __future__ import annotations

import asyncio
import json
import re
import sqlite3
import time
import time as _time
from datetime import date, datetime, time as dtime, timedelta
from typing import Any, Callable

from .network import MISSION_NAMES

SCHEMA = """
CREATE TABLE IF NOT EXISTS indicator_log(
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL,
    mission TEXT NOT NULL,
    name TEXT NOT NULL,
    n INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL
);
"""
# words the user uses for a hand-logged input -> (mission, the indicator's name)
MANUAL = {
    "door": ("school-board", "doors knocked"), "doors": ("school-board", "doors knocked"),
    "flyer": ("school-board", "flyers handed out"), "flyers": ("school-board", "flyers handed out"),
    "call": ("coaching", "outreach calls"), "calls": ("coaching", "outreach calls"),
    "dm": ("coaching", "outreach messages"), "dms": ("coaching", "outreach messages"),
    "outreach": ("coaching", "outreach messages"), "post": ("coaching", "posts"), "posts": ("coaching", "posts"),
    "box": ("maple-ave", "boxes packed"), "boxes": ("maple-ave", "boxes packed"),
}


def loggable(mission: str) -> list[str]:
    """The inputs a mission's "+1" taps log (each once, in MANUAL's order): what Basil can't count himself."""
    return list(dict.fromkeys(name for m, name in MANUAL.values() if m == mission))


def card_rows(indicators: list[dict[str, Any]], taps: list[str]) -> list[dict[str, Any]]:
    """The rows a mission card draws (HUD Missions): every input with a count in either week, then each "+1" input
    not logged yet, at zero, so the tap is there before the first one. Only hand-logged inputs get the tap: Basil
    counts the rest himself. Facts only: the count, and last week's beside it when it differs."""
    out = [{"name": i["name"], "n": f"{i['week']:,}", "label": singular(i["week"], i["name"]),
            "was": f"{i['last']:,} the week before" if i["last"] != i["week"] else "",
            "tap": i["source"] == "logged" and i["name"] in taps}
           for i in indicators if i["week"] or i["last"] or i["name"] in taps]
    out += [{"name": n, "n": "0", "label": n, "was": "", "tap": True} for n in taps
            if not any(r["name"] == n for r in out)]
    return out


def _rows(conn: Any, sql: str, args: tuple = ()) -> list[tuple]:
    try:
        return list(conn.execute(sql, args).fetchall())
    except sqlite3.Error:  # that module's table isn't there yet (fresh install, or the module is off)
        return []


def _count(conn: Any, sql: str, start: str, end: str) -> int:
    rows = _rows(conn, sql, (start, end))
    return int(rows[0][0] or 0) if rows else 0


MEETINGS = "meetings on the calendar"
CAL_TTL_S = 15 * 60
CAL_TIMEOUT_S = 4.0


def singular(n: int, name: str) -> str:
    """"1 signature outings" reads "1 signature outing": for a count of one, the first plural word goes singular."""
    if n != 1:
        return name
    words = name.split(" ")
    for i, w in enumerate(words):
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            words[i] = w[:-2] if re.search(r"(?:x|ch|sh)es$", w) else w[:-1]
            break
    return " ".join(words)


class Leading:
    def __init__(self, db: Any, clock: Any, google: Any = None, missions: Callable[[], list[dict[str, Any]]] | None = None
                 ) -> None:
        self.db, self.clock = db, clock
        # meetings per mission come from the real calendar (a demo calendar is never counted), filed with the
        # same words as "where did my hours go?" (cos/missionhours.classify)
        self.google, self.missions = google, missions
        self._meet: dict[str, Any] = {"at": 0.0, "day": None, "counts": None}
        db.conn.executescript(SCHEMA)

    def _today(self) -> date:
        return self.clock.now().date()

    async def refresh_meetings(self) -> bool:
        """Count the last 14 days' calendar events by mission into a 15-minute cache. True when the counts are
        from a real calendar."""
        g = self.google
        if g is None or getattr(g, "name", "") == "fixture" or self.missions is None:
            return False
        now = self.clock.now()
        if self._meet["day"] == now.date() and _time.monotonic() - self._meet["at"] < CAL_TTL_S:
            return self._meet["counts"] is not None
        from .missionhours import classify

        start = datetime.combine(now.date() - timedelta(days=13), dtime(0), tzinfo=now.tzinfo)
        try:
            events = list(await asyncio.wait_for(g.events(start, now), CAL_TIMEOUT_S) or [])
            active = self.missions()
        except Exception:  # noqa: BLE001 - no calendar right now: the other inputs still count
            return self._meet["counts"] is not None
        week0 = (now.date() - timedelta(days=6)).isoformat()
        counts: dict[str, dict[str, int]] = {}
        for e in events:
            mid = classify(str(e.get("title") or ""), active) if not e.get("all_day") else None
            day = str(e.get("start") or "")[:10]
            if mid in MISSION_NAMES and day:
                slot = counts.setdefault(mid, {"week": 0, "last": 0})
                slot["week" if day >= week0 else "last"] += 1
        self._meet = {"at": _time.monotonic(), "day": now.date(), "counts": counts}
        return True

    # ------------------------------------------------------------------ one-tap logging
    def log(self, mission: str, name: str, n: int = 1) -> dict[str, Any]:
        mission = (mission or "").strip()
        name = " ".join(str(name or "").split())[:60].lower()
        if mission not in MISSION_NAMES:
            raise ValueError(f"unknown mission (one of {', '.join(MISSION_NAMES)})")
        if not name:
            raise ValueError("name the input, e.g. doors knocked")
        if not 1 <= int(n) <= 500:
            raise ValueError("between 1 and 500 at a time")
        self.db.conn.execute("INSERT INTO indicator_log(day, mission, name, n, created_at) VALUES (?,?,?,?,?)",
                             (self._today().isoformat(), mission, name, int(n), time.time()))
        return self.view()

    def undo(self, mission: str, name: str) -> dict[str, Any]:
        """Take back the latest hand-logged tap of this input, only if it was logged today (a mis-tap, not history)."""
        name = " ".join(str(name or "").split())[:60].lower()
        rows = _rows(self.db.conn, "SELECT id FROM indicator_log WHERE mission = ? AND name = ? AND day = ? "
                                   "ORDER BY id DESC LIMIT 1", (mission, name, self._today().isoformat()))
        if not rows:
            raise ValueError("nothing logged for that today")
        self.db.conn.execute("DELETE FROM indicator_log WHERE id = ?", (rows[0][0],))
        return self.view()

    # ------------------------------------------------------------------ the counts
    def _counters(self) -> list[tuple[str, str, Callable[[str, str], int]]]:
        c = self.db.conn

        def sheets(start: str, end: str) -> int:
            try:
                data = json.loads(self.db.get_setting("candidacy.sheets", "[]") or "[]")
            except ValueError:
                return 0
            return sum(1 for s in data if isinstance(s, dict) and start <= str(s.get("date", ""))[:10] <= end)

        def convos(start: str, end: str) -> int:
            n = 0
            for (notes,) in _rows(c, "SELECT notes FROM clients"):
                try:
                    n += sum(1 for x in json.loads(notes or "[]")
                             if isinstance(x, dict) and start <= str(x.get("day", ""))[:10] <= end)
                except ValueError:
                    continue
            return n

        return [
            ("school-board", "voter conversations",
             lambda s, e: _count(c, "SELECT COUNT(*) FROM voter_talks WHERE day BETWEEN ? AND ?", s, e)),
            ("school-board", "signature outings", sheets),
            ("coaching", "trials started",
             lambda s, e: _count(c, "SELECT COUNT(*) FROM trial_leads WHERE start BETWEEN ? AND ?", s, e)),
            ("coaching", "coaching conversations", convos),
            ("strength", "sets logged",
             lambda s, e: _count(c, "SELECT COUNT(*) FROM lift_sets WHERE day BETWEEN ? AND ?", s, e)),
            ("strength", "pounds lifted",
             lambda s, e: int(_count(c, "SELECT COALESCE(SUM(weight * reps), 0) FROM lift_sets WHERE day BETWEEN ? "
                                        "AND ?", s, e))),
        ]

    def view(self) -> dict[str, Any]:
        today = self._today()
        week = ((today - timedelta(days=6)).isoformat(), today.isoformat())
        last = ((today - timedelta(days=13)).isoformat(), (today - timedelta(days=7)).isoformat())
        found: dict[str, list[dict[str, Any]]] = {m: [] for m in MISSION_NAMES}
        for mission, name, fn in self._counters():
            found[mission].append({"name": name, "week": fn(*week), "last": fn(*last), "source": "auto"})
        for mission, v in sorted((self._meet["counts"] or {}).items()):
            if self._meet["day"] == today and mission in found:
                found[mission].append({"name": MEETINGS, **v, "source": "calendar"})
        manual: dict[tuple[str, str], dict[str, int]] = {}
        for mission, name, day, n in _rows(self.db.conn, "SELECT mission, name, day, n FROM indicator_log "
                                                         "WHERE day BETWEEN ? AND ?", (last[0], week[1])):
            slot = manual.setdefault((mission, name), {"week": 0, "last": 0})
            slot["week" if day >= week[0] else "last"] += int(n)
        for (mission, name), v in sorted(manual.items()):
            if mission in found:
                found[mission].append({"name": name, **v, "source": "logged"})
        missions = [{"mission": m, "name": MISSION_NAMES[m], "indicators": found[m], "can_log": loggable(m),
                     "rows": card_rows(found[m], loggable(m))} for m in MISSION_NAMES]
        return {"since": week[0], "missions": missions, "line": line(missions)}

    # ------------------------------------------------------------------ voice
    _ASK = re.compile(r"^(?:(?:my |the )?leading indicators|how are my inputs(?: this week)?|inputs this week"
                      r"|what did i put in this week)\??$", re.I)
    _LOG = re.compile(r"^(?:log|logged|add) (?:a |an |one |(?P<n>\d{1,3}) )?(?P<what>[a-z]+)"
                      r"(?: knocked| handed out| made| sent| packed)?$", re.I)

    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        text = " ".join(str(t or "").split()).strip(" ,.!")
        if self._ASK.match(text):
            await self.refresh_meetings()
            return self.view()["line"], "leading_indicators"
        m = self._LOG.match(text)
        if m and person and m["what"].lower() in MANUAL:
            mission, name = MANUAL[m["what"].lower()]
            n = int(m["n"] or 1)
            row = next(i for g in self.log(mission, name, n)["missions"] if g["mission"] == mission
                       for i in g["indicators"] if i["name"] == name)
            return f"Logged. {row['week']} {singular(row['week'], name)} in the last 7 days.", "leading_log"
        return None


def line(missions: list[dict[str, Any]]) -> str:
    """One breath: each mission's inputs this week, with last week beside any that moved. Facts, no verdicts."""
    parts = []
    for g in missions:
        shown = [i for i in g["indicators"] if i["week"] or i["last"]]
        if not shown:
            continue
        bits = [f"{i['week']:,} {singular(i['week'], i['name'])}"
                + (f" (last week {i['last']:,})" if i["last"] != i["week"] else "")
                for i in shown]
        parts.append(f"{g['name']}: {', '.join(bits)}")
    if not parts:
        return "No inputs logged in the last two weeks yet. Say “log a door knocked” to start one."
    return "Last 7 days. " + ". ".join(parts) + "."


def register_leading_tools(registry: Any, leading: Leading) -> None:
    from ..skills.registry import Tool, obj_schema

    async def show(a: dict[str, Any], c: Any) -> Any:
        await leading.refresh_meetings()
        return leading.view()

    async def log(a: dict[str, Any], c: Any) -> Any:
        try:
            return leading.log(str(a.get("mission") or ""), str(a.get("name") or ""), int(a.get("n") or 1))
        except ValueError as exc:
            return {"error": str(exc)}

    registry.register(Tool(
        "leading_indicators", "Each mission's leading inputs (voter conversations, signature outings, trials, "
                              "coaching conversations, sets and volume, plus anything the user logged by hand) for the "
                              "last 7 days against the 7 before.", obj_schema({}), show, category="info",
        timeout_s=10))
    registry.register(Tool(
        "log_leading_indicator", "Log a leading input Basil can't count himself, e.g. doors knocked for the school "
                                 "board, outreach calls for coaching. mission: school-board|coaching|maple-ave|"
                                 "strength; name: the input; n: how many (default 1).",
        obj_schema({"mission": {"type": "string"}, "name": {"type": "string"}, "n": {"type": "integer"}},
                   required=["mission", "name"]), log, category="general", timeout_s=10))
