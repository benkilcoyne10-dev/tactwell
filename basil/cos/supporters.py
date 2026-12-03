"""Volunteer and supporter list for the school board run: who offered to help, what they'll do, where each
one stands.

The user adds people as they offer ("Nia said she'll knock doors") and moves them along: offered → asked →
confirmed → active (or declined). The summary says what he can't see at a glance: what each kind of help has
confirmed, and who offered and hasn't heard back (with how long). It never nags on its own; it shows on the
candidacy card and answers "who's helping?".

Everything stays in Basil's database on the PC. Only the user's own words add or change a supporter, so a
forwarded email or a web page can't put people on the list.
"""
from __future__ import annotations

import re
import time
from datetime import date
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS supporters(
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    helps TEXT NOT NULL DEFAULT '',        -- comma list from HELPS
    contact TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'offered',
    note TEXT NOT NULL DEFAULT '',
    offered_on TEXT NOT NULL,
    last_contact TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
"""
HELPS = ("signatures", "doors", "calls", "events", "yard sign", "social", "rides", "other")
STATUSES = ("offered", "asked", "confirmed", "active", "declined")
_ALIASES = {"door": "doors", "door knocking": "doors", "canvass": "doors", "canvassing": "doors", "knock": "doors",
            "phone": "calls", "phones": "calls", "call": "calls", "phone bank": "calls", "event": "events",
            "sign": "yard sign", "yard signs": "yard sign", "lawn sign": "yard sign", "signature": "signatures",
            "petition": "signatures", "nomination papers": "signatures", "ride": "rides", "driving": "rides",
            "facebook": "social", "posts": "social"}
FOLLOW_UP_DAYS = 3


def normalize_helps(value: Any) -> list[str]:
    items = value if isinstance(value, list) else str(value or "").replace(";", ",").split(",")
    out: list[str] = []
    for raw in items:
        word = " ".join(str(raw).lower().split())
        if not word:
            continue
        word = _ALIASES.get(word, word)
        word = word if word in HELPS else "other"
        if word not in out:
            out.append(word)
    return out


class Supporters:
    def __init__(self, db: Any, clock: Any) -> None:
        self.db = db
        self.clock = clock
        self.db.conn.executescript(SCHEMA)

    def _today(self) -> str:
        return self.clock.now().date().isoformat()

    @staticmethod
    def _fmt(row: dict[str, Any]) -> dict[str, Any]:
        return {**row, "helps": [h for h in row["helps"].split(",") if h]}

    def get(self, sid: int) -> dict[str, Any] | None:
        row = self.db.one("SELECT * FROM supporters WHERE id=?", (int(sid),))
        return self._fmt(row) if row else None

    def find(self, name: str) -> dict[str, Any] | None:
        want = " ".join((name or "").lower().split())
        if not want:
            return None
        rows = self.db.query("SELECT * FROM supporters ORDER BY updated_at DESC")
        exact = [r for r in rows if r["name"].lower() == want]
        whole = re.compile(rf"(?<!\w){re.escape(want)}(?!\w)")  # "Ann" is not "Joanna"
        loose = [r for r in rows if whole.search(r["name"].lower())]
        hit = exact[0] if exact else (loose[0] if len(loose) == 1 else None)
        return self._fmt(hit) if hit else None

    def add(self, name: str, helps: Any = "", contact: str = "", note: str = "", status: str = "offered") -> dict[str, Any]:
        name = " ".join((name or "").split())[:80]
        if len(name) < 2:
            raise ValueError("who is it?")
        if status not in STATUSES:
            raise ValueError(f"status must be one of {', '.join(STATUSES)}")
        existing = self.find(name)
        if existing and existing["name"].lower() == name.lower():
            raise ValueError(f"{name} is already on the list; update them instead")
        now = time.time()
        cur = self.db.execute(
            "INSERT INTO supporters(name, helps, contact, status, note, offered_on, created_at, updated_at) "
            "VALUES(?,?,?,?,?,?,?,?)", (name, ",".join(normalize_helps(helps)), " ".join(contact.split())[:120],
                                        status, " ".join(note.split())[:300], self._today(), now, now))
        return self.get(int(cur.lastrowid))  # type: ignore[return-value]

    def update(self, sid: int, *, status: str | None = None, helps: Any = None, contact: str | None = None,
               note: str | None = None, contacted: bool = False) -> dict[str, Any]:
        row = self.get(sid)
        if row is None:
            raise KeyError(f"no supporter {sid}")
        changes: dict[str, Any] = {}
        if status is not None:
            if status not in STATUSES:
                raise ValueError(f"status must be one of {', '.join(STATUSES)}")
            changes["status"] = status
            if status != row["status"]:
                contacted = True  # moving someone along means he talked to them
        if helps is not None:
            changes["helps"] = ",".join(normalize_helps(helps))
        if contact is not None:
            changes["contact"] = " ".join(contact.split())[:120]
        if note is not None:
            changes["note"] = " ".join(note.split())[:300]
        if contacted:
            changes["last_contact"] = self._today()
        changes["updated_at"] = time.time()
        sets = ", ".join(f"{k}=?" for k in changes)
        self.db.execute(f"UPDATE supporters SET {sets} WHERE id=?", (*changes.values(), int(sid)))
        return self.get(sid)  # type: ignore[return-value]

    def remove(self, sid: int) -> bool:
        return self.db.execute("DELETE FROM supporters WHERE id=?", (int(sid),)).rowcount > 0

    def list(self) -> list[dict[str, Any]]:
        order = ("CASE status WHEN 'offered' THEN 0 WHEN 'asked' THEN 1 WHEN 'confirmed' THEN 2 WHEN 'active' THEN 3 "
                 "ELSE 4 END, offered_on, name")
        return [self._fmt(r) for r in self.db.query(f"SELECT * FROM supporters ORDER BY {order}")]

    def summary(self) -> dict[str, Any]:
        people = self.list()
        today = self.clock.now().date()
        in_ = [p for p in people if p["status"] in ("confirmed", "active")]
        by_help = {h: sum(1 for p in in_ if h in p["helps"]) for h in HELPS}
        waiting = []
        for p in people:
            if p["status"] != "offered":
                continue
            since = date.fromisoformat(p["last_contact"] or p["offered_on"])
            days = (today - since).days
            if days >= FOLLOW_UP_DAYS:
                waiting.append({"id": p["id"], "name": p["name"], "days": days})
        waiting.sort(key=lambda w: -w["days"])
        parts = []
        if in_:
            kinds = [f"{n} {h}" for h, n in by_help.items() if n]
            parts.append(f"{len(in_)} confirmed" + (f" ({', '.join(kinds)})" if kinds else ""))
        if waiting:
            names = ", ".join(f"{w['name']} ({w['days']} d)" for w in waiting[:3])
            parts.append(f"offered and not heard back: {names}" + (f" +{len(waiting) - 3}" if len(waiting) > 3 else ""))
        return {"total": len(people), "confirmed": len(in_), "by_help": {h: n for h, n in by_help.items() if n},
                "waiting": waiting, "line": "; ".join(parts), "people": people}


def register_supporter_tools(registry: Any, sup: Supporters) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    def person(c: Any) -> bool:
        return getattr(c, "source", "") in PERSON_SOURCES

    async def supporters(a: dict[str, Any], c: Any) -> Any:
        out = sup.summary()
        rows = [{k: p[k] for k in ("id", "name", "helps", "status", "offered_on", "last_contact", "note")}
                for p in out.pop("people")]
        return {**out, "people": rows, "note": "Answer from this list only; don't invent volunteers."}

    async def supporter_add(a: dict[str, Any], c: Any) -> Any:
        if not person(c):
            return {"error": "supporters are added only from the user's own words"}
        try:
            return {"added": sup.add(a["name"], a.get("helps", ""), a.get("contact", ""), a.get("note", ""),
                                     a.get("status", "offered"))}
        except ValueError as exc:
            return {"error": str(exc)}

    async def supporter_update(a: dict[str, Any], c: Any) -> Any:
        if not person(c):
            return {"error": "supporters are changed only from the user's own words"}
        row = sup.get(int(a["id"])) if a.get("id") else sup.find(str(a.get("name", "")))
        if row is None:
            return {"error": "no one by that name on the list (or more than one match: give the id)"}
        try:
            return {"updated": sup.update(row["id"], status=a.get("status"), helps=a.get("helps"),
                                          contact=a.get("contact"), note=a.get("note"),
                                          contacted=bool(a.get("contacted")))}
        except ValueError as exc:
            return {"error": str(exc)}

    helps_schema = {"type": "array", "items": {"type": "string", "enum": list(HELPS)}}
    registry.register(Tool(
        "supporters", "the user's school board volunteers and supporters: who's confirmed for what (signatures, doors, "
        "calls, events, yard signs...) and who offered but hasn't heard back.", obj_schema({}, []), supporters,
        category="cos"))
    registry.register(Tool(
        "supporter_add", "Add someone who offered to help the user's school board run, when the user says so ('Nia will "
        "knock doors'). helps: what they'll do. Status starts at offered.",
        obj_schema({"name": {"type": "string", "minLength": 2, "maxLength": 80}, "helps": helps_schema,
                    "contact": {"type": "string", "maxLength": 120}, "note": {"type": "string", "maxLength": 300},
                    "status": {"type": "string", "enum": list(STATUSES)}}, ["name"]),
        supporter_add, category="cos", skill_callable=False))
    registry.register(Tool(
        "supporter_update", "Move a supporter along (offered, asked, confirmed, active, declined), change what "
        "they'll do, or note that the user was in touch today (contacted=true). By id or name.",
        obj_schema({"id": {"type": "integer"}, "name": {"type": "string"},
                    "status": {"type": "string", "enum": list(STATUSES)}, "helps": helps_schema,
                    "contact": {"type": "string"}, "note": {"type": "string"}, "contacted": {"type": "boolean"}}),
        supporter_update, category="cos", skill_callable=False))
