"""The user's own lists ("packing", "camping"): make, add, read, take off, clear and delete them with no model call.

Kept as {name: [items]} JSON in the settings table. A quick answer only touches a list that already exists, so
"add milk to the shopping list" and every other "... list" stay with their own owners.
"""
from __future__ import annotations

import json
import re
from typing import Any

from ..skills.registry import Tool, ToolContext, ToolRegistry, obj_schema
from .shopping import _named, _rx, _split, _spoken

KEY = "named_lists"
# names other parts of Basil own, and words that aren't names ("make a quick list")
_TAKEN = {"shopping", "grocery", "groceries", "task", "tasks", "to do", "to-do", "todo", "reading", "call",
          "launch", "waiting", "watch", "quick", "short", "long", "new", "full"}
_NAME = r"[a-z0-9][a-z0-9' -]{0,29}?"
_L = rf"(?:my |the |our )?(?P<name>{_NAME}) list"

_CREATE = _rx(rf"^(?:make|create|start)(?: me)? (?:(?:a |an )?(?:new )?list (?:called|named|for) "
              rf"(?P<a>{_NAME})|(?:a |an )(?:new )?(?P<b>{_NAME}) list)$")
_ADD = _rx(rf"^(?:add|put) (?P<what>.{{1,160}}?) (?:to|on) {_L}$")
_REMOVE = _rx(rf"^(?:(?:remove|delete) (?P<a>.{{1,60}}?) from"
              rf"|(?:take|cross|check) (?P<b>.{{1,60}}?) off(?: of)?) {_L}$")
_READ = _rx(rf"^(?:what(?:'s| is| do i have)(?: left)? (?:on|in)|read(?: me)?|show(?: me)?) {_L}$")
_HAS = _rx(rf"^(?:is|are) (?P<what>.{{1,60}}?) on {_L}$")
_COUNT = _rx(rf"^how many (?:things|items) (?:are (?:there )?|do i have )?(?:left )?(?:on|in) {_L}$")
_EMPTY = _rx(rf"^is {_L} empty$")
_LAST = _rx(rf"^what(?:'s| is| was) the last (?:thing|item) (?:on|in) {_L}$")
_CLEAR = _rx(rf"^(?:(?:clear|empty|wipe)|(?:remove|delete|cancel) everything (?:on|from|in)) {_L}$")
_DELETE = _rx(rf"^(?:delete|remove|get rid of) {_L}$")
_RENAME = _rx(rf"^rename {_L} to (?:the |my )?(?P<new>{_NAME})(?: list)?$")
_ALL = _rx(r"^(?:what lists do i have|what are my lists|(?:read|show|list)(?: me)? my lists)$")


