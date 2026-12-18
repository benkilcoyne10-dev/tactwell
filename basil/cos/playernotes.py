"""Player notes: the user's private development notes on each athlete they coach.

"player note for Jake: work on his left hand" keeps it; "player notes for Jake" reads them back; "who do I have
player notes on?" lists the names. No model call, and the notes are on no card, brief, heads-up or model tool, so a
shared screen never shows them on its own. Reading them is refused out loud (voice) and while guest mode is on.
"""
from __future__ import annotations

import re
import time
from datetime import datetime
from typing import Any, Callable

from .hold import REQUEST_SOURCE

SCHEMA = """
CREATE TABLE IF NOT EXISTS player_notes(
    id INTEGER PRIMARY KEY,
    player TEXT NOT NULL,
    note TEXT NOT NULL,
    created_at REAL NOT NULL
);
"""
_LEAD = r"^(?:(?:hey |ok |okay )?basil[, ]+)?(?:please )?"
_NAME = r"(?P<name>[a-z][a-z'.-]*(?: [a-z][a-z'.-]*)?)"
_ADD = re.compile(_LEAD + r"(?:add (?:a )?)?player (?:note|goal) (?:for|on|about) " + _NAME + r"\s*[:,]\s*(?P<note>.{3,400})$",
                  re.I | re.S)
_READ = re.compile(_LEAD + r"(?:(?:show|read)(?: me)? |what are )?(?:my |the )?player (?:notes|goals) "
                   r"(?:for|on|about) " + _NAME + r"[?.!]*$", re.I)
_WHO = re.compile(_LEAD + r"(?:who do i have player notes (?:on|for)|(?:list |show )?(?:my )?player notes)[?.!]*$", re.I)


class PlayerNotes:
    def __init__(self, db: Any, clock: Any, guests: Callable[[], bool] = lambda: False) -> None:
        self.undo: Any = None  # set by the app
        self.db, self.clock, self.guests = db, clock, guests
        db.conn.executescript(SCHEMA)

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        t = " ".join(str(text or "").replace("’", "'").split())
        if not person:
            return None
        if m := _ADD.match(t):
            name = m.group("name").title()
            cur = self.db.execute("INSERT INTO player_notes(player, note, created_at) VALUES(?,?,?)",
                                  (name, m.group("note").strip(), time.time()))
            if self.undo is not None:  # no name or words in the label: "what can I undo?" is said aloud
                await self.undo.record("row", "private player note",
                                       {"table": "player_notes", "where": {"id": cur.lastrowid}}, source="voice")
            return f"Noted for {name}. Kept private.", "player_notes"
        read, who = _READ.match(t), _WHO.match(t)
        if not (read or who):
            return None
        if self.guests():
            return "Player notes stay hidden while guest mode is on.", "player_notes"
        if REQUEST_SOURCE.get() == "voice":
            return "Player notes are private, so I won't read them out. Type the question instead.", "player_notes"
        if who:
            names = [r["player"] for r in self.db.query("SELECT DISTINCT player FROM player_notes ORDER BY player")]
            said = f"Player notes on: {', '.join(names)}." if names else \
                'No player notes yet. Say "player note for Jake: work on his left hand".'
            return said, "player_notes"
        name = read.group("name").title()
        rows = self.db.query("SELECT note, created_at FROM player_notes WHERE player=? ORDER BY created_at DESC, id DESC "
                             "LIMIT 20", (name,))
        if not rows:
            return f"No player notes for {name} yet.", "player_notes"
        tz = self.clock.now().tzinfo
        said = "\n".join(f"- {datetime.fromtimestamp(r['created_at'], tz):%b %d}: {r['note']}" for r in rows)
        return f"{name}:\n{said}", "player_notes"
