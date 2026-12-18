""""What did you just do?": the last thing Basil heard, what ran and what changed. No model call.

One turn, kept in memory only (a restart forgets it). Changes come from the undo journal, so they're the same
words "undo" would use. Heard words are personal: a shared station gets them only when ``private`` says so.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable

from ..autonomy.ladder import LOG_KEY
from .instant import _norm

_ASK = re.compile(r"^(?:what did you (?:just )?(?:do|hear|run|change)(?: just now)?|what did you just hear me say"
                  r"|what did you think i said|what did i (?:just )?(?:ask|say)(?: you)?)$", re.I)
_AGAIN = re.compile(r"^(?:repeat that|say (?:that|it) again|what did you (?:just )?say|come again)(?: please)?$", re.I)
_TODAY = re.compile(r"^what (?:(?:all )?did you do|have you (?:done|been doing))(?: for me)? (?P<day>today|yesterday)$", re.I)
_WHY = re.compile(r"^why (?:did(?:n't| not) (?:that|it|this) work|did (?:that|it|this) fail|(?:that|it) didn't work)$", re.I)
_DAY = r"(?:today|tonight|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
_FIX = re.compile(r"^no\b[, ]*(?P<meant>i (?:meant|said) )?(?:on )?(?P<word>[a-z']+)$", re.I)
_WAITING = re.compile(r'"status": "(?:pending|refused|not_confirmed)')


def _clip(text: str, limit: int = 160) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= limit else t[:limit].rsplit(" ", 1)[0] + "…"


def _error(result: Any) -> str:
    """The error a tool returned, out of its {"error": ...} wrapper when it has one."""
    try:
        data = json.loads(result)
        return str(data["error"] if isinstance(data, dict) and "error" in data else result)
    except (TypeError, ValueError):
        return str(result or "no reason given")


class LastTurn:
    def __init__(self, db: Any, clock: Callable[[], float]) -> None:
        self.db = db
        self.now = clock  # the undo journal's clock, so "changed since" compares like with like
        self.last: dict[str, Any] | None = None
        self.private: Callable[[], Awaitable[bool]] | None = None
        self.undo: Any = None
        self.redo: Callable[[str, bool], Awaitable[str | None]] | None = None  # instant answers only: none can send
        self._corrected = ""

    def record(self, heard: str, out: dict[str, Any], started: float) -> None:
        if any(rx.match(_norm(heard)) for rx in (_ASK, _WHY, _TODAY, _AGAIN)):
            return  # asking about the last turn doesn't become the last turn
        heard, self._corrected = self._corrected or heard, ""  # "no, Saturday" after "no, Friday" still works
        rows = self.db.execute("SELECT id, label FROM undo_journal WHERE ts >= ? ORDER BY id", (started,)).fetchall()
        self.last = {"heard": heard, "said": out.get("text") or "", "protocol": bool(out.get("protocol")),
                     "tools": out.get("tool_calls") or [], "changed": [r["label"] for r in rows], "ids": [r["id"] for r in rows]}

    def spoken(self) -> str:
        last = self.last
        if last is None:
            return "I haven't heard anything from you since I last started."
        parts = [f'I heard: "{_clip(last["heard"])}".']
        for call in last["tools"]:
            how = "failed" if not call.get("ok") else (
                "is waiting for your yes, or was refused" if _WAITING.search(str(call.get("result"))) else "ran")
            parts.append(f"{str(call.get('name')).replace('_', ' ').capitalize()} {how}.")
        if last["changed"]:
            parts.append("Changed: " + "; ".join(last["changed"]) + ".")
        if not last["tools"] and not last["changed"]:
            # an instant answer can save things the journal doesn't hold, so only a model turn may say "nothing ran"
            parts.append(("I answered it myself: " if last["protocol"] else "Nothing ran. I only answered: ")
                         + f'"{_clip(last["said"])}"')
        return " ".join(parts)

    def why(self) -> str | None:
        """What went wrong last turn, from its record only. None leaves a model turn with no failure to the model."""
        last = self.last
        if last is None:
            return "I haven't heard anything from you since I last started."
        heard, wrong = f'I heard: "{_clip(last["heard"])}".', []
        for call in last["tools"]:
            name = str(call.get("name")).replace("_", " ").capitalize()
            if not call.get("ok"):
                wrong.append(f"{name} failed: {_clip(_error(call.get('result'))).rstrip('.')}.")
            elif _WAITING.search(str(call.get("result"))):
                wrong.append(f"{name} is waiting for your yes, or was refused.")
        if wrong:
            return " ".join([heard, *wrong])
        return f'{heard} I answered: "{_clip(last["said"])}"' if last["protocol"] else None

    def fixes(self, text: str, heard: str) -> bool:
        """Will ``_fix`` take this? It redoes its own last instant action, which a redo may have renamed, so
        ``heard`` (the request the caller has in mind) is not compared."""
        m, last = _FIX.match(_norm(text)) or _FIX.match(" ".join(text.split()).strip(" .!?")), self.last
        if not m or last is None or not last["protocol"] or len(last["ids"]) != 1:
            return False
        heard = last["heard"]
        if re.fullmatch(_DAY, m["word"], re.I):
            return len(re.findall(rf"\b{_DAY}\b", heard, re.I)) == 1
        names = [w for w in re.findall(r"(?<=\s)[A-Z][a-z]+\b", heard) if w != "Basil" and not re.fullmatch(_DAY, w, re.I)]
        return bool(m["meant"]) and len(names) == 1  # "no, I meant Irma"

    async def _fix(self, text: str) -> str | None:
        """"No, Friday" / "no, I meant Dolores": undo the last instant action and do it again with that word."""
        m, last = _FIX.match(text), self.last
        if not m or last is None or not last["protocol"] or self.undo is None or self.redo is None:
            return None  # a model turn is in the conversation, so the model can correct it
        word, heard = m["word"], last["heard"]
        if re.fullmatch(_DAY, word, re.I):
            old = re.findall(rf"\b{_DAY}\b", heard, re.I)
        elif m["meant"]:  # a name: the one capitalised word after the first
            old = [w for w in re.findall(r"(?<=\s)[A-Z][a-z]+\b", heard)
                   if w != "Basil" and not re.fullmatch(_DAY, w, re.I)]
            word = word.capitalize()
        else:
            return None
        if len(old) != 1 or len(last["ids"]) != 1:
            return "I can't redo that one with a single word. Say the whole thing again."
        said = await self.undo.undo(last["ids"][0])
        if not said.get("undone"):
            return said["text"]
        fixed = re.sub(rf"\b{old[0]}\b", word, heard)
        done = await self.redo(fixed, True)
        if not done:
            return f'I took that back, but couldn\'t redo it. Say "{fixed}" again.'
        self._corrected = fixed
        return f"Changed {old[0]} to {word}. {done}"

    def today(self, day: str = "today") -> str:
        """What changed today or yesterday: the undo journal (undone ones left out) plus what he did on his own."""
        now = datetime.fromtimestamp(self.now())
        start = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=day == "yesterday")
        rows = self.db.execute("SELECT id, label FROM undo_journal WHERE ts >= ? AND ts < ? AND status != 'undone' "
                               "AND kind != 'blocked' ORDER BY id DESC",
                               (start.timestamp(), (start + timedelta(days=1)).timestamp())).fetchall()
        ids, did = {r["id"] for r in rows}, [r["label"] for r in rows]
        try:
            own = json.loads(self.db.get_setting(LOG_KEY, "[]") or "[]")
            did += [d["text"] for d in own if str(d.get("at", "")).startswith(start.date().isoformat())
                    and d.get("undo_id") not in ids]
        except (ValueError, TypeError, KeyError, AttributeError):
            pass  # a damaged log leaves the journal's list
        did = list(dict.fromkeys(str(x).rstrip(" .") for x in did))
        if not did:
            return ("I haven't logged any changes today." if day == "today"
                    else "I didn't log any changes yesterday.")
        more = f" And {len(did) - 5} more." if len(did) > 5 else ""
        return f"{day.capitalize()}: " + "; ".join(did[:5]) + "." + more

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        if person:
            fixed = await self._fix(text.strip(" .?!"))
            if fixed:
                return fixed, "correction"
        asked = text.strip(" .?!")
        why = bool(_WHY.match(asked))
        today = _TODAY.match(_norm(asked))
        again = bool(_AGAIN.match(_norm(asked)) and self.last and self.last["said"])  # nothing said: the model's
        if not person or not (why or today or again or _ASK.match(asked)):
            return None
        if self.private is not None and not await self.private():
            return "Ask me that when it's just you, or from your phone.", "last_turn"
        if again:
            return self.last["said"], "last_turn"
        said = self.today(today["day"].lower()) if today else self.why() if why else self.spoken()
        return (said, "last_turn") if said else None
