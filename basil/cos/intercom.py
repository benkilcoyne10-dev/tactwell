"""Station intercom: "tell the living room dinner's ready" (or "tell everyone") says it aloud, with no model call."""
from __future__ import annotations

import re
from typing import Any, Awaitable, Callable

_ASK = r"(?:intercom(?: to)?|tell|announce (?:to|in)) (?:the )?(?P<room>{rooms})[,:]?(?: that| saying)? (?P<msg>.+)"
# every speaker. A bare "announce" needs "that" or a colon: "announce my news on Facebook" is not for the speakers
_ALL = re.compile(r"(?:(?:(?:tell|intercom(?: to)?|announce to) (?:everyone|everybody|the (?:whole )?house))[,:]?(?: that| saying)?"
                  r"|announce(?: that|:)) (?P<msg>(?!(?:on|at|in|from|who)\b).+)", re.I)
_NOT_A_MESSAGE = re.compile(r"(?:about|what|how|why|if|whether|the story)\b", re.I)  # "tell the office about ..."


class Intercom:
    def __init__(self, rooms: Callable[[], Awaitable[list[str]]],
                 say: Callable[[str, str | None], Awaitable[dict[str, Any]]]) -> None:
        self.rooms = rooms
        self.say = say

    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        if not person or not re.match(r"(?:intercom|tell|announce)\b", t, re.I):
            return None
        m = _ALL.fullmatch(t)
        if m:
            msg = re.sub(r"^to ", "", m.group("msg").strip(), flags=re.I)
            if not msg or _NOT_A_MESSAGE.match(msg):
                return None
            result = await self.say(msg[0].upper() + msg[1:], None)  # no room is every speaker
            return ("Told everyone." if result.get("spoken") else "Nothing could play that."), "intercom"
        names = {r.replace("_", " ").lower(): r for r in await self.rooms()}
        if not names:
            return None
        longest = sorted(names, key=len, reverse=True)
        m = re.fullmatch(_ASK.format(rooms="|".join(map(re.escape, longest))), t, re.I)
        if not m:
            return None
        msg = re.sub(r"^to ", "", m.group("msg").strip(), flags=re.I)
        if not msg or _NOT_A_MESSAGE.match(msg):
            return None
        name = m.group("room").lower()
        result = await self.say(msg[0].upper() + msg[1:], names[name])
        if not result.get("spoken"):
            return f"Nothing in the {name} could play that.", "intercom"
        return f"Told the {name}.", "intercom"
