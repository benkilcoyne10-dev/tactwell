"""Bulk unsubscribe list: the newsletters the user never opens, ranked, each one tap from its unsubscribe page.

Read-only and rule-based. Once a day (or when the user asks) Basil reads the headers of the last 60 days of mail
that mentions "unsubscribe" (From, List-Unsubscribe, read/unread; never bodies), groups it by sender and ranks
the senders the user opens least. Nothing is sent and nothing is clicked by Basil: the HUD's Unsubscribe button
asks first, then opens the sender's own unsubscribe page (or a pre-filled email) on the user's device for him to
finish. "Keep" hides a sender for good; after "Unsubscribed", a sender that keeps mailing 3+ days later is
flagged, which is the one thing the user couldn't easily see himself.

Only real Gmail counts: the simulator's fixture mail never shows here.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import datetime
from email.utils import parseaddr
from typing import Any

log = logging.getLogger(__name__)

CACHE_KEY = "newsletters.cache"
STATE_KEY = "newsletters.states"
DAYS = 60
MIN_EMAILS = 3          # fewer than this isn't a pattern
MAX_OPEN_RATE = 0.25    # opened at most 1 in 4
GRACE_S = 3 * 86400     # senders may take a few days to process an unsubscribe
STALE_S = 24 * 3600
SHOW = 15


def parse_list_unsubscribe(header: str) -> dict[str, str]:
    """'<https://x/u?id=1>, <mailto:u@example.com?subject=unsub>' -> {"url": ..., "mailto": ...}. Only https/http and
    mailto are kept; anything else (javascript:, data:) is dropped."""
    out: dict[str, str] = {}
    for part in re.findall(r"<([^>]+)>", header or ""):
        part = part.strip()
        low = part.lower()
        if low.startswith(("https://", "http://")) and "url" not in out and not re.search(r"\s", part):
            out["url"] = part
        elif low.startswith("mailto:") and "mailto" not in out and not re.search(r"\s", part):
            out["mailto"] = part
    return out


def _iso_ts(value: str) -> float:
    try:
        return datetime.fromisoformat(value).timestamp()
    except (TypeError, ValueError):
        return 0.0


def rank(messages: list[dict[str, Any]], states: dict[str, dict[str, Any]], now: float) -> dict[str, Any]:
    """Group mail by sender and rank the newsletters the user doesn't open.

    Each message: {from_name, from_addr, subject, date (ISO), unread, important, list_unsubscribe, one_click}.
    """
    senders: dict[str, dict[str, Any]] = {}
    for m in messages:
        addr = (m.get("from_addr") or "").strip().lower()
        if not addr or "@" not in addr:
            continue
        s = senders.setdefault(addr, {"addr": addr, "name": "", "total": 0, "unread": 0, "important": 0,
                                      "last": "", "last_subject": "", "url": "", "mailto": "", "one_click": False,
                                      "dates": []})
        s["total"] += 1
        s["unread"] += 1 if m.get("unread") else 0
        s["important"] += 1 if m.get("important") else 0
        s["dates"].append(_iso_ts(m.get("date", "")))
        if (m.get("date") or "") >= s["last"]:
            s["last"], s["last_subject"] = m.get("date") or "", m.get("subject") or ""
            s["name"] = m.get("from_name") or s["name"]
        links = parse_list_unsubscribe(m.get("list_unsubscribe", ""))
        s["url"] = s["url"] or links.get("url", "")
        s["mailto"] = s["mailto"] or links.get("mailto", "")
        s["one_click"] = s["one_click"] or bool(m.get("one_click"))
    never, still = [], []
    for s in senders.values():
        state = states.get(s["addr"]) or {}
        dates = s.pop("dates")
        if not (s["url"] or s["mailto"]):
            continue  # no unsubscribe header: not a list
        row = {**s, "name": s["name"] or s["addr"], "opened": s["total"] - s["unread"],
               "open_rate": round((s["total"] - s["unread"]) / s["total"], 2)}
        if state.get("status") == "unsubscribed":
            after = [d for d in dates if d > float(state.get("at", 0)) + GRACE_S]
            if after:
                still.append({**row, "since_unsubscribe": len(after),
                              "unsubscribed_on": datetime.fromtimestamp(float(state["at"])).date().isoformat()})
            continue
        if state.get("status") == "kept":
            continue
        if s["total"] < MIN_EMAILS or row["open_rate"] > MAX_OPEN_RATE or s["important"] * 2 >= s["total"]:
            continue
        never.append(row)
    never.sort(key=lambda r: (-r["unread"], r["open_rate"], r["last"]), reverse=False)
    still.sort(key=lambda r: -r["since_unsubscribe"])
    emails = sum(r["unread"] for r in never)
    if never:
        line = (f"{len(never)} newsletter{'s' if len(never) != 1 else ''} you haven't opened lately: "
                f"{emails} unread email{'s' if emails != 1 else ''} in {DAYS} days.")
    else:
        line = ""
    return {"senders": never[:SHOW], "more": max(0, len(never) - SHOW), "still_sending": still, "line": line,
            "unread_emails": emails}


class Newsletters:
    def __init__(self, db: Any, google: Any = None, time_fn: Any = time.time) -> None:
        self.db = db
        self.google = google  # real Gmail only; None in the simulator
        self._time = time_fn
        self._scan_task: asyncio.Task[Any] | None = None

    # ------------------------------------------------------------------ state
    def states(self) -> dict[str, dict[str, Any]]:
        try:
            return json.loads(self.db.get_setting(STATE_KEY, "{}") or "{}")
        except ValueError:
            return {}

    def _cache(self) -> dict[str, Any]:
        try:
            return json.loads(self.db.get_setting(CACHE_KEY, "{}") or "{}")
        except ValueError:
            return {}

    def mark(self, addr: str, status: str) -> dict[str, Any]:
        """status: kept (never show again), unsubscribed (watch for mail that keeps coming), or '' to reset."""
        addr = (addr or "").strip().lower()
        if "@" not in addr:
            raise ValueError("give the sender's email address")
        if status not in ("kept", "unsubscribed", ""):
            raise ValueError("status must be kept, unsubscribed or empty")
        states = self.states()
        if status:
            states[addr] = {"status": status, "at": self._time()}
        else:
            states.pop(addr, None)
        self.db.set_setting(STATE_KEY, json.dumps(states))
        return self.snapshot()

    # ------------------------------------------------------------------ reading
    @property
    def connected(self) -> bool:
        return self.google is not None and hasattr(self.google, "newsletter_mail")

    async def scan(self) -> dict[str, Any]:
        if not self.connected:
            return self.snapshot()
        messages = await self.google.newsletter_mail(DAYS, 300)
        self.db.set_setting(CACHE_KEY, json.dumps({"at": self._time(), "messages": messages}))
        return self.snapshot()

    def snapshot(self) -> dict[str, Any]:
        cache = self._cache()
        out = rank(cache.get("messages") or [], self.states(), self._time())
        return {**out, "connected": self.connected, "scanned_at": cache.get("at")}

    def maybe_refresh(self) -> None:
        """Kick off a background scan when the copy is a day old (the GET stays instant)."""
        if not self.connected or (self._scan_task is not None and not self._scan_task.done()):
            return
        if self._time() - float(self._cache().get("at") or 0) < STALE_S:
            return

        async def run() -> None:
            try:
                await self.scan()
            except Exception:  # noqa: BLE001  (Gmail down: the old copy stays, tomorrow tries again)
                log.warning("newsletter scan failed", exc_info=True)

        self._scan_task = asyncio.get_running_loop().create_task(run(), name="newsletters")


def register_newsletter_tools(registry: Any, newsletters: Newsletters) -> None:
    from ..skills.registry import Tool, obj_schema

    async def unopened_newsletters(a: dict[str, Any], c: Any) -> Any:
        snap = newsletters.snapshot()
        if not snap["connected"]:
            return {"note": "Gmail isn't connected to Basil, so there's no newsletter list."}
        rows = [{k: r[k] for k in ("name", "addr", "total", "unread", "open_rate", "last_subject")}
                for r in snap["senders"]]
        return {"line": snap["line"], "senders": rows, "still_sending": [
            {k: r[k] for k in ("name", "addr", "since_unsubscribe", "unsubscribed_on")} for r in snap["still_sending"]],
            "note": "Read-only. Never unsubscribe for the user: point him to Tasks > Inbox, where each one asks first "
                    "and opens the sender's own unsubscribe page for him."}

    registry.register(Tool(
        "unopened_newsletters", "The newsletters the user gets but doesn't open (last 60 days), ranked, plus any that "
        "kept mailing after he unsubscribed. Use for 'what newsletters do I never read?' or 'help me clean up my "
        "inbox'.", obj_schema({}, []), unopened_newsletters, category="briefing"))
