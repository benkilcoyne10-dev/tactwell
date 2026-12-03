"""Inbox into missions (BACKLOG §23): mail, events and people linked to the mission they serve.

Each email Basil has read (the inbox store, grouped by thread) and each event on the real calendar in the next two
weeks is filed under the mission whose words it carries: the same words as "where did my hours go?"
(cos/missionhours.classify: a mission's name, its people and places, and the seeded words). The people are the
senders of a mission's threads plus the people the mission already names.

Plain code, no model call, read-only: nothing is sent, labelled or archived. Demo mail and a demo calendar never
pass as the user's: fixture items are left out and a fixture calendar isn't read.
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta
from typing import Any

from .missionhours import classify
from .missions import ALIASES

log = logging.getLogger(__name__)

DEMO_SOURCES = {"fixture", "demo", "simulator"}
NOISE_KINDS = {"noise", "cold_sales", "cold_recruiter"}  # what the inbox's triage already filed away
# a store's sale isn't a mission thread, even when it says "gym" ("Up To 65% Off Your Gym")
PROMO = re.compile(r"\b\d{1,2}% off\b|\bdoorbuster|\bblack friday\b|\bcyber monday\b|\bshop (?:now|up to)\b|"
                   r"\bflash sale\b|\bdeals? (?:are|end|of the)\b|\bfree shipping\b", re.I)
EVENT_DAYS = 14
CAL_TIMEOUT_S = 8.0
PER_MISSION = 5
_ADDR = re.compile(r"\s*<[^>]*>\s*$")

_ASK = re.compile(r"^(?:basil[, ]+)?(?:(?:what's|whats|what is) (?:in my )?(?:inbox|mail|email) (?:for|about|on) "
                  r"(?:the |my )?(.+?)|(?:the |my )?(.+?) (?:threads|mail|emails|inbox)|"
                  r"(?:any )?(?:mail|email|threads) (?:for|about|on) (?:the |my )?(.+?))\??$")


def sender_name(sender: str) -> str:
    """ "Dana Lopez <dana@example.org>" -> "Dana Lopez"; a bare address -> the address."""
    s = str(sender or "").strip()
    name = _ADDR.sub("", s).strip().strip('"')
    return name or s.strip("<>")


def _when(item: dict[str, Any]) -> float:
    try:
        return float(item.get("created_at") or 0)
    except (TypeError, ValueError):
        return 0.0


class MissionThreads:
    def __init__(self, inbox: Any, clock: Any, missions_fn: Any, google: Any = None) -> None:
        self.inbox, self.clock, self.missions_fn, self.google = inbox, clock, missions_fn, google

    def _missions(self) -> list[dict[str, Any]]:
        try:
            return list(self.missions_fn() or [])
        except Exception:  # noqa: BLE001
            log.debug("missionthreads: missions failed", exc_info=True)
            return []

    def _mail(self) -> list[dict[str, Any]]:
        if self.inbox is None:
            return []
        try:
            items = self.inbox.items(limit=200)
        except Exception:  # noqa: BLE001
            log.debug("missionthreads: inbox failed", exc_info=True)
            return []
        return [i for i in items if str(i.get("source") or "") not in DEMO_SOURCES
                and str(i.get("kind") or "") not in NOISE_KINDS and i.get("status") != "cold"
                and not PROMO.search(str(i.get("subject") or ""))]

    async def _events(self) -> list[dict[str, Any]] | None:
        g = self.google
        if g is None or getattr(g, "name", "") == "fixture":
            return None
        now = self.clock.now()
        try:
            return list(await asyncio.wait_for(g.events(now, now + timedelta(days=EVENT_DAYS)), CAL_TIMEOUT_S) or [])
        except Exception:  # noqa: BLE001 - threads still show without the calendar
            log.debug("missionthreads: calendar read failed", exc_info=True)
            return None

    async def board(self) -> dict[str, Any]:
        missions = self._missions()
        out: dict[str, dict[str, Any]] = {
            str(m["id"]): {"id": str(m["id"]), "name": m.get("name", ""), "threads": [], "events": [],
                           "people": [str(p) for p in (m.get("people") or [])][:8], "_seen": set()}
            for m in missions}
        unfiled = 0
        for item in sorted(self._mail(), key=_when, reverse=True):
            mid = classify(f"{item.get('subject', '')} {sender_name(str(item.get('sender') or ''))}", missions)
            if mid is None or mid not in out:
                unfiled += 1
                continue
            row = out[mid]
            key = str(item.get("thread_id") or item.get("msg_id"))
            name = sender_name(str(item.get("sender") or ""))
            if name and name not in row["people"]:
                row["people"].append(name)
            if key in row["_seen"]:  # an older message in a thread already listed (newest first)
                t = next(t for t in row["threads"] if t["thread"] == key)
                t["messages"] += 1
                t["waiting"] = t["waiting"] or item.get("status") == "open"
                continue
            row["_seen"].add(key)
            link = self.inbox.gmail_link(item) if hasattr(self.inbox, "gmail_link") else ""
            row["threads"].append({"thread": key, "msg_id": item.get("msg_id"), "subject": str(item.get("subject") or "")[:120],
                                   "from": name, "received": item.get("received") or "", "status": item.get("status") or "",
                                   "waiting": item.get("status") == "open", "messages": 1, "link": link})
        events = await self._events()
        for e in events or []:
            mid = classify(str(e.get("title") or ""), missions)
            if mid is None or mid not in out:
                continue
            out[mid]["events"].append({"title": str(e.get("title") or "")[:100], "start": e.get("start"),
                                       "all_day": bool(e.get("all_day"))})
        rows = []
        for m in missions:
            row = out[str(m["id"])]
            row.pop("_seen", None)
            row["thread_count"] = len(row["threads"])
            row["waiting"] = sum(1 for t in row["threads"] if t["waiting"])
            row["threads"] = row["threads"][:PER_MISSION]
            row["events"] = sorted(row["events"], key=lambda e: str(e["start"]))[:PER_MISSION]
            row["people"] = row["people"][:8]
            row["line"] = self._line(row)
            rows.append(row)
        return {"missions": rows, "calendar": events is not None, "unfiled": unfiled}

    @staticmethod
    def _line(row: dict[str, Any]) -> str:
        if not row["thread_count"] and not row["events"]:
            return f"{row['name']}: no mail or events filed to it yet."
        bits = []
        if row["thread_count"]:
            n = row["thread_count"]
            bits.append(f"{n} thread{'s' if n != 1 else ''}" + (f", {row['waiting']} waiting on you" if row["waiting"] else ""))
            latest = row["threads"][0]
            bits.append(f"latest \"{latest['subject']}\"" + (f" from {latest['from']}" if latest["from"] else ""))
        if row["events"]:
            n = len(row["events"])
            bits.append(f"{n} event{'s' if n != 1 else ''} in the next two weeks, first \"{row['events'][0]['title']}\"")
        return f"{row['name']}: " + "; ".join(bits) + "."

    async def mission(self, mission_id: str) -> dict[str, Any] | None:
        rep = await self.board()
        return next((r for r in rep["missions"] if r["id"] == mission_id), None)

    async def answer(self, text: str, find: Any) -> str | None:
        """ "Basil, campaign threads" / "what's in my inbox for coaching?" -> that mission's line."""
        t = re.sub(r"\s+", " ", str(text or "").strip().lower().rstrip("!.?"))
        m = _ASK.match(t)
        if not m:
            return None
        what = next(g for g in m.groups() if g)
        hit = find(what) if find else None
        if hit is None:
            return None
        # find() matches loosely; mail is a mission's only when its whole name or alias was said, so "delete the
        # Home Depot emails" and "read my gym emails" stay mail commands
        mid, name = str(hit["id"]), str(hit.get("name") or "").lower()
        if not (what in (mid, name) or ALIASES.get(what) == mid or name.startswith(what + " ")):
            return None
        row = await self.mission(str(hit["id"]))
        return row["line"] if row else None


def register_mission_threads_tools(registry: Any, threads: MissionThreads) -> None:
    from ..skills.registry import Tool, obj_schema

    async def show(a: dict[str, Any], c: Any) -> Any:
        rep = await threads.board()
        mid = str(a.get("mission") or "").strip()
        if mid:
            return next((r for r in rep["missions"] if r["id"] == mid), {"error": f"no mission {mid!r}"})
        return rep

    registry.register(Tool(
        "mission_threads", "Mail threads, upcoming events and people filed under each of the user's missions (read-only). "
                           "mission: optional id (school-board, coaching, maple-ave, strength).",
        obj_schema({"mission": {"type": "string"}}), show, category="info", timeout_s=15))
