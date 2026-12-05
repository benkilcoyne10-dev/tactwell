"""Watch for it: "Basil, tell me when the internet bill email comes in" (or "when Dana replies").

A one-shot watch on a sender or subject word. When a matching real email arrives (never the demo inbox), one push
and one line on Today, then the watch ends. Watches show on Tasks and lapse after 14 days.
"""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

log = logging.getLogger(__name__)
KEY = "mail.watches"
DAYS = 14
_ASKS = [
    re.compile(r"^(?:tell|let) me(?: know)? when (?:the |an? |that )?(?P<term>.+?) (?:email|e-mail|message|mail|letter|reply)s? "
               r"(?:comes? in|arrives?|lands?|shows? up|gets? here)$", re.I),
    re.compile(r"^(?:tell|let) me(?: know)? when (?P<term>[\w .&'’-]+?) (?:replies|responds|writes back|emails me|"
               r"gets back to me|answers)$", re.I),
    re.compile(r"^(?:tell|let) me(?: know)? when i (?:get|hear) (?:an? )?(?:email|message|reply|back)?\s*(?:from|about) "
               r"(?:the )?(?P<term>.+)$", re.I),
    re.compile(r"^watch (?:for|out for) (?:an? |the )?(?:email|message|reply|mail) (?:from|about) (?:the )?(?P<term>.+)$", re.I),
]


def mentions(term: str, text: str) -> bool:
    """The name or word as a whole word: "Dana" is not in "confirmation", "VA" is not in "Nova"."""
    return bool(re.search(rf"(?<!\w){re.escape(term.strip())}(?:s|'s)?(?!\w)", text, re.I))


def parse(text: str) -> str | None:
    t = re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", text.strip(), flags=re.I)
    t = re.sub(r"\s+", " ", t).rstrip("?.! ")
    for rx in _ASKS:
        m = rx.match(t)
        if m:
            term = m.group("term").strip(" .'\"")
            if 2 <= len(term) <= 60 and term.lower() not in ("it", "that", "this", "one", "someone"):
                return term
    return None


class MailWatch:
    def __init__(self, db: Any, notifier: Any = None, time_fn: Any = time.time) -> None:
        self.db = db
        self.notifier = notifier
        self._time = time_fn
        self.also: Any = None  # another reader of new mail (cos/waiting.py)

    def list(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(KEY, "[]") or "[]")
        except json.JSONDecodeError:
            return []
        now = self._time()
        live = [w for w in data if isinstance(w, dict) and float(w.get("until") or 0) > now]
        if len(live) != len(data):
            self.db.set_setting(KEY, json.dumps(live))
        return live

    def add(self, term: str) -> dict[str, Any]:
        now = self._time()
        watch = {"id": f"w{int(now * 1000)}", "term": term, "since": now, "until": now + DAYS * 86400}
        watches = [w for w in self.list() if w["term"].lower() != term.lower()] + [watch]
        self.db.set_setting(KEY, json.dumps(watches[-20:]))
        return watch

    def remove(self, watch_id: str) -> bool:
        watches = self.list()
        kept = [w for w in watches if w["id"] != watch_id]
        self.db.set_setting(KEY, json.dumps(kept))
        return len(kept) != len(watches)

    def answer(self, text: str) -> str | None:
        term = parse(text)
        if term is None:
            return None
        self.add(term)
        return f"I'll tell you when an email from or about {term} comes in. I'll watch for two weeks."

    async def check(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """New inbox rows: any that match a watch fire it once (a push and a line on Today), then it ends."""
        if self.also is not None and rows:
            try:
                await self.also.check(rows)
            except Exception:  # noqa: BLE001 - one reader never blocks the other
                log.exception("waiting-on check failed")
        watches = self.list()
        if not watches or not rows:
            return []
        fired = []
        for w in watches:
            want = w["term"].lower()
            hit = next((r for r in rows if str(r.get("source") or "") not in ("fixture", "demo")
                        and mentions(want, f"{r.get('sender', '')} {r.get('sender_addr') or ''} "
                                              f"{r.get('subject', '')} {r.get('snippet', '')}")), None)
            if hit is None:
                continue
            sender = str(hit.get("sender") or "").split("<")[0].strip().strip('"') or "Someone"
            text = f"It's here: {sender} — {hit.get('subject') or '(no subject)'}"
            fired.append({"watch": w, "msg_id": hit.get("msg_id"), "text": text})
            self.remove(w["id"])
            if self.notifier is not None:
                try:
                    await self.notifier.notify("watch", text, speak=False, ref={"msg_id": hit.get("msg_id")})
                except Exception:  # noqa: BLE001
                    log.exception("watch notice failed")
        return fired
