"""One conversation everywhere: phone voice, HUD chat and the wall stations share one thread.

Each surface keeps its own brain conversation (so a spoken turn stays fast and every prompt cache stays
valid), but they are one conversation to the user. Every person turn is already logged in ``episodes``; this
module reads that log across the shared sessions:

* ``console``         the HUD chat (phone, PC or a wall tablet's chat)
* ``voice:phone``     the Basil phone app (Hey Basil, in the truck)
* ``voice:<station>`` a wall tablet (``voice:upstairs``) or the PC's own mic (``voice:living_room``)

Two things come out of it:

1. ``context_line(session)``: what the user and Basil said on the *other* surfaces since this surface's last turn,
   added to the turn's live context, so "add that to the list" on the wall knows what "that" was in the truck.
   Turns already carried into a conversation aren't sent again (only what's newer than its last turn).
2. ``recent()``: the last few hours of the shared thread for the HUD, so a wall tablet or a phone that just
   woke up opens on the same conversation instead of an empty chat (``/api/thread``).

Background sessions (briefing, autonomous, inbox) and ``zz-test`` traffic never join the thread.
"""
from __future__ import annotations

import json
from typing import Any

from ..security import mask_pin

SHARED_PREFIX = "voice:"
CHAT = "console"
WINDOW_H = 6       # how far back another surface's turns still count as "the same conversation"
CONTEXT_TURNS = 8  # at most this many turns from elsewhere ride along with one turn
CLIP = 300         # characters per turn in the context line


def is_shared(session: str) -> bool:
    s = str(session or "")
    return s == CHAT or (s.startswith(SHARED_PREFIX) and len(s) > len(SHARED_PREFIX))


def surface(session: str) -> str:
    """Where a turn happened, in the user's words: "chat", "phone", "upstairs tablet", "PC mic"."""
    s = str(session or "")
    if s == CHAT:
        return "chat"
    room = s[len(SHARED_PREFIX):] if s.startswith(SHARED_PREFIX) else s
    if room == "phone":
        return "phone"
    if room in ("living_room", ""):
        return "PC mic"
    name = room.replace("_", " ").replace("-", " ")
    return name if "tablet" in name.split() else f"{name} tablet"  # the app's station "tablet" is just "tablet"


def _clip(text: str, n: int = CLIP) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


class Thread:
    def __init__(self, db: Any, clock: Any, time_fn: Any = None) -> None:
        """``time_fn`` is the episode log's own clock (MemoryStore._time), so the window lines up with how turns
        were stamped even while the simulator's clock is shifted; ``clock`` only gives the time zone."""
        self.db = db
        self.clock = clock
        self.time_fn = time_fn

    def _now(self) -> float:
        return float(self.time_fn()) if self.time_fn is not None else self.clock.now().timestamp()

    def _rows(self, since: float, limit: int) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT id, ts, session, role, content, meta FROM episodes WHERE ts >= ? AND role IN ('user','assistant') "
            "AND (session = ? OR session LIKE ?) ORDER BY id DESC LIMIT ?",
            (since, CHAT, SHARED_PREFIX + "%", int(limit)))
        return [r for r in reversed(rows) if is_shared(r["session"]) and str(r["content"] or "").strip()]

    def recent(self, hours: float = 12, limit: int = 30) -> list[dict[str, Any]]:
        """The shared thread, oldest first: who said what, where and when (for the HUD)."""
        since = self._now() - max(0.5, float(hours)) * 3600
        out = []
        for r in self._rows(since, max(1, min(int(limit), 200))):
            try:
                meta = json.loads(r.get("meta") or "{}")
            except ValueError:
                meta = {}
            out.append({"id": r["id"], "ts": r["ts"], "session": r["session"], "surface": surface(r["session"]),
                        "role": "you" if r["role"] == "user" else "basil", "text": mask_pin(str(r["content"])),
                        "voice": str(r["session"]).startswith(SHARED_PREFIX),
                        **({"source": meta["source"]} if isinstance(meta, dict) and meta.get("source") else {})})
        return out

    def elsewhere(self, session: str, hours: float = WINDOW_H, limit: int = CONTEXT_TURNS) -> list[dict[str, Any]]:
        """Turns on the other surfaces that this session hasn't seen yet (newer than its own last turn)."""
        if not is_shared(session):
            return []
        since = self._now() - hours * 3600
        mine = self.db.one("SELECT MAX(ts) AS ts FROM episodes WHERE session = ?", (session,))
        if mine and mine.get("ts"):
            since = max(since, float(mine["ts"]))
        rows = [r for r in self._rows(since, 200) if r["session"] != session and float(r["ts"]) > since]
        return rows[-limit:]

    def context_line(self, session: str) -> str:
        rows = self.elsewhere(session)
        if not rows:
            return ""
        from datetime import datetime

        from ..brain.taint import fence_context

        tz = self.clock.now().tzinfo
        parts = []
        for r in rows:
            at = " " + datetime.fromtimestamp(float(r["ts"]), tz).strftime("%I:%M %p").lstrip("0")
            who = "the user" if r["role"] == "user" else "you"
            said = _clip(r["content"])
            if r["role"] != "user":  # an earlier reply can repeat a mail or an invite: other people's words
                said = fence_context(said)
            parts.append(f"[{surface(r['session'])}{at}] {who}: {said}")
        return ("Same conversation, earlier on the user's other devices (it's one thread to him: carry it on, resolve "
                "'that'/'it' from here, don't recap it unless asked): " + " | ".join(parts))
