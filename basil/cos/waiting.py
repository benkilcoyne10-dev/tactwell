"""Waiting on others: one board of what the user is waiting for from other people and agencies.

His own entries (a letter, a reply, an order), each with who, since when, what it unblocks and an optional date he
expects it by, shown beside the "they owe you" loops Basil already files from unanswered mail. A new real email
whose sender or subject carries the entry's words marks it arrived and says so once; an entry whose date passes is
said once. Nothing else is ever pushed. Rules only, no model call, and no tool: mail can't add or change entries.
"""
from __future__ import annotations

import json
import logging
import re
import secrets
from datetime import date
from typing import Any

from ..localpack import L

log = logging.getLogger(__name__)

KEY = "waiting.items"
ARRIVED_DAYS = 7  # how long an arrival stays on the board
MAX_ITEMS = 60
# things the roadmap already knows the user is waiting on: offered as one-tap adds, never added by themselves
SUGGESTIONS = (
    {"what": L("Jefferson clearance letter"), "who": L("Jefferson Driver and Vehicle Services"),
     "unblocks": L("Your Franklin license"), "match": L("driver and vehicle services, dvs.state.jf")},
    {"what": L("Example Charity reply"), "who": L("Example Charity"), "unblocks": "The next step on your application",
     "match": L("example charity, examplecharity")},
)
_ASK = re.compile(r"^(?:what|who) am i (?:still )?waiting (?:on|for)(?: from (?:others|people))?$|"
                  r"^what am i (?:still )?waiting to hear(?: back)?(?: (?:on|about|from))?$|"
                  r"^who (?:still )?owes me (?:a reply|a response|an answer|an email)$|"
                  r"^what(?:'s| is) on my waiting(?: on)? list$", re.I)
_ADD = re.compile(r"^add (?P<what>.+?)(?: from (?P<who>.+?))? to (?:my |the )?waiting(?: on)? list$", re.I)


def _day(text: Any) -> date | None:
    try:
        return date.fromisoformat(str(text or ""))
    except ValueError:
        return None


def _line(text: Any, limit: int) -> str:
    return " ".join(str(text or "").split())[:limit]


def _days(n: int) -> str:
    return "since today" if n <= 0 else f"{n} day{'' if n == 1 else 's'}"


def terms(item: dict[str, Any]) -> list[str]:
    """The words that mean it arrived: the entry's own, else who it's from. Too short to be telling: ignored."""
    raw = item.get("match") or item.get("who") or ""
    return [t for t in (p.strip().lower() for p in str(raw).split(",")) if len(t) >= 4]


