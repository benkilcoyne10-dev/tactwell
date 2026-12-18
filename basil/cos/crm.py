"""Client CRM for Acme Coaching: every person from first conversation to alumni, with goals, start dates,
notes and the next touchpoint.

Stages: lead → trial → paying → alumni (or lost). The user moves people along by voice or a tap; each move is dated,
so "how long has Alex been paying?" and "who started in January?" answer from the log. Every client can carry
a next touchpoint (a date and what it is); the summary says who is due or overdue, and which paying clients
haven't heard from him in two weeks, which is the thing that's easy to miss with a handful of clients. A lead in
the two-week trial funnel shows its trial day. Names, goals and notes only; no contact details are needed, and
nothing is sent to anyone. Only the user's own words add or change a client.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date, timedelta
from typing import Any

from ..localpack import L

SCHEMA = """
CREATE TABLE IF NOT EXISTS clients(
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    stage TEXT NOT NULL DEFAULT 'lead',
    goal TEXT NOT NULL DEFAULT '',
    start_date TEXT NOT NULL DEFAULT '',      -- became a paying client
    next_touch TEXT NOT NULL DEFAULT '',      -- date of the next touchpoint
    next_what TEXT NOT NULL DEFAULT '',       -- what it is ("week 4 check-in")
    last_touch TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '[]',         -- JSON list of {day, text}
    history TEXT NOT NULL DEFAULT '[]',       -- JSON list of {day, stage}
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
"""
STAGES = ("lead", "trial", "paying", "alumni", "lost")
QUIET_DAYS = 14  # a paying client with no touch in this long is flagged


def _iso(value: str, what: str = "date") -> str:
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError as exc:
        raise ValueError(f"{what} must be YYYY-MM-DD") from exc


class ClientCRM:
    def __init__(self, db: Any, clock: Any, trials: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.trials = trials  # the two-week trial funnel, for "day 6 of 14"
        self.db.conn.executescript(SCHEMA)

    def _today(self) -> date:
        return self.clock.now().date()

    @staticmethod
    def _fmt(row: dict[str, Any]) -> dict[str, Any]:
        return {**row, "notes": json.loads(row["notes"] or "[]"), "history": json.loads(row["history"] or "[]")}

    def get(self, cid: int) -> dict[str, Any] | None:
        row = self.db.one("SELECT * FROM clients WHERE id=?", (int(cid),))
        return self._fmt(row) if row else None

    def find(self, name: str) -> dict[str, Any] | None:
        want = " ".join((name or "").lower().split())
        if not want:
            return None
        rows = self.db.query("SELECT * FROM clients ORDER BY updated_at DESC")
        exact = [r for r in rows if r["name"].lower() == want]
        loose = [r for r in rows if re.search(rf"(?<!\w){re.escape(want)}(?!\w)", r["name"].lower())]  # whole words
        hit = exact[0] if exact else (loose[0] if len(loose) == 1 else None)
        return self._fmt(hit) if hit else None

    def add(self, name: str, stage: str = "lead", goal: str = "", note: str = "") -> dict[str, Any]:
        name = " ".join((name or "").split())[:80]
        if len(name) < 2:
            raise ValueError("who is it?")
        if stage not in STAGES:
            raise ValueError(f"stage must be one of {', '.join(STAGES)}")
        found = self.find(name)
        if found and found["name"].lower() == name.lower():
            raise ValueError(f"{name} is already in the CRM; update them instead")
        today = self._today().isoformat()
        now = time.time()
        notes = [{"day": today, "text": " ".join(note.split())[:500]}] if note.strip() else []
        cur = self.db.execute(
            "INSERT INTO clients(name, stage, goal, start_date, last_touch, notes, history, created_at, updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (name, stage, " ".join(goal.split())[:200], today if stage == "paying" else "", today, json.dumps(notes),
             json.dumps([{"day": today, "stage": stage}]), now, now))
        return self.get(int(cur.lastrowid))  # type: ignore[return-value]

    def update(self, cid: int, *, stage: str | None = None, goal: str | None = None, note: str | None = None,
               next_touch: str | None = None, next_what: str | None = None, touched: bool = False,
               start_date: str | None = None) -> dict[str, Any]:
        row = self.get(cid)
        if row is None:
            raise KeyError(f"no client {cid}")
        today = self._today().isoformat()
        changes: dict[str, Any] = {}
        if stage is not None and stage != row["stage"]:
            if stage not in STAGES:
                raise ValueError(f"stage must be one of {', '.join(STAGES)}")
            changes["stage"] = stage
            changes["history"] = json.dumps(row["history"] + [{"day": today, "stage": stage}])
            if stage == "paying" and not row["start_date"]:
                changes["start_date"] = today
            if stage in ("alumni", "lost"):
                changes["next_touch"], changes["next_what"] = "", ""
            touched = True
        if start_date is not None:
            changes["start_date"] = _iso(start_date, "start date") if start_date else ""
        if goal is not None:
            changes["goal"] = " ".join(goal.split())[:200]
        if note:
            changes["notes"] = json.dumps(row["notes"] + [{"day": today, "text": " ".join(note.split())[:500]}])
            touched = True
        if next_touch is not None:
            changes["next_touch"] = _iso(next_touch, "next touchpoint") if next_touch else ""
            if not next_touch:
                changes["next_what"] = ""
        if next_what is not None:
            changes["next_what"] = " ".join(next_what.split())[:120]
        if touched:
            changes["last_touch"] = today
            # doing today's touchpoint clears it
            if (row["next_touch"] and row["next_touch"] <= today and "next_touch" not in changes):
                changes["next_touch"], changes["next_what"] = "", ""
        changes["updated_at"] = time.time()
        sets = ", ".join(f"{k}=?" for k in changes)
        self.db.execute(f"UPDATE clients SET {sets} WHERE id=?", (*changes.values(), int(cid)))
        return self.get(cid)  # type: ignore[return-value]

    def remove(self, cid: int) -> bool:
        """The client and everything kept under them."""
        with self.db.transaction():  # never a client gone with their forms and words left behind
            gone = self.db.execute("DELETE FROM clients WHERE id=?", (int(cid),)).rowcount > 0
            for table in ("client_forms", "client_report_words", "testimonials", "referral_asks"):
                if gone and self.db.one("SELECT 1 AS x FROM sqlite_master WHERE type='table' AND name=?", (table,)):
                    self.db.execute(f"DELETE FROM {table} WHERE client_id=?", (int(cid),))
        return gone

    def _trial_day(self, name: str) -> str:
        if self.trials is None:
            return ""
        try:
            for t in self.trials.open():
                if t.get("name", "").lower() == name.lower() and t.get("day"):
                    return f"trial day {t['day']} of 14"
        except Exception:  # noqa: BLE001 - the CRM works without the funnel
            return ""
        return ""

    def board(self) -> dict[str, Any]:
        today = self._today()
        rows = [self._fmt(r) for r in self.db.query("SELECT * FROM clients ORDER BY name")]
        due, quiet = [], []
        for r in rows:
            r["weeks_in"] = ((today - date.fromisoformat(r["start_date"])).days // 7) if r["start_date"] and \
                r["stage"] == "paying" else None
            r["trial"] = self._trial_day(r["name"]) if r["stage"] == "trial" else ""
            if r["next_touch"] and r["stage"] not in ("alumni", "lost"):
                days = (date.fromisoformat(r["next_touch"]) - today).days
                r["touch_in"] = days
                if days <= 0:
                    due.append({"id": r["id"], "name": r["name"], "what": r["next_what"] or "touchpoint",
                                "late": -days})
            else:
                r["touch_in"] = None
            if r["stage"] == "paying" and not r["next_touch"]:
                since = (today - date.fromisoformat(r["last_touch"])).days if r["last_touch"] else QUIET_DAYS
                if since >= QUIET_DAYS:
                    quiet.append({"id": r["id"], "name": r["name"], "days": since})
        due.sort(key=lambda d: -d["late"])
        quiet.sort(key=lambda q: -q["days"])
        counts = {s: sum(1 for r in rows if r["stage"] == s) for s in STAGES}
        parts = []
        pipeline = [f"{counts[s]} {s}" for s in ("lead", "trial", "paying") if counts[s]]
        if pipeline:
            parts.append(" · ".join(pipeline))
        if due:
            d = due[0]
            late = f", {d['late']} d late" if d["late"] else ""
            parts.append(f"due: {d['name']} ({d['what']}{late})" + (f" +{len(due) - 1}" if len(due) > 1 else ""))
        if quiet:
            parts.append(f"no touch in {quiet[0]['days']} d: {quiet[0]['name']}" + (f" +{len(quiet) - 1}" if len(quiet) > 1 else ""))
        order = {s: i for i, s in enumerate(STAGES)}
        rows.sort(key=lambda r: (order[r["stage"]], r["touch_in"] if r["touch_in"] is not None else 999, r["name"]))
        return {"clients": rows, "counts": counts, "due": due, "quiet": quiet, "line": "; ".join(parts)}


def register_crm_tools(registry: Any, crm: ClientCRM) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    def person(c: Any) -> bool:
        return getattr(c, "source", "") in PERSON_SOURCES

    async def clients(a: dict[str, Any], c: Any) -> Any:
        out = crm.board()
        if a.get("name"):
            hit = crm.find(str(a["name"]))
            return {"client": hit, "note": "From the user's coaching CRM only."} if hit else {"error": "no client by that name"}
        out["clients"] = [{k: r[k] for k in ("id", "name", "stage", "goal", "start_date", "weeks_in", "next_touch",
                                             "next_what", "last_touch", "trial")} for r in out["clients"]]
        return {**out, "note": "The user's coaching CRM. Private: never mention a client to anyone but the user."}

    async def client_add(a: dict[str, Any], c: Any) -> Any:
        if not person(c):
            return {"error": "clients are added only from the user's own words"}
        try:
            added = crm.add(str(a.get("name", "")), str(a.get("stage") or "lead"), str(a.get("goal") or ""),
                            str(a.get("note") or ""))
        except ValueError as exc:
            return {"error": str(exc)}
        from .howto import CLOSED, first_step

        step = None if added["stage"] in CLOSED else first_step(crm.db, added["name"])
        if step:
            return {"added": added, "usual_first_step": step,
                    "note": "Offer that first step in one sentence; add the task only if the user says yes."}
        return {"added": added}

    async def client_update(a: dict[str, Any], c: Any) -> Any:
        if not person(c):
            return {"error": "clients are changed only from the user's own words"}
        row = crm.get(int(a["id"])) if a.get("id") else crm.find(str(a.get("name", "")))
        if row is None:
            return {"error": "no client by that name (or more than one match: give the id)"}
        try:
            return {"updated": crm.update(row["id"], stage=a.get("stage"), goal=a.get("goal"), note=a.get("note"),
                                          next_touch=a.get("next_touch"), next_what=a.get("next_what"),
                                          touched=bool(a.get("touched")), start_date=a.get("start_date"))}
        except ValueError as exc:
            return {"error": str(exc)}

    registry.register(Tool(
        "clients", L("the user's Acme Coaching CRM: leads,") + " trials, paying clients and alumni with goals, start dates, "
        "notes, next touchpoints due, and paying clients he hasn't touched in 2+ weeks. Pass name for one client.",
        obj_schema({"name": {"type": "string"}}, []), clients, category="cos"))
    registry.register(Tool(
        "client_add", "Add a person to the user's coaching CRM when he says so ('add Alex as a lead, wants to drop 20 lb').",
        obj_schema({"name": {"type": "string", "minLength": 2, "maxLength": 80},
                    "stage": {"type": "string", "enum": list(STAGES)}, "goal": {"type": "string", "maxLength": 200},
                    "note": {"type": "string", "maxLength": 500}}, ["name"]),
        client_add, category="cos", skill_callable=False))
    registry.register(Tool(
        "client_update", "Move a coaching client along (lead, trial, paying, alumni, lost), set their goal, add a "
        "dated note, set the next touchpoint (date + what), or record that the user was in touch today (touched=true). "
        "By id or name.",
        obj_schema({"id": {"type": "integer"}, "name": {"type": "string"},
                    "stage": {"type": "string", "enum": list(STAGES)}, "goal": {"type": "string"},
                    "note": {"type": "string"}, "next_touch": {"type": "string", "description": "YYYY-MM-DD or ''"},
                    "next_what": {"type": "string"}, "touched": {"type": "boolean"},
                    "start_date": {"type": "string"}}),
        client_update, category="cos", skill_callable=False))
