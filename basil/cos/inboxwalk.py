"""Inbox by voice: "Basil, go through my inbox" walks Needs you one suggestion at a time.

Basil reads who it's from, the summary and his suggested step, then the user says:
  * "approve" (or "yes", "do it")   -> the step runs through ``InboxAgent.decide`` like a tap on Approve. A draft
                                       reply is only handed back (Needs you keeps it); nothing is ever sent from here;
  * "skip" (or "no", "dismiss")     -> that suggestion is dismissed;
  * "later" (or "next", "pass")     -> left in Needs you untouched, on to the next one;
  * "read it"                       -> the email itself (``MailReader.read``), then the same question again;
  * "repeat"                        -> the current one again;
  * "stop" (or "done", "that's it") -> ends it with a tally.

No model call: the summaries and suggestions were made when the mail was triaged. Only a person (chat, voice, HUD)
can start or answer a walk; anything else the user says while it's open falls through to the rest of Basil, and the walk
lapses after five quiet minutes.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any

log = logging.getLogger(__name__)

IDLE_S = 300.0

_START = re.compile(r"^(?:let'?s )?(?:go|walk|run) (?:me )?through (?:my |the )?(?:inbox|e-?mails?|mail|needs you)"
                    r"|^(?:let'?s )?do (?:my |the )?inbox|^inbox (?:by voice|walk(?:through)?)$"
                    r"|^walk me through (?:my |the )?(?:inbox|e-?mails?|mail)")
_CMDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("stop", re.compile(r"^(?:stop|done|i'?m done|that'?s (?:it|enough|all)|end|quit|enough|cancel|finish)$")),
    ("read", re.compile(r"^(?:read (?:it|me (?:it|the email|that))|read the (?:email|whole thing)|what does it say)$")),
    ("repeat", re.compile(r"^(?:repeat|say (?:that|it) again|again|what was that)$")),
    ("approve", re.compile(r"^(?:approve(?: it)?|yes|yeah|yep|do it|go ahead|ok(?:ay)?|sure|accept)$")),
    ("skip", re.compile(r"^(?:skip(?: it)?|no|nope|dismiss(?: it)?|drop it|reject)$")),
    ("later", re.compile(r"^(?:later|next|pass|not now|leave it|save it for later)$")),
)
_BARE = {"yes", "yeah", "yep", "ok", "okay", "sure", "go ahead", "do it", "no", "nope"}
_KIND_WORDS = {"plan_step": "add a plan step", "complete_step": "mark a plan step done", "open_loop": "track an open loop",
               "reminder": "set a reminder", "draft_reply": "draft a reply"}


def _norm(text: str) -> str:
    t = re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", text.strip().lower())
    t = re.sub(r"[^\w' ]+", " ", t)
    t = re.sub(r"\b(please|thanks|thank you)\b", "", t)
    return " ".join(t.split())


def is_start(text: str) -> bool:
    return bool(_START.search(_norm(text)))


def command(text: str) -> str | None:
    t = _norm(text)
    for name, pat in _CMDS:
        if pat.match(t):
            return name
    return None


def _sender(item: dict[str, Any]) -> str:
    return re.sub(r"\s*<[^>]+>", "", str(item.get("sender") or "")).strip('" ') or "someone"


class InboxWalk:
    def __init__(self, inbox: Any, reader: Any = None, time_fn: Any = time.monotonic, busy_fn: Any = None) -> None:
        self.inbox, self.reader, self._time, self.busy_fn = inbox, reader, time_fn, busy_fn
        self.active = False
        self.current: tuple[str, int] | None = None  # (msg_id, proposal id)
        self.passed: set[tuple[str, int]] = set()
        self.tally = {"approved": 0, "skipped": 0, "later": 0}
        self._last = 0.0
        self.asked = False  # the walk's own question is the last thing said: only then does a bare yes or no answer it

    # ------------------------------------------------------------------ queue
    def _queue(self) -> list[tuple[dict[str, Any], dict[str, Any]]]:
        out = []
        for item in self.inbox.pending():
            for p in item.get("proposals") or []:
                if p.get("status") == "pending" and (item["msg_id"], int(p["id"])) not in self.passed:
                    out.append((item, p))
        return out

    def _present(self, lead: str = "") -> str:
        queue = self._queue()
        if not queue:
            return self._finish(lead + ("That's everything in Needs you." if self.tally != {"approved": 0, "skipped": 0,
                                                                                            "later": 0} or lead else
                                        "Needs you is empty. Nothing to go through."))
        item, p = queue[0]
        self.current = (item["msg_id"], int(p["id"]))
        self.asked = True
        left = len(queue)
        what = str(item.get("summary") or item.get("subject") or "no summary").strip().rstrip(".")
        step = str(p.get("title") or "").strip().rstrip(".")
        kind = _KIND_WORDS.get(str(p.get("type")), "take a step")
        count = f"{left} to go. " if left > 1 else "Last one. "
        return (f"{lead}{count}From {_sender(item)}: {what}. I'd {kind}: {step}. "
                "Approve, skip, later, or read it?")

    def _finish(self, lead: str) -> str:
        t = self.tally
        self.active, self.current = False, None
        bits = [f"{t['approved']} approved" if t["approved"] else "", f"{t['skipped']} skipped" if t["skipped"] else "",
                f"{t['later']} left for later" if t["later"] else ""]
        bits = [b for b in bits if b]
        return (lead + (" " + ", ".join(bits) + "." if bits else "")).strip()

    # ------------------------------------------------------------------ turns
    def start(self) -> str:
        self.active, self.current, self.passed = True, None, set()
        self.tally = {"approved": 0, "skipped": 0, "later": 0}
        self._last = self._time()
        n = len(self._queue())
        if not n:
            self.active = False
            return "Needs you is empty. Nothing to go through."
        lead = f"{n} suggestion{'s' if n != 1 else ''} waiting. Say stop any time. "
        return self._present(lead)

    async def answer(self, text: str, source: str) -> str | None:
        from .hold import PERSON

        if source not in PERSON:
            return None
        if is_start(text):
            return self.start()
        if not self.active:
            return None
        if self._time() - self._last > IDLE_S:
            self.active, self.current = False, None
            return None
        cmd = command(text)
        if cmd is None:
            self.asked = False  # The user moved on: Basil's newer reply may ask something of its own
            return None  # something else: the rest of Basil handles it; the walk stays open
        said = _norm(text)
        if (said in _BARE or said.startswith(("cancel", "never"))) and self.busy_fn is not None and self.busy_fn():
            self.asked = False
            return None  # a yes, no or cancel while a confirmation is pending belongs to that confirmation
        if said in _BARE and not self.asked:
            return None  # "sure" to that newer question never approves the step from before
        self._last = self._time()
        if cmd == "stop":
            return self._finish("Stopped.")
        if self.current is None:
            return self._present()
        msg_id, pid = self.current
        item = self.inbox.get(msg_id)
        prop = next((p for p in (item or {}).get("proposals") or [] if int(p["id"]) == pid), None)
        if item is None or prop is None or prop.get("status") != "pending":
            self.passed.add((msg_id, pid))
            return self._present("That one's already handled. ")
        if cmd == "repeat":
            return self._present()
        if cmd == "read":
            if self.reader is None:
                return "I can't open the email itself right now. Approve, skip or later?"
            body = await self.reader.read({**item, "updated_at": None})  # inbox.get already moved "tomorrow" to today
            return f"{body} ... Approve, skip, or later?"
        if cmd == "later":
            self.passed.add((msg_id, pid))
            self.tally["later"] += 1
            return self._present("Left it. ")
        if cmd == "skip":
            await self.inbox.decide(msg_id, pid, False)
            self.tally["skipped"] += 1
            return self._present("Dismissed. ")
        # approve
        try:
            out = await self.inbox.decide(msg_id, pid, True)
        except Exception as exc:  # noqa: BLE001 - say why and leave it for the HUD
            log.info("inbox walk: approve failed: %s", exc)
            self.passed.add((msg_id, pid))
            self.tally["later"] += 1
            return self._present(f"I couldn't do that one ({exc}); it's still in Needs you. ")
        self.tally["approved"] += 1
        if prop.get("type") == "draft_reply":
            lead = "The draft's in Needs you; nothing was sent. Read it there and send it yourself if it's right. "
        else:
            result = (out or {}).get("proposal", {}).get("result") or {}
            lead = "Done, reminder set. " if "reminder_id" in result else "Done. "
        return self._present(lead)

    def snapshot(self) -> dict[str, Any]:
        return {"active": self.active, "current": list(self.current) if self.current else None,
                "tally": dict(self.tally), "left": len(self._queue()) if self.active else 0}
