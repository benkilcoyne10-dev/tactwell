"""The autonomy ladder: per category, the user sets how far Basil goes on his own.

* ``ask``: Basil proposes and waits for the user's yes.
* ``tell``: Basil does it and tells the user right away.
* ``do``: Basil just does it; it lands in the "done on my own" log, no ping.

Categories the user can move: adding events they ask for, saving drafts in their Gmail, calendar holds, reminders, drafts, house scenes (lights and scenes), safe house steps
(close the garage, lock a door, light on: the reactor's steps), and staff work.

The gates that never move, whatever the user says to the ladder: unlocking a door, opening the garage or a door,
disarming an alarm, anything with money, and sending anything on his behalf. Those stay behind the confirmation
gate in ``security.py`` (and ``tools/house.py``, ``hal/homeassistant.py``); the ladder refuses to raise them and
reports them as fixed. Only the user (a person source) changes a level; an autonomous, scheduled, skill or staff
source can read the ladder but never move it.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any

from ..security import PERSON_SOURCES

KEY = "autonomy.ladder"
LOG_KEY = "autonomy.ladder.done"
LOG_KEEP = 60
UNDONE_KEY = "autonomy.ladder.undone"
UNDO_DAYS = 30      # two of his undos in one category inside this: that category asks first
LEVELS = ("ask", "tell", "do")
LEVEL_WORDS = {"ask": "asks first", "tell": "does it and tells you", "do": "just does it"}

CATEGORIES: dict[str, dict[str, Any]] = {
    # both start at "ask" and reach outside this app, so each has its own line: raising another one never widens these
    "calendar_adds": {"name": "adding events you ask for (undo takes one back)", "default": "ask",
                      "words": r"calendar (adds?|additions?)|adding (calendar )?events"},
    "mail_drafts": {"name": "saving drafts in your Gmail", "default": "ask", "words": r"(gmail|mail|email) drafts?"},
    "calendar_holds": {"name": "calendar holds", "default": "ask", "words": r"calendar|holds?|events?"},
    "reminders": {"name": "reminders", "default": "tell", "words": r"reminders?"},
    "drafts": {"name": "drafts", "default": "tell", "words": r"drafts?|replies"},
    "house_scenes": {"name": "house scenes", "default": "ask", "words": r"scenes?|lights?|lighting"},
    "safe_house_steps": {"name": "safe house steps (close the garage, lock a door, light on)", "default": None,
                         "words": r"safe (house )?steps?|garage clos\w*|locking|lock(ing)? up"},
    "staff_work": {"name": "staff work", "default": "tell", "words": r"staff|agents?"},
}

# never on the ladder: these always wait for the user's explicit yes behind the confirmation gate
FIXED: dict[str, str] = {
    "unlock": "unlocking a door",
    "open": "opening the garage or a door",
    "disarm": "disarming an alarm",
    "money": "spending or moving money",
    "send": "sending anything on your behalf",
}
FIXED_WORDS = re.compile(r"\b(unlock\w*|open\w*|disarm\w*|alarms?|money|pay\w*|purchas\w*|buy\w*|spend\w*|"
                         r"send\w*|emails?|messages?|texts?|post\w*)\b", re.I)

HARD = re.compile(r"\b(unlock\w*|open\w*|disarm\w*|alarms?|money|pay\w*|purchas\w*|buy\w*|spend\w*)\b", re.I)
_LEVEL_SAID = (("do", re.compile(r"\bjust (do|handle)\b|\bjust-do\b|\bwithout asking\b|\bon your own\b(?!\?)|\bdon'?t (ask|tell)\b", re.I)),
               ("tell", re.compile(r"\b(do and tell|do-and-tell|tell me after|and tell me|let me know after)\b",
                                   re.I)),
               ("ask", re.compile(r"\b(ask( me)?( first)?|check with me|wait for (me|my yes))\b", re.I)))
# "don't add events without asking" asks for less on his own, not more ("don't ask, ..." is not this)
_NEGATED = re.compile(r"\b(don['’]?t|do not|never|not|stop|quit)\b(?!\s+(ask|tell)\b)[^,.;:!?]*?"
                      r"\b(without asking|on your own|just (do|handle))", re.I)
_QUESTION = re.compile(r"^\W*(basil\W+)?(what|why|how|which|when|did|does|do you|are you|have you|can you|could you|"
                       r"will you|would you)\b", re.I)
_SET = re.compile(r"\b(autonomy|ladder|on your own|without asking|ask (me )?first|do and tell|do-and-tell|just-do|"
                  r"tell me after)\b", re.I)
_READ = re.compile(r"\b(what can you do on your own|autonomy ladder|your autonomy|what do you do without asking|"
                   r"what did you do on your own|done on your own)\b", re.I)


def _reactor_level(policy: str) -> str:
    return {"act": "tell", "off": "ask"}.get(str(policy), "ask")


_AGAIN = re.compile(r"^\W*(?:basil\W+)?(?:you can )?go ahead on your own again(?:\W+please)?\W*$", re.I)


class AutonomyLadder:
    def __init__(self, db: Any, clock: Any = None, reactor_policy: str = "suggest") -> None:
        self.db = db
        self.clock = clock
        self.reactor_policy = reactor_policy

    # ------------------------------------------------------------------ reading
    def _saved(self) -> dict[str, str]:
        try:
            data = json.loads(self.db.get_setting(KEY, "{}") or "{}")
        except ValueError:
            return {}
        return {k: v for k, v in data.items() if k in CATEGORIES and v in LEVELS} if isinstance(data, dict) else {}

    def _default(self, category: str) -> str:
        d = CATEGORIES[category]["default"]
        return d if d else _reactor_level(self.reactor_policy)

    def level(self, category: str) -> str:
        """The level for a category. Anything not on the ladder (a fixed gate, or unknown) is always "ask"."""
        if category not in CATEGORIES:
            return "ask"
        return self._saved().get(category) or self._default(category)

    def explicit(self, category: str) -> str | None:
        return self._saved().get(category)

    def may_act(self, category: str) -> bool:
        return self.level(category) in ("tell", "do")

    def should_tell(self, category: str) -> bool:
        return self.level(category) != "do"

    def status(self) -> dict[str, Any]:
        return {"levels": [{"key": k, "name": c["name"], "level": self.level(k), "means": LEVEL_WORDS[self.level(k)],
                            "set_by_owner": k in self._saved()} for k, c in CATEGORIES.items()],
                "fixed": [{"key": k, "name": v, "level": "ask", "means": "always waits for your yes"}
                          for k, v in FIXED.items()],
                "done_on_my_own": self.done()[:10]}

    def context_line(self) -> str:
        """For the brain's per-turn context: how far to go on anything done unasked, and the gates that don't move."""
        levels = ", ".join(f"{k}={self.level(k)}" for k in CATEGORIES)
        return (f"autonomy ladder for anything you do unasked (ask = propose and wait, tell = do it and say so, "
                f"do = do it quietly): {levels}; always the user's yes: {', '.join(FIXED.values())}")

    # ------------------------------------------------------------------ changing (the user only)
    def set_level(self, category: str, level: str, source: str) -> dict[str, Any]:
        if source not in PERSON_SOURCES:
            raise PermissionError("only the user moves the autonomy ladder")
        if category in FIXED:
            raise ValueError(f"{FIXED[category]} always waits for your yes; that gate doesn't move")
        if category not in CATEGORIES:
            raise ValueError("categories: " + ", ".join(CATEGORIES))
        if level not in LEVELS:
            raise ValueError("levels: ask, tell (do and tell) or do (just do)")
        saved = self._saved()
        saved[category] = level
        self.db.set_setting(KEY, json.dumps(saved))
        self._forget_undos(category)  # his own choice replaces anything his undos set
        return {"category": CATEGORIES[category]["name"], "level": level, "means": LEVEL_WORDS[level]}

    def reset(self, source: str) -> None:
        if source not in PERSON_SOURCES:
            raise PermissionError("only the user moves the autonomy ladder")
        self.db.set_setting(KEY, "{}")
        self.db.set_setting(UNDONE_KEY, "{}")

    # ------------------------------------------------------------------ undo teaches him to ask
    def _undos(self) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(UNDONE_KEY, "{}") or "{}")
        except ValueError:
            data = {}
        data = data if isinstance(data, dict) else {}
        return {"undos": data.get("undos") or {}, "held": data.get("held") or {}}

    def _forget_undos(self, category: str) -> None:
        data = self._undos()
        data["undos"].pop(category, None)
        data["held"].pop(category, None)
        self.db.set_setting(UNDONE_KEY, json.dumps(data))

    def undone(self, undo_id: int) -> str | None:
        """The user took back one journal entry. If Basil did it unasked and it's the second in that category this
        month, the category now asks first; returns the one line that says so."""
        item = next((d for d in self.done() if d.get("undo_id") == undo_id), None)
        category = str(item.get("category")) if item else ""
        if category not in CATEGORIES or self.level(category) == "ask":
            return None
        now = self.clock.now() if self.clock is not None else datetime.now()
        since = (now - timedelta(days=UNDO_DAYS)).isoformat(timespec="minutes")
        data = self._undos()
        times = [t for t in data["undos"].get(category, []) if t >= since] + [now.isoformat(timespec="minutes")]
        data["undos"][category] = times
        line = None
        if len(times) >= 2:
            saved = self._saved()
            data["held"][category] = saved.get(category)  # None: he never set it, so restoring clears it
            data["undos"].pop(category)
            saved[category] = "ask"  # only ever tightens, so no person check is needed
            self.db.set_setting(KEY, json.dumps(saved))
            name = CATEGORIES[category]["name"].split(" (")[0]
            line = (f"That's twice this month you've undone something I did on my own with {name}, so I'll ask "
                    "first from now on. Say \"go ahead on your own again\" to change it back.")
        self.db.set_setting(UNDONE_KEY, json.dumps(data))
        return line

    def _go_again(self, source: str) -> str | None:
        data = self._undos()
        if source not in PERSON_SOURCES or not data["held"]:
            return None
        saved = self._saved()
        for category, level in data["held"].items():
            if level in LEVELS:
                saved[category] = level
            else:
                saved.pop(category, None)
        self.db.set_setting(KEY, json.dumps(saved))
        names = " and ".join(CATEGORIES[c]["name"].split(" (")[0] for c in data["held"] if c in CATEGORIES)
        self.db.set_setting(UNDONE_KEY, "{}")
        return f"Done: I'll go ahead on my own again with {names}."

    # ------------------------------------------------------------------ the "done on my own" log
    def record(self, category: str, text: str, undo_id: int | None = None) -> None:
        """Something Basil did without asking (at "do", or at "tell" after telling), so it's always auditable."""
        when = self.clock.now().isoformat(timespec="minutes") if self.clock is not None else ""
        items = self.done()
        items.insert(0, {"at": when, "category": category, "text": " ".join(str(text).split())[:200],
                         **({"undo_id": undo_id} if undo_id is not None else {})})
        self.db.set_setting(LOG_KEY, json.dumps(items[:LOG_KEEP]))

    def done(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(LOG_KEY, "[]") or "[]")
        except ValueError:
            return []
        return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []

    def week_review(self, days: int = 7) -> dict[str, Any]:
        """The trust ledger's weekly review: what Basil did on his own in the last week, grouped by category, each
        group with its current level and a one-tap "ask me first" (the ``tighten`` action: category → ask) unless
        it already asks. Plain code from the done log; nothing here moves a level."""
        since = ""
        if self.clock is not None:
            since = (self.clock.now() - timedelta(days=days)).isoformat(timespec="minutes")
        recent = [d for d in self.done() if not since or str(d.get("at", "")) >= since[:16]]
        groups: dict[str, list[dict[str, Any]]] = {}
        for d in recent:
            groups.setdefault(str(d.get("category", "")), []).append(d)
        out = []
        for cat, items in sorted(groups.items(), key=lambda kv: -len(kv[1])):
            known = cat in CATEGORIES
            level = self.level(cat) if known else "ask"
            row: dict[str, Any] = {"key": cat, "name": CATEGORIES[cat]["name"] if known else cat, "count": len(items),
                                   "level": level, "means": LEVEL_WORDS[level],
                                   "examples": [i["text"] for i in items[:3]]}
            if known and level != "ask":
                row["tighten"] = {"category": cat, "level": "ask", "label": "Ask me first"}
            out.append(row)
        total = len(recent)
        if total:
            parts = [f"{g['count']} {g['name'].split(' (')[0]}" for g in out]
            line = f"On my own this week: {total} thing{'s' if total != 1 else ''} ({', '.join(parts)})."
        else:
            line = "Nothing done on my own this week: everything waited for you or I told you as I did it."
        try:
            start = datetime.fromisoformat(since).date().isoformat() if since else ""
        except ValueError:
            start = ""
        return {"since": start, "total": total, "categories": out, "line": line,
                "fixed": "Unlocking, opening, disarming, money and sending always wait for your yes."}

    # ------------------------------------------------------------------ voice, offline
    def parse(self, text: str) -> tuple[str, str] | None:
        """ "Basil, reminders: just do it" → ("reminders", "do"). None when it isn't a ladder change."""
        t = str(text or "")
        if len(t.split()) > 14 or _QUESTION.match(t) or t.rstrip().endswith("?"):
            return None  # asking about it changes nothing
        cat = next((k for k, c in CATEGORIES.items() if re.search(rf"\b({c['words']})\b", t, re.I)), None)
        # a ladder phrase ("…without asking", "autonomy: …") or the "reminders: just do it" form; a passing
        # "check with me about the calendar" is not a change
        led = cat is not None and re.match(rf"^\W*(basil\W+)?(for\s+)?(the\s+|my\s+)?({CATEGORIES[cat]['words']})"
                                           rf"\s*[:,\-]", t, re.I)
        if not _SET.search(t) and not led:
            return None
        level = "ask" if _NEGATED.search(t) else next((lv for lv, rx in _LEVEL_SAID if rx.search(t)), None)
        if level is None or (cat is None and not FIXED_WORDS.search(t)):
            return None
        if cat is None:
            return ("fixed", level)
        return (cat, level)

    def answer(self, text: str, source: str) -> str | None:
        t = str(text or "")
        if _AGAIN.match(t):
            return self._go_again(source)
        change = self.parse(t)
        if change is not None:
            cat, level = change
            if cat == "fixed" or (level != "ask" and HARD.search(t)):
                return ("Unlocking, opening doors or the garage, disarming, money and sending always wait for your "
                        "yes. That gate doesn't move, so I left it as is.")
            try:
                out = self.set_level(cat, level, source)
            except PermissionError:
                return None
            return f"Done: for {out['category']}, Basil now {out['means']}."
        if not _READ.search(t):
            return None
        if re.search(r"\b(this|last|past) week\b|\bweekly\b", t, re.I):
            review = self.week_review()
            more = " ".join(f"{g['name'].split(' (')[0].capitalize()}: {g['examples'][0].rstrip('.')}."
                            for g in review["categories"][:2])
            return f"{review['line']} {more}".strip()
        if re.search(r"\bdid\b|\bdone\b", t, re.I):
            done = self.done()[:3]
            if not done:
                return "Nothing done on my own yet: everything so far waited for you or I told you as I did it."
            return "Done on my own lately: " + " ".join(f"{d['text'].rstrip('.')}." for d in done)
        parts = [f"{c['name'].split(' (')[0]}: {LEVEL_WORDS[self.level(k)]}" for k, c in CATEGORIES.items()]
        return ("My autonomy ladder: " + "; ".join(parts) + ". Unlocking, opening, disarming, money and sending "
                "always wait for your yes.")


