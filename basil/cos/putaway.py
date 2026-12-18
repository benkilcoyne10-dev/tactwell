""""I put the passport in the desk drawer" is kept; "where's my passport" says it back. No model call.

Only a whole sentence naming a place ("in the", "under my"...) is taken, and a thing he never put away is left
to the model. Where things are is said only in private.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, Awaitable, Callable

KEY = "putaway.things"
MAX_THINGS = 100
_PUT = re.compile(r"^(?:basil[, ]+)?(?:remember (?:that )?)?i (?:just )?(?:put|left|stashed|hid) (?:the|my) "
                  r"(?P<thing>(?:[\w'-]+ ){0,2}[\w'-]+) (?P<where>(?:in|on|under|inside|behind|next to) (?:the|my) "
                  r"(?:[\w'#-]+ ){0,4}[\w'#-]+)$", re.I)
# without "I put", only things people lose: "the meeting is in the morning" is not a place
_IS = re.compile(r"^(?:basil[, ]+)?(?:remember (?:that )?)?(?:the|my) (?P<thing>(?:[\w'-]+ ){0,2}"
                 r"(?:passport|keys?|wallet|purse|glasses|sunglasses|charger|headphones|earbuds|certificate|checkbook|remote"
                 r"|license|title|social security card)) (?:is|are) (?P<where>(?:in|on|under|inside|behind|next to) "
                 r"(?:the|my) (?:[\w'#-]+ ){0,4}[\w'#-]+)$", re.I)
_WHERE = re.compile(r"^(?:basil[, ]+)?(?:where(?:'s| is| are) (?:the|my)|where did i (?:put|leave|stash|hide) (?:the|my)|what did i say about (?:the|my)) "
                    r"(?P<thing>(?:[\w'-]+ ){0,2}[\w'-]+)$", re.I)

_FORGET = re.compile(r"^(?:basil[, ]+)?forget (?:where (?:the|my) (?P<thing>(?:[\w'-]+ ){0,2}[\w'-]+?) (?:is|are)"
                     r"|where i (?:put|left|stashed|hid) (?:the|my) (?P<put>(?:[\w'-]+ ){0,2}[\w'-]+))$", re.I)


def _verb(thing: str) -> str:
    """"the keys are", "the passport is"."""
    last = thing.lower().split()[-1]
    return "are" if last.endswith("s") and not last.endswith(("ss", "us", "is", "ns")) else "is"


class PutAway:
    def __init__(self, clock: Any, db: Any, undo: Any = None) -> None:
        self.clock, self.db, self.undo = clock, db, undo
        self.private: Callable[[], Awaitable[bool]] | None = None

    def _load(self) -> dict[str, list[str]]:
        try:
            data = json.loads(self.db.get_setting(KEY, "") or "{}")
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        if not person:
            return None
        said = " ".join(text.replace("’", "'").split()).strip(" .?!")
        if m := _PUT.match(said) or _IS.match(said):
            thing, where = m["thing"].lower(), m["where"]
            old = self.db.get_setting(KEY)
            things = self._load()
            things.pop(thing, None)  # newest last, so the oldest drops first
            things[thing] = [where, self.clock.now().isoformat()]
            self.db.set_setting(KEY, json.dumps(dict(list(things.items())[-MAX_THINGS:])))
            if self.undo is not None:
                await self.undo.record_setting(KEY, old, f"note of where you put the {thing}")
            spot = re.sub(r"\bmy\b", "your", where, flags=re.I)  # no backslash inside f-string braces before 3.12
            return f"Got it: the {thing} {_verb(thing)} {spot}.", "put_away"
        if (m := _FORGET.match(said)) and (thing := (m["thing"] or m["put"]).lower()) in (things := self._load()):
            old = self.db.get_setting(KEY)
            del things[thing]
            self.db.set_setting(KEY, json.dumps(things))
            if self.undo is not None:
                await self.undo.record_setting(KEY, old, f"forgetting where the {thing} {_verb(thing)}")
            return f"Forgot where the {thing} {_verb(thing)}. Say undo to keep it.", "put_forgot"
        if not ((m := _WHERE.match(said)) and (saved := self._load().get(m["thing"].lower()))):
            return None
        if self.private is not None and not await self.private():
            return "Ask me that when it's just you, or from your phone.", "put_where"
        where, at = saved
        when, now = datetime.fromisoformat(at), self.clock.now()
        day = "today" if when.date() == now.date() else f"on {when:%A, %B} {when.day}"
        where = re.sub(r"\bmy\b", "your", where, flags=re.I)
        return f"You told me {day}: the {m['thing'].lower()} {_verb(m['thing'])} {where}.", "put_where"
