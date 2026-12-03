"""Awaiting reply: emails the user sent that nobody has answered become "they owe you" open loops on their own.

Every 30 minutes Basil reads Sent (read-only) and, for each thread where the user spoke last at least
``min_days`` ago, files an ``owed_to_me`` open loop: "Reply about <subject>" from <who>. When their answer
lands, the loop closes itself, which is what "What changed since yesterday" counts as "a reply came in".
Rules only, no model call. Silent by design: it never pings, it just keeps the list honest, so it passes
smarter-not-naggy.

Skipped: robots (no-reply, notifications, mailer-daemon), mail to himself, calendar responses and
auto-replies, a short "thanks!" that ends a thread, and anything older than the look-back window. If the user
drops one of these loops, that thread is never filed again.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime
from typing import Any

log = logging.getLogger(__name__)

_MAP = "awaiting.threads"  # thread_id -> loop id (kept after the loop closes, so nothing comes back)
_META = "awaiting.meta"  # loop id -> the thread's details, so a follow-up draft knows where it goes
ROBOT = re.compile(r"no-?reply|do-?not-?reply|notifications?@|mailer-daemon|postmaster|bounce|automated|"
                   r"alerts?@|updates?@|news(letter)?@", re.I)
NOT_A_QUESTION = re.compile(r"^(accepted|declined|tentative|invitation|updated invitation|automatic reply|"
                            r"out of office|auto:)", re.I)
SIGN_OFF = re.compile(r"^\W*(thanks|thank you|thx|ty|sounds good|perfect|great|awesome|got it|will do|"
                      r"appreciate it|cheers)\b", re.I)


def _when(text: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(text))
    except ValueError:
        return None


FORWARD = re.compile(r"^\s*(fwd?|fw)\s*:", re.I)
# Family and partner threads aren't a ledger: nobody "owes" the user a reply to a chat with his mom.
CLOSE_PEOPLE: tuple[str, ...] = ()  # lowercase names or address bits to skip; empty until configured


def person(name: str, addr: str) -> str:
    """A readable name: the display name, else 'alex.j.roe.mil@example.com' → 'Alex Roe'."""
    if name and "@" not in name:
        return name
    local = (addr or name).split("@", 1)[0]
    parts = [p for p in re.split(r"[._\-+]", local) if p.isalpha() and len(p) > 1 and p.lower() not in ("mil", "ctr")]
    if not parts:
        return addr or name
    return " ".join(p.title() for p in ([parts[0], parts[-1]] if len(parts) > 1 else parts))


def _subject(raw: str) -> str:
    s = re.sub(r"^\s*((re|fwd?|fw)\s*:\s*)+", "", str(raw or ""), flags=re.I).strip()
    return s or "your email"


def awaiting(threads: list[dict[str, Any]], now: datetime, min_days: int = 3, max_days: int = 21,
             me: str = "") -> list[dict[str, Any]]:
    """The threads where the user is waiting on someone, longest wait first, with ``days`` waiting."""
    out = []
    for t in threads:
        if not t.get("last_from_me"):
            continue
        addr = str(t.get("to_addr") or "").lower()
        if not addr or ROBOT.search(addr) or (me and addr == me.lower()):
            continue
        subject = str(t.get("subject") or "")
        if NOT_A_QUESTION.match(subject) or FORWARD.match(subject):
            continue  # a calendar response or an FYI forward doesn't wait on an answer
        who = person(str(t.get("to") or ""), addr)
        if any(p in f"{who} {addr}".lower() for p in CLOSE_PEOPLE):
            continue
        snippet = str(t.get("snippet") or "").strip()
        if SIGN_OFF.match(snippet) and len(snippet.split()) <= 6:
            continue  # "Thanks, see you then!" closes a thread; nobody owes him anything
        sent = _when(t.get("my_last_at") or "")
        if sent is None:
            continue
        if sent.tzinfo is None:
            sent = sent.replace(tzinfo=now.tzinfo)
        days = (now - sent).days
        if min_days <= days <= max_days:
            out.append({**t, "days": days, "who": who, "about": _subject(subject)})
    return sorted(out, key=lambda t: -t["days"])


class ReplyWatch:
    def __init__(self, db: Any, clock: Any, google: Any, loops: Any, bus: Any = None, min_days: int = 3,
                 me: str = "") -> None:
        self.db = db
        self.clock = clock
        self.google = google
        self.loops = loops
        self.bus = bus
        self.min_days = min_days
        self.me = me
        self.sweeper: Any = None  # sentpromises.SentPromises: The user's own promises in the same read of Sent
        self._task: asyncio.Task[Any] | None = None

    def _map(self) -> dict[str, int]:
        try:
            data = json.loads(self.db.get_setting(_MAP, "{}") or "{}")
        except json.JSONDecodeError:
            data = {}
        return data if isinstance(data, dict) else {}

    def meta(self) -> dict[str, dict[str, Any]]:
        """loop id → the thread behind it (thread_id, to_addr, subject, about, sent_at), for follow-up drafts."""
        try:
            data = json.loads(self.db.get_setting(_META, "{}") or "{}")
        except json.JSONDecodeError:
            data = {}
        return data if isinstance(data, dict) else {}

    async def scan(self) -> dict[str, Any]:
        """File new waits as loops and close the ones that got an answer. Returns what changed."""
        if self.google is None:
            return {"ok": False, "reason": "Gmail isn't connected"}
        threads = await self.google.sent_threads(days=21, limit=30)
        if self.sweeper is not None:
            try:
                await self.sweeper.sweep(threads)
            except Exception:  # noqa: BLE001
                log.exception("sent-mail promise sweep failed")
        now = self.clock.now()
        tracked = self._map()
        meta = self.meta()
        for t in threads:  # loops filed before details were kept get them on the next look
            lid = tracked.get(t["thread_id"])
            if lid and str(lid) not in meta:
                meta[str(lid)] = {"thread_id": t["thread_id"], "to_addr": t.get("to_addr", ""),
                                  "subject": str(t.get("subject") or ""), "about": _subject(t.get("subject") or ""),
                                  "sent_at": t.get("my_last_at", "")}
            elif lid and t.get("my_last_at"):  # he wrote again: a follow-up counts from that, not the first send
                meta[str(lid)]["sent_at"] = t["my_last_at"]
        added: list[dict[str, Any]] = []
        closed: list[dict[str, Any]] = []
        # an open wait whose thread has left the window is looked up by id, so a late answer still closes it
        listed = {t["thread_id"] for t in threads}
        old = [tid for tid, lid in tracked.items()
               if lid and tid not in listed and (self.loops.get(int(lid)) or {}).get("status") == "open"]
        if old and hasattr(self.google, "threads_by_id"):
            try:
                threads = threads + await self.google.threads_by_id(old[-30:])
            except Exception:  # noqa: BLE001 - the recent threads still get handled
                log.warning("couldn't re-read older waiting threads", exc_info=True)
        answered= {t["thread_id"] for t in threads if not t.get("last_from_me")}
        for tid, loop_id in list(tracked.items()):
            if tid not in answered:
                continue
            loop = self.loops.get(int(loop_id))
            if loop and loop.get("status") == "open":
                closed.append(await self.loops.close(int(loop_id), "closed"))
        # self-heal: a loop this watcher filed whose thread the rules now reject (a forward, family) is dropped
        seen = {t["thread_id"] for t in threads if t.get("last_from_me")}
        passing = {t["thread_id"] for t in awaiting(threads, now, 0, 10_000, me=self.me)}
        mine = {int(v) for v in tracked.values() if v}
        theirs = {str(lp.get("who") or "").lower() for lp in self.loops.list()
                  if lp.get("direction") == "owed_to_me" and lp["id"] not in mine}
        for tid, loop_id in list(tracked.items()):
            if not loop_id:
                continue
            loop = self.loops.get(int(loop_id))
            if not loop or loop.get("status") != "open":
                continue
            if (tid in seen and tid not in passing) or str(loop.get("who") or "").lower() in theirs:
                closed.append(await self.loops.close(int(loop_id), "dropped"))
        for t in awaiting(threads, now, self.min_days, me=self.me):
            if t["thread_id"] in tracked:
                continue
            owed = {str(lp.get("who") or "").lower() for lp in self.loops.list() if lp.get("direction") == "owed_to_me"}
            if t["who"].lower() in owed:
                tracked[t["thread_id"]] = 0  # already waiting on this person in a loop the user (or inbox triage) made
                continue
            loop = await self.loops.add(f"Reply about {t['about']}"[:120], t["who"], "owed_to_me")
            tracked[t["thread_id"]] = loop["id"]
            meta[str(loop["id"])] = {"thread_id": t["thread_id"], "to_addr": t.get("to_addr", ""),
                                     "subject": str(t.get("subject") or ""), "about": t["about"],
                                     "sent_at": t.get("my_last_at", "")}
            added.append(loop)
        self.db.set_setting(_MAP, json.dumps(dict(list(tracked.items())[-300:])))
        self.db.set_setting(_META, json.dumps(dict(list(meta.items())[-300:])))
        if (added or closed) and self.bus is not None:
            await self.bus.publish("loops.awaiting", {"added": len(added), "closed": len(closed)})
        return {"ok": True, "added": added, "closed": closed}

    def waiting(self) -> list[dict[str, Any]]:
        """Open loops this watcher filed, with how long each has waited."""
        ids = {int(v) for v in self._map().values()}
        today = self.clock.now()
        out = []
        for lp in self.loops.list():
            if lp["id"] in ids:
                days = int((today.timestamp() - float(lp["created_at"])) // 86400) + self.min_days
                out.append({"id": lp["id"], "what": lp["what"], "who": lp["who"], "days_waiting_at_least": days})
        return out

    def start(self, every_min: float = 30) -> None:
        async def loop() -> None:
            await asyncio.sleep(90)
            while True:
                try:
                    await self.scan()
                except Exception:  # noqa: BLE001
                    log.exception("awaiting-reply scan failed")
                await asyncio.sleep(every_min * 60)

        if self.google is not None:
            self._task = asyncio.get_running_loop().create_task(loop(), name="awaiting-reply")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)


def register_awaiting_tools(registry: Any, watch: ReplyWatch) -> None:
    from ..skills.registry import Tool, obj_schema

    async def awaiting_replies(a: dict[str, Any], c: Any) -> Any:
        if a.get("refresh"):
            await watch.scan()
        return {"waiting_on": watch.waiting(),
                "note": f"Emails the user sent that haven't been answered in {watch.min_days}+ days (from Sent, read-only). "
                        "Each is an owed_to_me open loop that closes itself when the reply arrives."}

    registry.register(Tool("awaiting_replies", "Who owes the user a reply: emails he sent that nobody has answered in a "
                                               "few days. Use for \"who hasn't gotten back to me?\" or \"am I waiting "
                                               "on anyone?\".",
                           obj_schema({"refresh": {"type": "boolean", "description": "re-read Sent first"}}),
                           awaiting_replies, category="info", timeout_s=60))
