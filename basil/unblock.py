"""Unblock Basil: everything waiting on the user before Basil can build it, as one short question each.

Two sources: roadmap lines marked "(needs the user: …)" in BACKLOG.md, and requests to Claude Code that closed as
needs-you. The user answers (or marks it done) in Basil → Roadmap. A roadmap answer replaces the mark with his words
and stars the item, so the next overnight run picks it up; a request is queued again with his answer.

There is deliberately no Basil tool for this: BACKLOG.md is what the overnight builder reads as instructions, so
only the user's own tap writes to it, and nothing here is spoken or pushed.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from .claude_inbox import short_name
from .roadmap import EVERY_NIGHT, parse
from .second_person import to_you

# the mark may hold one level of parentheses: "(needs the user: allow SMS (on the Pixel))"
MARK = re.compile(r"\(needs [^:()]{2,20}:\s*(?P<ask>(?:[^()]|\([^()]*\))+)\)", re.I)
MAX_ANSWER = 200
PREFIX = "the user's request: "


def answer_words(text: Any) -> str:
    """The user's answer as one safe line: nothing that could read as a roadmap tag, a mark or a new item."""
    line = " ".join(str(text or "").split()).replace("(", "[").replace(")", "]")
    line = re.sub(r"needs\s+you", "", re.sub(r"[{}*★`~<>|]", "", line), flags=re.I)
    return " ".join(line.split())[:MAX_ANSWER].strip()


def _short(text: str, limit: int) -> str:
    text = " ".join(text.split()).strip(" .:;·")
    return text if len(text) <= limit else text[:limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"


def _what(desc: str) -> str:
    """The item's first sentence about what gets built, past any "(the user asked …)" note or "the user: “quote”" preamble."""
    text = re.sub(r"^(?:\([^()]*\)|\w+(?:\s\w+)?\s*\([^()]*\):\s*\"[^\"]*\")[\s.:;]*", "", desc.strip())
    return re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0]


def _ask(text: str) -> str:
    line = _short(to_you(text), 160)
    return line[:1].upper() + line[1:]


class Unblock:
    def __init__(self, roadmap: Any, inbox: Any, clock: Any) -> None:
        self.roadmap = roadmap
        self.inbox = inbox
        self.clock = clock

    # ------------------------------------------------------------------ reading
    def _read(self) -> str:
        path = Path(self.roadmap.path)
        return path.read_bytes().decode("utf-8") if path.is_file() else ""

    @staticmethod
    def _blocked(text: str) -> list[dict[str, Any]]:
        return [i for s in parse(text) for i in s["items"]
                if not i["done"] and not i["dropped"] and EVERY_NIGHT not in i["desc"].lower()
                and MARK.search(i["desc"])]

    def _requests(self) -> list[dict[str, Any]]:
        if self.inbox is None:
            return []
        return [r for r in self.inbox.all() if str(r.get("status")).startswith("needs_") and not r.get("answered")]

    def waiting(self) -> list[dict[str, Any]]:
        """His own requests first, then roadmap items by stars, soonest first."""
        out = []
        for rec in self._requests():
            name = short_name(rec).removeprefix(PREFIX)
            out.append({"id": rec["id"], "kind": "request", "name": name[:1].upper() + name[1:],
                        "ask": _ask(rec.get("summary") or "Claude needs a decision from you"),
                        "releases": "Your request goes back in tonight's queue"})
        order = {"NOW": 0, "DEC": 1, "Q1": 2, "LATER": 3}
        items = sorted(self._blocked(self._read()), key=lambda i: (order.get(i["when"], 4), -i["stars"], i["line"]))
        for item in items:
            mark = MARK.search(item["desc"])
            assert mark is not None
            what = _what(item["desc"][:mark.start()])
            out.append({"id": item["id"], "kind": "roadmap", "name": item["name"], "ask": _ask(mark["ask"]),
                        "releases": _short(to_you(what), 180)})
        return out

    # ------------------------------------------------------------------ The user's answer
    def answer(self, item_id: str, answer: str = "", done: bool = False) -> str:
        """Record the user's answer (or that he did it) and put the item back in the queue. Returns what happens next."""
        words = answer_words(answer) or ("done" if done else "")
        if not words:
            raise ValueError("type your answer, or tap Done")
        rec = next((r for r in self._requests() if r["id"] == item_id), None)
        if rec is not None:
            self.inbox.add(f"the user answered: {words}. The question was: {rec.get('summary') or ''} "
                           f"His request: {rec.get('request') or ''}", words=words, source="unblock")
            self.inbox.mark_answered(item_id)
            return "Back in Claude's queue"
        self._write_back(item_id, words)
        self.roadmap.star(item_id, True)
        return "Starred and back in the build queue"

    def _write_back(self, item_id: str, words: str) -> None:
        """Swap the item's mark for the user's words, touching nothing else (line endings included)."""
        raw = self._read()
        item = next((i for i in self._blocked(raw) if i["id"] == item_id), None)
        if item is None:
            raise ValueError("that one isn't waiting on you any more")
        lines = raw.split("\n")
        start = item["line"] - 1
        end = start + 1
        while end < len(lines) and lines[end].startswith("  ") and lines[end].strip():
            end += 1
        stamp = f"{self.clock.now():%b} {self.clock.now().day}"
        block, found = MARK.subn(lambda _: f"(the user answered {stamp}: {words})", "\n".join(lines[start:end]), count=1)
        if not found:
            raise ValueError("that line changed; open the card again")
        lines[start:end] = block.split("\n")
        path = Path(self.roadmap.path)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes("\n".join(lines).encode("utf-8"))
        os.replace(tmp, path)