class NamedLists:
    def __init__(self, db: Any) -> None:
        self.db = db
        self.undo: Any = None  # the undo journal, set by the app

    def all(self) -> dict[str, list[str]]:
        return json.loads(self.db.get_setting(KEY) or "{}")

    async def _save(self, lists: dict[str, list[str]], label: str) -> None:
        old = self.db.get_setting(KEY)
        self.db.set_setting(KEY, json.dumps(lists))
        if self.undo is not None:
            await self.undo.record_setting(KEY, old, label)

    async def create(self, name: str) -> str:
        name = name.strip().lower()
        if not name or name in _TAKEN:
            return f"{name.capitalize() or 'That'} can't be a list name."
        lists = self.all()
        if name in lists:
            return f"You already have a {name} list."
        await self._save({**lists, name: []}, f"new {name} list")
        return f"Made your {name} list."

    async def add(self, name: str, words: list[str]) -> str:
        lists = self.all()
        have = {w.lower() for w in lists[name]}
        new = []
        for w in words:
            if w.lower() not in have:
                have.add(w.lower())
                new.append(w)
        if not new:
            return f"Already on your {name} list: {_spoken(words)}."
        lists[name] += new
        await self._save(lists, f"addition of {_spoken(new)} to the {name} list")
        return f"Added {_spoken(new)} to your {name} list."

    async def remove(self, name: str, words: list[str]) -> str:
        lists, wanted = self.all(), {w.lower() for w in words}
        gone = [w for w in lists[name] if w.lower() in wanted]
        if not gone:
            return f"{_spoken(words).capitalize()} isn't on your {name} list."
        lists[name] = [w for w in lists[name] if w.lower() not in wanted]
        await self._save(lists, f"removal of {_spoken(gone)} from the {name} list")
        return f"Took {_spoken(gone)} off your {name} list."

    def read(self, name: str) -> str:
        items = self.all()[name]
        return f"On your {name} list: {_spoken(items)}." if items else f"Your {name} list is empty."

    def about(self, rx: re.Pattern[str], name: str) -> str:
        items = self.all()[name]
        if rx is _EMPTY:
            return f"{'No' if items else 'Yes'}, your {name} list {f'has {len(items)} on it' if items else 'is empty'}."
        if not items:
            return f"Your {name} list is empty."
        if rx is _LAST:
            return f"The last thing on your {name} list is {items[-1]}."
        return f"{len(items)} {'thing' if len(items) == 1 else 'things'} on your {name} list."

    async def clear(self, name: str) -> str:
        lists = self.all()
        if not lists[name]:
            return f"Your {name} list is already empty."
        lists[name] = []
        await self._save(lists, f"clearing of the {name} list")
        return f"Cleared your {name} list. Say undo to bring it back."

    async def delete(self, name: str) -> str:
        lists = self.all()
        del lists[name]
        await self._save(lists, f"deletion of the {name} list")
        return f"Deleted your {name} list. Say undo to bring it back."

    async def rename(self, name: str, new: str) -> str:
        lists = self.all()
        if new in _TAKEN:
            return f"{new.capitalize()} can't be a list name."
        if new in lists:
            return f"You already have a {new} list."
        await self._save({new if k == name else k: v for k, v in lists.items()}, f"rename of the {name} list")
        return f"Renamed your {name} list to {new}."

    def names(self) -> str:
        return f"Shopping, tasks{''.join(f', {n}' for n in self.all())}."

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        t = text.strip().rstrip(".?!")
        if _ALL.match(t):
            return self.names(), "list_read"
        if person and (m := _CREATE.match(t)):
            name = (m.group("a") or m.group("b")).lower()
            return None if name in _TAKEN else (await self.create(name), "list_change")
        if person and (m := _RENAME.match(t)) and (name := m.group("name").lower()) in self.all():
            return await self.rename(name, m.group("new").strip().lower()), "list_change"
        for rx in (_CLEAR, _REMOVE, _ADD, _COUNT, _EMPTY, _LAST, _READ, _HAS, _DELETE):
            m = rx.match(t)
            if not m:
                continue
            name = m.group("name").lower()
            if name not in self.all():
                continue
            if rx is _READ:
                return self.read(name), "list_read"
            if rx in (_COUNT, _EMPTY, _LAST):
                return self.about(rx, name), "list_read"
            if rx is _HAS:
                have = {w.lower() for w in self.all()[name]}
                words = _named(m.group("what"))
                yes = bool(words) and all(w.lower() in have for w in words)
                return f"{'Yes' if yes else 'No'}, {_spoken(words)}: {'on' if yes else 'not all on'} your {name} list.", "list_read"
            if not person:
                return None
            if rx is _CLEAR:
                return await self.clear(name), "list_change"
            if rx is _DELETE:
                return await self.delete(name), "list_change"
            if rx is _ADD:
                return await self.add(name, _split(m.group("what"))), "list_change"
            return await self.remove(name, _named(m.group("a") or m.group("b"))), "list_change"
        return None


def register_named_list_tools(registry: ToolRegistry, named: NamedLists) -> None:
    async def handler(args: dict[str, Any], ctx: ToolContext) -> Any:
        action, name = args["action"], str(args.get("name") or "").strip().lower()
        words = [w.strip() for w in args.get("items") or [] if w.strip()]
        if action == "lists":
            return {"lists": list(named.all())}
        if action == "create":
            said = await named.create(name)
            if name not in named.all():
                return {"error": said}
        if name not in named.all():
            return {"error": f"No list called {name!r}.", "lists": list(named.all())}
        if words and action in ("create", "add"):
            await named.add(name, words)
        elif action == "remove":
            await named.remove(name, words)
        elif action == "clear":
            await named.clear(name)
        elif action == "delete":
            await named.delete(name)
            return {"lists": list(named.all())}
        return {"name": name, "items": named.all()[name]}

    registry.register(Tool(
        "named_list", "The user's own named lists (packing, camping, gift ideas): create, add, remove, read, clear, "
        "delete or show all. Not for groceries (shopping_list) or things to do (the task board).",
        obj_schema({"action": {"type": "string",
                               "enum": ["create", "add", "remove", "read", "clear", "delete", "lists"]},
                    "name": {"type": "string"}, "items": {"type": "array", "items": {"type": "string"}}}, ["action"]),
        handler, category="memory"))
