"""One-time action tokens for buttons on phone notifications ("Done", "Snooze 1 h").

A service worker can't read the HUD's API token, so each notification button carries its own token instead:
random, single-use, expiring (24 h by default) and bound to exactly one action on one item. Only an allow-list
of small, reversible, inward-facing actions can ever be minted:

* ``plan_done``: mark a Fresh Start plan step done
* ``reminder_done``: a reminder that rang isn't said again
* ``reminder_snooze``: push a reminder later
* ``loop_close``: close an open loop
* ``liberty_undo``: undo one thing Basil did on his own ("I've taken the liberty… Undo?"); an undo never
  unlocks, opens or disarms anything
* ``confirm_cancel``: cancel a pending unlock/open (cancelling only ever keeps the house shut; confirming
  is never a token: the Confirm button opens the HUD's confirm sheet)

Never anything that sends, pays, deletes, or touches locks, alarms or the garage: those always open the HUD,
where the confirmation gate applies. ``POST /api/push/act/{token}`` runs a token (the auth middleware lets only
that route through on the token alone), and hud/public/sw.js calls it when a notification button is tapped.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import time
from typing import Any

KEY = "push.action_tokens"
ALLOWED = {"plan_done", "reminder_done", "reminder_snooze", "loop_close", "confirm_cancel", "liberty_undo"}
TTL_S = 24 * 3600
MAX_TOKENS = 200


def _stored(token: str) -> str:
    """Only a hash of each token is kept (secrets at rest): the database or a backup can't be used to tap a button."""
    return "h:" + hashlib.sha256(str(token).encode("utf-8")).hexdigest()


class ActionTokens:
    def __init__(self, db: Any, time_fn: Any = time.time) -> None:
        self.db = db
        self._time = time_fn

    def _load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(KEY, "{}") or "{}")
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            return {}

    def _save(self, data: dict[str, Any]) -> None:
        now = self._time()
        live = {k: v for k, v in data.items() if v.get("exp", 0) > now}
        newest = sorted(live.items(), key=lambda kv: kv[1].get("exp", 0))[-MAX_TOKENS:]
        self.db.set_setting(KEY, json.dumps(dict(newest)))

    def mint(self, kind: str, ref: str | int, ttl_s: int = TTL_S, **extra: Any) -> str:
        if kind not in ALLOWED:
            raise ValueError(f"{kind!r} can't be done from a notification")
        token = secrets.token_urlsafe(18)
        data = self._load()
        data[_stored(token)] = {"kind": kind, "ref": str(ref), "exp": self._time() + max(60, min(int(ttl_s), 7 * 86400)),
                                **{k: v for k, v in extra.items() if isinstance(v, (str, int, float))}}
        self._save(data)
        return token

    def use(self, token: str) -> dict[str, Any] | None:
        """The action this token stands for, consumed (a second tap, or an expired token, gets None)."""
        data = self._load()
        if not token:
            return None
        # by its hash; a token minted before hashing was stored as itself (those expire within a day). A stored
        # hash is never a token: anyone who reads the database or a backup would have it
        item = data.pop(_stored(token), None)
        if item is None and not str(token).startswith("h:"):
            item = data.pop(str(token), None)
        self._save(data)
        if item is None or item.get("exp", 0) <= self._time() or item.get("kind") not in ALLOWED:
            return None
        return {k: v for k, v in item.items() if k != "exp"}


ACT_PATH = "/api/push/act/"
LATER = {"action": "later", "title": "Not now", "url": ""}  # closes the notification, nothing else


def buttons_for(kind: str, ref: dict[str, Any] | None, tokens: ActionTokens) -> list[dict[str, str]]:
    """The (at most two) buttons a notification gets, each with its own one-time URL.

    Only notices that are about one specific thing get buttons: a fired reminder (done, or again in an hour), the
    daily next Fresh Start step (done, not now), a single open loop (close, not now). Everything else just opens the HUD."""
    ref = ref or {}
    out: list[dict[str, str]] = []
    if kind == "reminder" and ref.get("reminder_id") is not None:
        tok = tokens.mint("reminder_done", ref["reminder_id"])
        out.append({"action": "done", "title": "✓ Done", "url": ACT_PATH + tok})
        tok = tokens.mint("reminder_snooze", ref["reminder_id"], minutes=60)
        out.append({"action": "snooze60", "title": "Not now (1 h)", "url": ACT_PATH + tok})
    elif kind == "fresh_start" and ref.get("plan_key"):
        tok = tokens.mint("plan_done", ref["plan_key"])
        out.append({"action": "done", "title": "✓ Done", "url": ACT_PATH + tok})
        out.append(LATER)
    elif kind in ("liberty", "anomaly") and ref.get("undo_id") is not None:  # "I've taken the liberty… Undo?"
        tok = tokens.mint("liberty_undo", ref["undo_id"])
        out.append({"action": "undo", "title": "Undo", "url": ACT_PATH + tok})
    elif ref.get("loop_id") is not None:
        tok = tokens.mint("loop_close", ref["loop_id"])
        out.append({"action": "close", "title": "✓ Done", "url": ACT_PATH + tok})
        out.append(LATER)
    return out[:2]


async def perform(basil: Any, action: dict[str, Any]) -> str:
    """Run a token's action and say, in a few words, what happened (shown as a quiet notification)."""
    kind, ref = action.get("kind"), str(action.get("ref", ""))
    if kind == "plan_done":
        item = await basil.fresh.mark(ref, "done")
        nxt = basil.fresh.next()
        return f"Done: {item['title']}." + (f" Next: {nxt['title']}." if nxt else " That was the last one.")
    if kind == "reminder_done":
        return f"Done: {basil.reminders.settle(int(ref))['text']}."
    if kind == "reminder_snooze":
        minutes = int(action.get("minutes") or 60)
        new = basil.reminders.snooze(int(ref), minutes)
        return f"Snoozed: {new['text']} at {new['due'][11:16]}."
    if kind == "loop_close":
        loop = await basil.loops.close(int(ref), "closed")
        return f"Closed: {loop.get('what', 'that loop') if isinstance(loop, dict) else 'that loop'}."
    if kind == "confirm_cancel":
        pending = {a.id: a.description for a in basil.confirmations.list_pending()}
        if not basil.confirmations.cancel(ref):
            return "Nothing to cancel: that request already ran out or was handled."
        return f"Cancelled: {pending.get(ref, 'that request')}. Nothing changed."
    if kind == "liberty_undo":  # an undo only ever reverses; it never unlocks, opens or disarms (undo.py)
        return str((await basil.undo.undo(int(ref)))["text"])
    raise ValueError("that action can't be done from a notification")
