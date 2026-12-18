""""What's waiting on me?": only what the user can move right now, in one breath. Read-only, no model call.

Actions held for his yes, promises due within two days (and ones Basil asked to track), and new strangers on
Tactwell. What they are is said only in private; a shared speaker gets the count. Never a stranger's words.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Awaitable, Callable

DUE_DAYS = 2
_ASK = re.compile(r"^(?:basil[, ]+)?(?:what(?:'s| is) (?:waiting (?:on|for) me|waiting on my yes)|"
                  r"what are you (?:still )?waiting on(?: me for)?|(?:is )?anything waiting (?:on|for) me|"
                  r"what do you need from me|what needs me)(?: right now)?$", re.I)


class OnMe:
    def __init__(self, clock: Any, confirmations: Any, loops: Any, promises: Any, growth: Any) -> None:
        self.clock, self.confirmations, self.loops = clock, confirmations, loops
        self.promises, self.growth = promises, growth
        self.private: Callable[[], Awaitable[bool]] | None = None

    def items(self) -> list[str]:
        now = self.clock.now()
        out = [f"your yes on: {p.description}" for p in self.confirmations.list_pending()]
        for lp in self.loops.list("open"):
            if lp.get("direction") != "i_owe":
                continue
            try:
                left = (date.fromisoformat(str(lp.get("due") or "")[:10]) - now.date()).days
            except ValueError:
                continue
            if left > DUE_DAYS:
                continue
            when = ("past its date" if left < 0 else "due today" if left == 0 else
                    "due tomorrow" if left == 1 else "due in 2 days")
            out.append(f"{lp['what']}, {when}")
        out += [f"whether to track: {p['what']}" for p in self.promises.pending()]
        out += [c["text"] for c in self.growth.heads_up(now) if c["key"].startswith(("github:issue", "github:comment"))]
        return [" ".join(str(i).split()).rstrip(" .") for i in out]

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        if not person or not _ASK.match(" ".join(text.replace("’", "'").split()).strip(" .?!")):
            return None
        items = self.items()
        if not items:
            return "Nothing's waiting on you.", "on_me"
        count = f"{len(items)} thing{'' if len(items) == 1 else 's'}"
        if self.private is not None and not await self.private():
            return f"{count} waiting on you. Ask when it's just you, or from your phone.", "on_me"
        more = f" And {len(items) - 5} more." if len(items) > 5 else ""
        return f"{count} waiting on you. " + " ".join(f"{i[:1].upper()}{i[1:]}." for i in items[:5]) + more, "on_me"
