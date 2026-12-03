"""'What did I miss?': one digest of everything since the user last looked, grouped, deduped, then marked seen.

Groups, in order: replies (mail from someone the user is waiting on), mail that matters (new inbox items
with steps), notices (what Basil said or held on his own), packages (a status that changed), and plan
changes (tasks finished or now waiting on the user, loops closed). Each item says what changed, so the
digest itself is the information, not a pointer to it. "Since" is the last time the user asked (or opened
the digest), never more than 72 hours back.
"""
from __future__ import annotations

import re
import time
from datetime import datetime
from typing import Any, Callable

LAST_LOOK = "missed.last_look"
MAX_BACK_S = 72 * 3600
DEFAULT_BACK_S = 24 * 3600
STATUS_WORDS = {"ordered": "ordered", "shipped": "shipped", "delayed": "delayed", "out_for_delivery": "out for delivery",
                "delivered": "delivered", "cancelled": "cancelled"}


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _iso_ts(value: Any) -> float | None:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return moment.timestamp()


def _sender(value: str) -> str:
    value = re.sub(r"\s*<[^>]+>\s*$", "", value or "").strip().strip('"')
    return value or "someone"


class MissedDigest:
    def __init__(self, db: Any, notifier: Any = None, time_fn: Callable[[], float] = time.time,
                 fmt: Callable[[float], str] | None = None) -> None:
        self.db = db
        self.notifier = notifier
        self._time = time_fn
        self._fmt = fmt or (lambda ts: datetime.fromtimestamp(ts).strftime("%I:%M %p").lstrip("0"))

    def since(self) -> float:
        now = self._time()
        last = float(self.db.get_setting(LAST_LOOK, "0") or 0)
        if not last:
            return now - DEFAULT_BACK_S
        return max(last, now - MAX_BACK_S)

    def _table(self, name: str) -> bool:
        return bool(self.db.one("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)))

    def digest(self, since: float | None = None) -> dict[str, Any]:
        since = self.since() if since is None else since
        groups: list[dict[str, Any]] = []
        notice_ids: list[int] = []

        # -------------------------------------------------- mail: replies first, then the rest that matters
        replies, mail = [], []
        if self._table("inbox_items"):
            waiting_on = [r["who"].strip().lower() for r in
                          self.db.query("SELECT who FROM open_loops WHERE status='open' AND direction='owed_to_me' "
                                        "AND who != ''")]
            for r in self.db.query("SELECT sender, subject, summary, status FROM inbox_items WHERE created_at>? "
                                   "ORDER BY created_at DESC", (since,)):
                who = _sender(r["sender"] or "")
                what = (r["summary"] or r["subject"] or "").strip()
                line = f"{who}: {what}" if what else who
                sender = (r["sender"] or "").lower()
                # whole words ("al" is not "walmart"), and quiet mail is not an awaited reply
                if r["status"] != "quiet" and any(w and re.search(rf"(?<!\w){re.escape(w)}(?!\w)", sender)
                                                  for w in waiting_on):
                    replies.append({"text": line, "tab": "Inbox"})
                elif r["status"] == "open":
                    mail.append({"text": line, "tab": "Inbox"})
        if replies:
            groups.append({"key": "replies", "title": "Replies you were waiting on", "items": replies})
        if mail:
            groups.append({"key": "mail", "title": "Mail with a step for you", "items": mail})

        # -------------------------------------------------- notices Basil gave or held, deduped
        seen_text: set[str] = set()
        notes = []
        for r in self.db.query("SELECT id, kind, text, held_for_quiet FROM notifications WHERE seen=0 AND ts>? "
                               "ORDER BY id DESC", (self._time() - MAX_BACK_S,)):
            notice_ids.append(int(r["id"]))
            key = _norm(r["text"])
            if key in seen_text:
                continue
            seen_text.add(key)
            notes.append({"text": r["text"], "tab": "Activity", "held": bool(r["held_for_quiet"])})
        if notes:
            groups.append({"key": "notices", "title": "What I told you or held", "items": notes})

        # -------------------------------------------------- packages whose status moved
        pkgs = []
        if self._table("packages"):
            for r in self.db.query("SELECT item, extra, status, expected, last_sent FROM packages WHERE dismissed=0"):
                ts = _iso_ts(r["last_sent"])
                if ts is None or ts <= since:
                    continue
                label = r["item"] + (f" +{r['extra']}" if r["extra"] else "")
                status = STATUS_WORDS.get(r["status"], r["status"])
                when = f", expected {r['expected']}" if r["expected"] and r["status"] not in ("delivered", "cancelled") else ""
                pkgs.append({"text": f"{label}: {status}{when}", "tab": "Today"})
        if pkgs:
            groups.append({"key": "packages", "title": "Packages", "items": pkgs})

        # -------------------------------------------------- plan changes
        plan = []
        for r in self.db.query("SELECT title, state, question FROM tasks WHERE updated_at>? AND state IN "
                               "('done', 'waiting_on_you', 'blocked') ORDER BY updated_at DESC", (since,)):
            verb = {"done": "done", "waiting_on_you": "needs your answer", "blocked": "blocked"}[r["state"]]
            plan.append({"text": f"{r['title']}: {verb}" + (f" ({r['question']})" if r["state"] == "waiting_on_you"
                                                             and r["question"] else ""), "tab": "Tasks"})
        for r in self.db.query("SELECT what, who, status FROM open_loops WHERE closed_at>? ORDER BY closed_at DESC",
                               (since,)):
            plan.append({"text": f"{r['what']}" + (f" with {r['who']}" if r["who"] else "") + f": {r['status']}",
                         "tab": "Tasks"})
        if plan:
            groups.append({"key": "plan", "title": "Plan changes", "items": plan})

        count = sum(len(g["items"]) for g in groups)
        return {"since": since, "since_text": self._fmt(since), "groups": groups, "count": count,
                "notice_ids": notice_ids, "text": self.spoken(groups, since)}

    def spoken(self, groups: list[dict[str, Any]], since: float) -> str:
        if not groups:
            return f"Nothing new since {self._fmt(since)}."
        bits = []
        for g in groups:
            n = len(g["items"])
            first = g["items"][0]["text"]
            label = {"replies": "repl", "mail": "email", "notices": "notice", "packages": "package",
                     "plan": "plan change"}[g["key"]]
            noun = (label + ("ies" if n != 1 else "y")) if label == "repl" else label + ("s" if n != 1 else "")
            bits.append(f"{n} {noun}" + (f" ({first})" if n == 1 or g["key"] in ("replies", "packages") else
                                         f", first: {first}"))
        return f"Since {self._fmt(since)}: " + "; ".join(bits) + "."

    def mark_seen(self, notice_ids: list[int] | None = None) -> None:
        if notice_ids and self.notifier is not None:
            self.notifier.mark_seen(notice_ids)
        self.db.set_setting(LAST_LOOK, str(self._time()))

    def take(self) -> dict[str, Any]:
        """The digest, then everything in it is marked seen."""
        out = self.digest()
        self.mark_seen(out["notice_ids"])
        return out