def register_ladder_tools(registry: Any, ladder: AutonomyLadder) -> None:
    from ..skills.registry import Tool, obj_schema

    async def autonomy_ladder(a: dict[str, Any], c: Any) -> Any:
        source = getattr(c, "source", "")
        if a.get("review"):
            return ladder.week_review()
        if a.get("category") and a.get("level"):
            try:
                ladder.set_level(str(a["category"]), str(a["level"]), source)
            except (PermissionError, ValueError) as exc:
                return {"error": str(exc), **ladder.status()}
        return {**ladder.status(), "note": "Follow these levels for anything you do unasked: ask = propose and "
                                           "wait; tell = do it and tell the user; do = do it quietly (it's logged). "
                                           "The fixed gates never move."}

    registry.register(Tool(
        "autonomy_ladder", "Basil's autonomy ladder: per category (calendar_adds, mail_drafts, calendar_holds, reminders, drafts, house_scenes, "
        "safe_house_steps, staff_work) whether Basil asks first, does it and tells the user, or just does it, plus the "
        "fixed gates (unlocking, opening, disarming, money, sending) that always wait for the user's yes, and what "
        "Basil did on his own lately. category + level changes one level, only when the user says so. review: true "
        "gives the weekly trust review (what he did on his own this week by category, each with an 'ask me first').",
        obj_schema({"review": {"type": "boolean"},
                    "category": {"type": "string", "enum": list(CATEGORIES) + list(FIXED)},
                    "level": {"type": "string", "enum": list(LEVELS)}}),
        autonomy_ladder, category="info"))
