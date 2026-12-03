"""Endorsement tracker: who could endorse the user for school board, who has, what he asked and when.

Only the people and answers the user gives. A draft of the ask is text for him to edit and send himself; nothing is ever
sent. Kept in the settings table. Plain code, no model call.
"""
from __future__ import annotations

import json
import re
from typing import Any

KEY = "endorsements"
STATUSES = ("could", "asked", "yes", "no")


class Endorsements:
    def __init__(self, db: Any, clock: Any) -> None:
        self.db, self.clock = db, clock

    def rows(self) -> list[dict[str, Any]]:
        # a damaged value raises instead of reading as empty, so the next write can't erase what's there
        return json.loads(self.db.get_setting(KEY, "") or "[]")

    @staticmethod
    def _match(rows: list[dict[str, Any]], name: str) -> dict[str, Any] | None:
        """The row with this name, else the one row whose name has all its words ("Jane" is Jane Doe)."""
        exact = next((r for r in rows if r["name"].lower() == name.lower()), None)
        words = set(re.findall(r"[\w'-]+", name.lower()))
        fits = [r for r in rows if words and words <= set(re.findall(r"[\w'-]+", r["name"].lower()))]
        if exact is None and len(fits) > 1:
            raise ValueError(f"which one: {', '.join(r['name'] for r in fits)}?")
        return exact or (fits[0] if fits else None)

    def update(self, name: str, status: str = "", role: str = "", ask: str = "") -> dict[str, Any]:
        """Add a person or move them along; "asked" dates the ask. Blank fields keep what's there."""
        name = " ".join(str(name or "").split())[:80]
        if len(name) < 2:
            raise ValueError("who is it?")
        if status and status not in STATUSES:
            raise ValueError(f"status is one of {', '.join(STATUSES)}")
        rows = self.rows()
        row = self._match(rows, name)
        if row is None:
            row = {"name": name, "role": "", "status": "could", "ask": "", "asked": "", "answered": ""}
            rows.append(row)
        today = self.clock.now().date().isoformat()
        if status:
            if status == "asked" and row["status"] != "asked":
                row["asked"] = today
            if status in ("yes", "no") and row["status"] != status:
                row["answered"] = today
            row["status"] = status
        row["role"] = " ".join(role.split())[:80] or row["role"]
        row["ask"] = " ".join(ask.split())[:200] or row["ask"]
        self.db.set_setting(KEY, json.dumps(rows))
        return row

    def board(self) -> dict[str, Any]:
        rows = self.rows()
        by = {s: [r for r in rows if r["status"] == s] for s in STATUSES}
        today = self.clock.now().date()
        for r in by["asked"]:
            r["days_waiting"] = (today - today.fromisoformat(r["asked"])).days
        if not rows:
            say = "No one on your endorsement list yet. Tell me who could endorse you."
        else:
            say = (f"Endorsements: {len(by['yes'])} yes, {len(by['asked'])} waiting on an answer, "
                   f"{len(by['could'])} not asked yet, {len(by['no'])} no.")
            if by["yes"]:
                say += " Yes from " + ", ".join(r["name"] for r in by["yes"][:6]) + "."
        return {**by, "say": say}

    def draft(self, name: str) -> str:
        row = self._match(self.rows(), " ".join(name.split()))
        if row is None:
            raise ValueError("they're not on the endorsement list yet")
        ask = row["ask"] or "your endorsement"
        return (f"Hi {row['name'].split()[0]},\n\nI'm running for the school board, and I'd like to ask for {ask}.\n\n"
                "[One line only you can write: why their word matters to you.]\n\nThank you,\n[your name]")


def register_endorsement_tools(registry: Any, book: Endorsements) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    async def handle(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "") not in PERSON_SOURCES:
            return {"error": "the endorsement list is only for the user's own asks"}
        try:
            action = a.get("action") or "list"
            if action == "update":
                return {"saved": book.update(str(a.get("name") or ""), str(a.get("status") or ""),
                                             str(a.get("role") or ""), str(a.get("ask") or ""))}
            if action == "draft":
                return {"draft": book.draft(str(a.get("name") or "")),
                        "note": "A draft for the user to edit and send himself. Never send it."}
        except ValueError as exc:
            return {"error": str(exc)}
        return {**book.board(), "note": "Private to the user. From what he told you only."}

    registry.register(Tool(
        "endorsements", "the user's school board endorsement list: who could endorse, who was asked and when, who said yes "
        "or no (action list); add or move a person he names (action update, status could|asked|yes|no, role, ask); or "
        "draft the ask for him to send (action draft). Never sends anything.",
        obj_schema({"action": {"type": "string", "enum": ["list", "update", "draft"]},
                    "name": {"type": "string", "maxLength": 80},
                    "status": {"type": "string", "enum": list(STATUSES)},
                    "role": {"type": "string", "maxLength": 80}, "ask": {"type": "string", "maxLength": 200}}, []),
        handle, category="cos", skill_callable=False))
