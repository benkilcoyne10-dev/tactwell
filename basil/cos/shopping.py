"""The shopping list: add, read, take off and clear it in code, by voice or chat, with no model call.

One list, kept as JSON in the settings table. Only a person changes it through the quick answers.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from typing import Any

from ..skills.registry import Tool, ToolContext, ToolRegistry, obj_schema

KEY = "shopping_list"
_LIST = r"(?:my |the |our )?(?:shopping|grocery|groceries) list"
_ANY = r"(?:my |the |our )?(?:(?:shopping|grocery) list|groceries)"


def _rx(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.IGNORECASE)


_ADD = [_rx(rf"^(?:add|put) (?P<what>.{{1,160}}?) (?:to|on) {_ANY}$"),
        _rx(rf"^add (?:to )?{_ANY}(?:\s*[:,] ?| )(?P<what>.{{1,160}})$"),
        # "we're out of coffee". Only "we": "I'm out of ideas" is talk
        _rx(r"^(?:we(?:'re| are) (?:all |almost |nearly )?out of|we(?: ran|'ve run| have run) out of) "
            r"(?!(?:time|luck|options|here|there|the (?:house|woods)|town|ideas)\b)(?P<what>.{1,60})$")]
_REMOVE = _rx(rf"^(?:(?:take|cross|check|tick) off (?P<a>.{{1,60}}?) (?:from|on) {_ANY}"
              rf"|(?:take|cross|check|tick) (?P<b>.{{1,60}}?) off (?:of )?{_ANY}"
              rf"|(?:remove|delete) (?P<c>.{{1,60}}?) from {_ANY})$")
_TO_TASKS = _rx(r"^move (?P<what>.{1,60}?)(?: from (?:my |the )?(?:shopping |grocery )?list)? (?:to|onto) "
                r"(?:my |the )?(?:tasks?(?: list)?|to[- ]?do(?: list)?)$")
_TO_SHOPPING = _rx(r"^move (?P<what>.{1,60}?)(?: from (?:my |the )?(?:tasks?(?: list)?|to[- ]?do(?: list)?))? "
                   r"(?:to|onto) (?:my |the )?(?:shopping|grocery) list$")
_BARE_REMOVE = _rx(r"^(?:(?:take|cross|check) (?P<a>.{1,60}?) off (?:of )?(?:the|my) list"
                   r"|(?:remove|delete) (?P<b>.{1,60}?) from (?:the|my) list"
                   r"|i (?:got|bought|picked up) (?P<c>.{1,60}?)"
                   r"|take (?P<d>.{1,60}?) off)$")
_BARE_HAS = _rx(r"^(?:did (?:i|we) (?:add|put) (?P<a>.{1,60}?)(?: (?:on|to) (?:the|my) list)?"
               r"|do (?:i|we) need (?P<c>.{1,60}?)"
               r"|(?:do (?:i|we) have|is(?: there)?|are(?: there)?) (?P<b>.{1,60}?) on (?:the|my) list)$")
_WHEN_ADDED = _rx(rf"^when did (?:i|we) (?:add|put) (?P<a>.{{1,60}}?)(?: (?:on|to) (?:{_ANY}|(?:the|my) list))?$")
_FIRST_ADDED = _rx(rf"^what(?:'s| is| was) the (?:first|oldest) (?:thing|item|one)"
                   rf"(?: i (?:added|put))? (?:on|to) {_ANY}$")
_READ = _rx(rf"^(?:what(?:'s| is| do i have| did i (?:put|add)) (?:on|to) (?:{_ANY}|the list)|(?:read|show|list)(?: me)? {_ANY}|{_LIST})$")
# "is there coffee on the shopping list" asks about coffee, not "there coffee"
_HAS = _rx(rf"^(?:is |are )(?:there )?(?P<a>.{{1,60}}?) on {_ANY}$|^do i have (?P<b>.{{1,60}}?) on {_ANY}$")
_COUNT = _rx(rf"^how many (?:things|items) (?:are )?(?:(?:there )?on|in) {_ANY}$")
_ASK = _rx(rf"^(?:(?:is there )?anything on {_ANY}"
           r"|what am i out of|what do (?:i|we) need to (?:buy|pick up)|what do (?:i|we) need (?:to (?:buy|get) )?(?:from|at) the (?:grocery )?store)$")
# "what was the last thing on my list", "take the last thing off my list"
_LAST_ADDED = _rx(rf"^what(?:'s| is| was) the (?:last|latest|newest) (?:thing|item|one)"
                  rf"(?: i (?:added|put))? (?:on|to) {_ANY}$")
_REMOVE_LAST = _rx(rf"^(?:(?:remove|delete) the (?:last|latest|newest) (?:thing|item|one) (?:from|off|on)"
                   rf"|(?:take|cross) (?:off )?the (?:last|latest|newest) (?:thing|item|one) (?:off(?: of)?|from)) {_ANY}$")
# the day each item went on. Its own table, so "undo" of an add leaves only a row nothing reads
_SCHEMA = "CREATE TABLE IF NOT EXISTS shopping_added(item TEXT PRIMARY KEY, day TEXT NOT NULL)"
_ADDED = _rx(rf"^what (?:did (?:i|we) (?:add|put)|(?:have (?:i|we)|i've|we've) (?:added|put)) (?:to|on) {_ANY}"
             r" (?P<span>today|this week)$")
_PAIRS = ("mac and cheese", "macaroni and cheese", "half and half", "salt and pepper", "peanut butter and jelly",
          "chips and salsa", "oil and vinegar", "cookies and cream", "sweet and sour sauce")
_CLEAR = _rx(rf"^(?:clear|empty|wipe) {_ANY}$")


def _split(said: str) -> list[str]:
    # shortcut: only the names in _PAIRS keep their "and"; add one there if another splits
    for pair in _PAIRS:
        said = re.sub(rf"\b{pair}\b", pair.replace(" and ", "\0"), said, flags=re.IGNORECASE)
    words = (w.strip(" .").replace("\0", " and ") for w in re.split(r",\s*(?:and )?| and ", said))
    return [w for w in words if w]


def _named(said: str) -> list[str]:
    """Items as asked about or taken off: "the milk" is milk."""
    return [re.sub(r"^(?:the|some|any|a|an) (?!dozen )", "", w, flags=re.IGNORECASE) for w in _split(said)]


def _spoken(words: list[str]) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


class ShoppingList:
    def __init__(self, db: Any) -> None:
        self.db = db
        self.undo: Any = None  # the undo journal, set by the app
        self.board: Any = None  # the task board, for "move milk to my task list"
        self.today = date.today
        db.execute(_SCHEMA)

    def items(self) -> list[str]:
        return json.loads(self.db.get_setting(KEY) or "[]")

    def _save(self, items: list[str]) -> None:
        self.db.set_setting(KEY, json.dumps(items))

    async def change(self, fn: Any, *args: Any) -> str:
        """Make one change and journal the way back, so "undo" takes it back."""
        old = self.db.get_setting(KEY)
        before = self.items()
        said = fn(*args)
        if self.undo is not None:
            after = self.items()
            gone = [w for w in before if w not in after]
            new = [w for w in after if w not in before]
            label = (f"removal of {_spoken(gone)} from the list" if gone
                     else f"addition of {_spoken(new)} to the list" if new else "shopping list change")
            await self.undo.record_setting(KEY, old, label)
        return said

    def add(self, words: list[str]) -> str:
        items = self.items()
        have = {w.lower() for w in items}
        new = []
        for w in words:
            if w.lower() not in have:
                have.add(w.lower())
                new.append(w)
        if not new:
            return f"Already on the list: {_spoken(words)}."
        self._save(items + new)
        for w in new:
            self.db.execute("INSERT OR REPLACE INTO shopping_added(item, day) VALUES(?,?)",
                            (w.lower(), self.today().isoformat()))
        return f"Added {_spoken(new)}. {len(items) + len(new)} on the list."

    def remove(self, words: list[str]) -> str:
        items, wanted = self.items(), {w.lower() for w in words}
        gone = [w for w in items if w.lower() in wanted]
        if not gone:
            return f"{_spoken(words).capitalize()} isn't on the list."
        self._save([w for w in items if w.lower() not in wanted])
        return f"Took off {_spoken(gone)}."

    def read(self) -> str:
        items = self.items()
        return f"On the list: {_spoken(items)}." if items else "The shopping list is empty."

    def added(self, span: str) -> str:
        """What's still on the list from today, or since Monday."""
        today = self.today()
        since = (today - timedelta(days=today.weekday() if span == "this week" else 0)).isoformat()
        rows = {r["item"] for r in self.db.query("SELECT item FROM shopping_added WHERE day>=?", (since,))}
        words = [w for w in self.items() if w.lower() in rows]
        return f"Added {span}: {_spoken(words)}." if words else f"Nothing on the list was added {span}."

    def when_added(self, words: list[str]) -> str | None:
        """The day one listed item went on. Not listed, or older than the day record: None, the model's."""
        if len(words) != 1 or words[0].lower() not in {w.lower() for w in self.items()}:
            return None
        row = self.db.one("SELECT day FROM shopping_added WHERE item=?", (words[0].lower(),))
        if row is None:
            return None
        day, today = date.fromisoformat(row["day"]), self.today()
        ago = (today - day).days
        said = "today" if not ago else "yesterday" if ago == 1 else f"on {day:%A, %B} {day.day}"
        return f"You added {words[0]} {said}."

    def has(self, words: list[str]) -> str:
        have = {w.lower() for w in self.items()}
        yes = [w for w in words if w.lower() in have]
        no = [w for w in words if w.lower() not in have]
        if not no:
            return f"Yes, {_spoken(yes)} {'is' if len(yes) == 1 else 'are'} on the list."
        if not yes:
            return f"No, {_spoken(no)} {'is' if len(no) == 1 else 'are'} not on the list."
        return f"{_spoken(yes).capitalize()} yes, {_spoken(no)} no."

    def clear(self) -> str:
        items = self.items()
        if not items:
            return "The shopping list is already empty."
        self._save([])
        return f"Cleared {_spoken(items)}. Say undo to bring them back."

    async def to_tasks(self, words: list[str]) -> str:
        """Off this list and onto the task board, with one undo for both."""
        old, moving = self.db.get_setting(KEY), {w.lower() for w in words}
        listed = [w for w in self.items() if w.lower() in moving]
        self._save([w for w in self.items() if w.lower() not in moving])
        ids = [(await self.board.add(w[:1].upper() + w[1:]))["id"] for w in listed]
        if self.undo is not None:
            await self.undo.record("setting", f"move of {_spoken(listed)} to your tasks",
                                   {"key": KEY, "old": old, "new": self.db.get_setting(KEY), "park": ids}, source="voice")
        return f"Moved {_spoken(listed)} to your tasks."

    async def from_tasks(self, tasks: list[dict[str, Any]]) -> str:
        """The other way: the task is set aside (never deleted) and its words go on this list, with one undo."""
        old = self.db.get_setting(KEY)
        words = [str(t["title"]).rstrip(" .") for t in tasks]
        for t in tasks:
            await self.board.update(t["id"], state="parked")
        have = {w.lower() for w in self.items()}
        self._save(self.items() + [w[:1].lower() + w[1:] for w in words if w.lower() not in have])
        if self.undo is not None:
            await self.undo.record("setting", f"move of {_spoken(words)} to the shopping list",
                                   {"key": KEY, "old": old, "new": self.db.get_setting(KEY),
                                    "unpark": [t["id"] for t in tasks]}, source="voice")
        return f"Moved {_spoken(words)} to the shopping list."

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        t = text.strip().rstrip(".?!")
        if _READ.match(t) or _ASK.match(t):
            return self.read(), "shopping_read"
        if _COUNT.match(t):
            n = len(self.items())
            return f"{n} {'thing' if n == 1 else 'things'} on the list.", "shopping_read"
        m = _ADDED.match(t)
        if m:
            return self.added(m.group("span").lower()), "shopping_read"
        m = _HAS.match(t)
        if m:
            words = _named(m.group("a") or m.group("b"))
            return (self.has(words), "shopping_read") if words else None
        if _LAST_ADDED.match(t):
            items = self.items()
            return (f"Last added: {items[-1]}." if items else "The shopping list is empty."), "shopping_read"
        if _FIRST_ADDED.match(t):
            items = self.items()
            return (f"First on the list: {items[0]}." if items else "The shopping list is empty."), "shopping_read"
        m = _WHEN_ADDED.match(t)
        if m and (said := self.when_added(_named(m.group("a")))):
            return said, "shopping_read"
        if not person:
            return None
        if _REMOVE_LAST.match(t):
            items = self.items()
            if not items:
                return "The shopping list is empty.", "shopping_read"
            return await self.change(self.remove, items[-1:]), "shopping_remove"
        m = _TO_TASKS.match(t)
        if m and self.board is not None:  # only what is on this list; "move the meeting to my tasks" is the model's
            words = _named(m.group("what"))
            if words and {w.lower() for w in words} <= {w.lower() for w in self.items()}:
                return await self.to_tasks(words), "shopping_remove"
        m = _TO_SHOPPING.match(t)
        if m and self.board is not None:  # only a task on the board by that exact name, else it's the model's
            named = {w.lower() for w in _named(m.group("what"))}
            found = {str(r["title"]).rstrip(" .").lower(): r for r in self.board.list("working")}
            if named and named <= found.keys():
                return await self.from_tasks([found[w] for w in named]), "shopping_add"
        for rx in _ADD:
            m = rx.match(t)
            if m:
                words = _split(m.group("what"))
                return (await self.change(self.add, words), "shopping_add") if words else None
        m = _REMOVE.match(t)
        if m:
            words = _named(m.group("a") or m.group("b") or m.group("c"))
            return (await self.change(self.remove, words), "shopping_remove") if words else None
        # no "shopping" said: only when every item named is on this list, else it's the model's
        have = {w.lower() for w in self.items()}
        for rx in (_BARE_REMOVE, _BARE_HAS):
            m = rx.match(t)
            words = _named(next(filter(None, m.groupdict().values()), "")) if m else []
            if words and all(w.lower() in have for w in words):
                if rx is _BARE_HAS:
                    return self.has(words), "shopping_read"
                return await self.change(self.remove, words), "shopping_remove"
        if _CLEAR.match(t):
            return await self.change(self.clear), "shopping_clear"
        return None


def register_shopping_tools(registry: ToolRegistry, shopping: ShoppingList) -> None:
    async def handler(args: dict[str, Any], ctx: ToolContext) -> Any:
        action = args["action"]
        words = [w.strip() for w in args.get("items") or [] if w.strip()]
        if action in ("add", "remove") and not words:
            return {"error": "Say which items."}
        if action in ("add", "remove"):
            await shopping.change(getattr(shopping, action), words)
        elif action == "clear":
            await shopping.change(shopping.clear)
        return {"items": shopping.items()}

    registry.register(Tool(
        "shopping_list", "The user's one shopping (grocery) list: add, remove, list or clear it. "
        "Use this for groceries and things to buy, not the task board.",
        obj_schema({"action": {"type": "string", "enum": ["add", "remove", "list", "clear"]},
                    "items": {"type": "array", "items": {"type": "string"}}}, ["action"]),
        handler, category="memory"))