def hit(item: dict[str, Any], row: dict[str, Any]) -> bool:
    """A real email whose sender or subject (never the body) carries one of the entry's words, as a whole word."""
    if str(row.get("source") or "") in ("fixture", "demo"):
        return False
    head = f"{row.get('sender') or ''} {row.get('sender_addr') or ''} {row.get('subject') or ''}".lower()
    return any(re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", head) for t in terms(item))


class WaitingOn:
    suggestions: tuple[dict[str, str], ...] = SUGGESTIONS  # none on a new install

    def __init__(self, db: Any, clock: Any, loops: Any = None, notifier: Any = None) -> None:
        self.undo: Any = None  # set by the app
        self.db = db
        self.clock = clock
        self.loops = loops
        self.notifier = notifier

    # ------------------------------------------------------------------ storage
    def items(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(KEY, "[]") or "[]")
        except ValueError:
            return []
        return [i for i in data if isinstance(i, dict) and i.get("id")] if isinstance(data, list) else []

    def _save(self, items: list[dict[str, Any]]) -> None:
        self.db.set_setting(KEY, json.dumps(items[-MAX_ITEMS:]))

    def add(self, what: str, who: str = "", unblocks: str = "", by: str = "", match: str = "") -> dict[str, Any]:
        what = _line(what, 120)
        if len(what) < 2:
            raise ValueError("say what you're waiting for")
        if by and _day(by) is None:
            raise ValueError("the date should look like 2026-12-15")
        items = self.items()
        same = next((i for i in items if i["what"].lower() == what.lower() and not i.get("arrived")), None)
        if same is not None:
            return same
        item = {"id": f"w{secrets.token_hex(4)}", "what": what, "who": _line(who, 80),
                "unblocks": _line(unblocks, 120), "by": by or "", "match": _line(match, 160),
                "since": self.clock.now().date().isoformat(), "arrived": None, "told_late": False}
        self._save([*items, item])
        return item

    def mark(self, item_id: str, status: str) -> None:
        """The user's tap: it arrived, he stopped waiting, or (after a wrong match) he's still waiting."""
        if status not in ("arrived", "stopped", "waiting"):
            raise ValueError("status is arrived, stopped or waiting")
        items = self.items()
        item = next((i for i in items if i["id"] == item_id), None)
        if item is None:
            raise ValueError("that one isn't on the list any more")
        if status == "stopped":
            items.remove(item)
        elif status == "arrived":
            item["arrived"] = {"on": self.clock.now().date().isoformat(), "sender": "", "subject": ""}
        else:
            if item.get("arrived") and item["arrived"].get("sender"):
                item["match"] = "-"  # that match was wrong: stop matching mail for this one, so it can't repeat
            item["arrived"] = None
        self._save(items)

    # ------------------------------------------------------------------ the board
    def view(self) -> dict[str, Any]:
        today = self.clock.now().date()
        waiting: list[dict[str, Any]] = []
        arrived: list[dict[str, Any]] = []
        for i in self.items():
            row = {k: i.get(k) or "" for k in ("id", "what", "who", "unblocks", "since", "by")}
            since = _day(i.get("since")) or today
            row.update(days=(today - since).days, late=bool((by := _day(i.get("by"))) and by < today), source="yours")
            got = i.get("arrived")
            if not got:
                waiting.append({**row, "watching": bool(terms(i))})
            elif (today - (_day(got.get("on")) or today)).days < ARRIVED_DAYS:
                arrived.append({**row, "late": False, "arrived": got})
        waiting.sort(key=lambda r: (not r["late"], -r["days"]))
        known = {i["what"].lower() for i in self.items()}
        return {"waiting": waiting, "mail": self._mail(today), "arrived": arrived,
                "suggestions": [s for s in self.suggestions if s["what"].lower() not in known]}

    def _mail(self, today: date) -> list[dict[str, Any]]:
        """Replies people owe him, as Basil's open loops already track them (read-only here)."""
        if self.loops is None:
            return []
        out = []
        for loop in self.loops.list():
            if loop.get("direction") != "owed_to_me":
                continue
            since = date.fromtimestamp(float(loop.get("created_at") or 0)) if loop.get("created_at") else today
            due = _day(loop.get("due"))
            out.append({"id": f"loop{loop['id']}", "what": str(loop.get("what") or ""),
                        "who": str(loop.get("who") or ""), "days": max(0, (today - since).days),
                        "late": bool(due and due < today), "source": "mail"})
        return sorted(out, key=lambda r: -r["days"])

    def spoken(self) -> str:
        v = self.view()
        mine, mail = v["waiting"], v["mail"]
        parts = []
        if mine:
            named = "; ".join(f"{r['what']}, {_days(r['days'])}{', past its date' if r['late'] else ''}"
                              for r in mine[:4])
            more = f"; and {len(mine) - 4} more" if len(mine) > 4 else ""
            parts.append(f"{named}{more}.")
        if mail:
            top = mail[0]
            whom = f", the longest from {top['who']}, {_days(top['days'])}" if top["who"] else ""
            parts.append(f"{len(mail)} repl{'y' if len(mail) == 1 else 'ies'} owed to you{whom}.")
        if v["arrived"]:
            parts.append(f"Arrived this week: {', '.join(r['what'] for r in v['arrived'][:3])}.")
        text = " ".join(parts) or "Nothing on your waiting list."
        return text[:1].upper() + text[1:]

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        if not person:
            return None
        t = text.strip(" .?!")
        if _ASK.match(t):
            return self.spoken(), "waiting_on"
        m = _ADD.match(t)
        if m:
            what = m["what"][:1].upper() + m["what"][1:]
            old = self.db.get_setting(KEY)
            self.add(what, who=(m["who"] or "").title())
            if self.undo is not None:
                await self.undo.record_setting(KEY, old, f"waiting list item: {what}")
            return f"On your waiting list: {what}.", "waiting_add"
        return None

    # ------------------------------------------------------------------ speaking up (arrivals and passed dates)
    async def check(self, rows: list[dict[str, Any]]) -> list[str]:
        """Run on new mail: mark arrivals, then say any date that has passed. Each is said once."""
        today = self.clock.now().date()
        items = self.items()
        said: list[str] = []
        for item in items:
            if item.get("arrived"):
                continue
            row = next((r for r in rows or [] if hit(item, r)), None)
            if row is not None:
                sender = str(row.get("sender") or "").split("<")[0].strip().strip('"') or "Someone"
                subject = _line(row.get("subject") or "(no subject)", 140)
                item["arrived"] = {"on": today.isoformat(), "sender": sender[:80], "subject": subject}
                said.append(f"Looks like it arrived: {item['what']}. {sender}: {subject}")
            elif (by := _day(item.get("by"))) and by < today and not item.get("told_late"):
                item["told_late"] = True
                said.append(f"Past the date you expected: {item['what']}"
                            + (f" from {item['who']}" if item.get("who") else "") + f" (was {by:%b} {by.day}).")
        if said:
            self._save(items)  # saved before speaking, so a failed notice never repeats
            for text in said:
                if self.notifier is not None:
                    try:
                        await self.notifier.notify("watch", text, speak=False)
                    except Exception:  # noqa: BLE001
                        log.exception("waiting-on notice failed")
        return said
