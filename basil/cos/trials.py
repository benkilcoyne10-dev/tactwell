"""Two-week trial funnel for Acme Coaching: each lead's trial, with the touchpoints on the right days.

A trial runs 14 days from its start. Three touchpoints are worked out from that date:

* day 3: check-in (how the first sessions felt, anything sore or confusing);
* day 10: the conversion conversation (keep going, and on what plan);
* day 14: the trial ends.

The user adds a lead by voice ("Alex starts a trial Monday"), ticks touchpoints off as he does them, and closes the
lead as joined or not. On the day a touchpoint is due and not yet done, Today shows one line naming the person
and which day of the trial it is. Names and dates only; no contact details are stored, nothing is sent to
anyone, and nothing here is said about a lead to anyone but the user.
"""
from __future__ import annotations

import time
from datetime import date, timedelta
from typing import Any

from ..localpack import L

SCHEMA = """
CREATE TABLE IF NOT EXISTS trial_leads(
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    start TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    checkin_done TEXT NOT NULL DEFAULT '',
    convo_done TEXT NOT NULL DEFAULT '',
    outcome TEXT NOT NULL DEFAULT '',       -- '' open | joined | passed
    created_at REAL NOT NULL
);
"""
TRIAL_DAYS = 14
STEPS = (("checkin", 3, "day 3 check-in"), ("convo", 10, "day 10 conversation"))
OUTCOMES = ("joined", "passed")


class TrialFunnel:
    def __init__(self, db: Any, clock: Any) -> None:
        self.db = db
        self.clock = clock
        self.db.conn.executescript(SCHEMA)

    def _today(self) -> date:
        return self.clock.now().date()

    def add(self, name: str, start: str = "", note: str = "") -> dict[str, Any]:
        name = " ".join((name or "").split())[:60]
        if len(name) < 2:
            raise ValueError("who's the lead?")
        day = date.fromisoformat(start) if start else self._today()
        cur = self.db.execute("INSERT INTO trial_leads(name, start, note, created_at) VALUES(?,?,?,?)",
                              (name, day.isoformat(), " ".join((note or "").split())[:200], time.time()))
        return self.get(int(cur.lastrowid))

    def _row(self, ref: str | int) -> dict[str, Any]:
        if isinstance(ref, int) or str(ref).isdigit():
            row = self.db.one("SELECT * FROM trial_leads WHERE id=?", (int(ref),))
        else:
            row = self.db.one("SELECT * FROM trial_leads WHERE name=? COLLATE NOCASE AND outcome='' "
                              "ORDER BY start DESC", (str(ref).strip(),))
        if row is None:
            raise KeyError(f"no open trial for {ref!r}")
        return row

    def card(self, row: dict[str, Any]) -> dict[str, Any]:
        today = self._today()
        start = date.fromisoformat(row["start"])
        day_n = (today - start).days + 1
        steps = []
        for key, offset, label in STEPS:
            on = start + timedelta(days=offset - 1)
            done = row[f"{key}_done"]
            steps.append({"key": key, "label": label, "date": on.isoformat(), "done": done,
                          "status": "done" if done else "due" if on == today else "late" if on < today else "ahead"})
        ends = start + timedelta(days=TRIAL_DAYS - 1)
        return {"id": row["id"], "name": row["name"], "start": row["start"], "note": row["note"],
                "day": day_n if row["outcome"] == "" else None, "ends": ends.isoformat(), "steps": steps,
                "outcome": row["outcome"], "over": today > ends}

    def get(self, ref: str | int) -> dict[str, Any]:
        return self.card(self._row(ref))

    def mark(self, ref: str | int, step: str) -> dict[str, Any]:
        step = "convo" if step.lower().startswith(("conv", "day 10", "10")) else "checkin"
        row = self._row(ref)
        self.db.execute(f"UPDATE trial_leads SET {step}_done=? WHERE id=?", (self._today().isoformat(), row["id"]))
        return self.get(row["id"])

    def close(self, ref: str | int, outcome: str) -> dict[str, Any]:
        if outcome not in OUTCOMES:
            raise ValueError(f"outcome is {' or '.join(OUTCOMES)}")
        row = self._row(ref)
        self.db.execute("UPDATE trial_leads SET outcome=? WHERE id=?", (outcome, row["id"]))
        return self.card(self.db.one("SELECT * FROM trial_leads WHERE id=?", (row["id"],)))

    def open(self) -> list[dict[str, Any]]:
        return [self.card(r) for r in self.db.query("SELECT * FROM trial_leads WHERE outcome='' ORDER BY start")]

    def summary(self) -> dict[str, Any]:
        rows = self.db.query("SELECT outcome FROM trial_leads WHERE outcome != ''")
        joined = sum(1 for r in rows if r["outcome"] == "joined")
        return {"open": self.open(), "closed": len(rows), "joined": joined,
                "conversion": round(joined / len(rows), 2) if rows else None}

    def heads_up(self) -> list[dict[str, Any]]:
        out = []
        for c in self.open():
            for s in c["steps"]:
                if s["status"] == "due":
                    out.append({"key": f"trial:{c['id']}:{s['key']}", "kind": "coaching", "icon": "walk",
                                "tone": "", "rank": 4, "urgent": False,
                                "text": f"{c['name']}: {s['label']} today (trial day {c['day']} of {TRIAL_DAYS})"})
                elif s["status"] == "late" and s["key"] == "convo" and not c["over"]:
                    out.append({"key": f"trial:{c['id']}:convo:late", "kind": "coaching", "icon": "walk",
                                "tone": "warn", "rank": 4, "urgent": False,
                                "text": f"{c['name']}'s trial ends {date.fromisoformat(c['ends']):%a} with no "
                                        f"day 10 conversation logged"})
        return out


def register_trial_tools(registry: Any, funnel: TrialFunnel) -> None:
    from ..skills.registry import Tool, obj_schema

    async def trials(a: dict[str, Any], c: Any) -> Any:
        action = str(a.get("action") or "list")
        name = str(a.get("name") or "")
        if action == "add":
            return {"added": funnel.add(name, str(a.get("start") or ""), str(a.get("note") or ""))}
        if action == "done":
            return {"lead": funnel.mark(name, str(a.get("step") or "checkin"))}
        if action == "close":
            return {"lead": funnel.close(name, str(a.get("outcome") or ""))}
        return funnel.summary()

    registry.register(Tool("coaching_trials", L("Acme Coaching two-week trials:") + " add a lead's trial (start date), "
                                              "mark the day 3 check-in or day 10 conversation done, close as "
                                              "joined/passed, or list open trials with what's due.",
                           obj_schema({"action": {"type": "string", "enum": ["list", "add", "done", "close"]},
                                       "name": {"type": "string"}, "start": {"type": "string"},
                                       "note": {"type": "string"},
                                       "step": {"type": "string", "enum": ["checkin", "convo"]},
                                       "outcome": {"type": "string", "enum": list(OUTCOMES)}}),
                           trials, category="cos"))
