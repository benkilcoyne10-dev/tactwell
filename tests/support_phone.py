"""A pretend Phone Link and a phone set up with made-up people, for the phone tests."""
from __future__ import annotations

import json
from typing import Any

from basil.security import ConfirmationManager
from basil.skills.registry import ToolContext
from basil.telephony import (
    Telephony,
)

# what Phone Link's contact search finds on his phone (fictional 555-01xx numbers)
PHONE = [
    {"name": "Sam", "numbers": [{"number": "+12125550101", "label": "mobile"}]},
    {"name": "Mother Smith", "numbers": [{"number": "+12125550102", "label": "mobile"},
                                            {"number": "+12125550103", "label": "home"}]},
    {"name": "Nia Smith", "numbers": [{"number": "+12125550104", "label": "home"},
                                          {"number": "+12125550105", "label": "work"}]},
]


class FakeDriver:
    """Phone Link as Basil sees it: its search returns the contacts whose name holds the first term that finds any."""

    def __init__(self, linked: bool = True, contacts: list[dict[str, Any]] | None = None, ok: bool = True,
                 speaker: str = "Speakers (desk mic OfficeCore Luna)") -> None:
        self._linked, self._contacts, self.ok = linked, PHONE if contacts is None else contacts, ok
        self.speaker = speaker
        self.calls: list[str] = []
        self.texts: list[tuple[str, str]] = []
        self.searched: list[list[str]] = []
        self.on: list[bool] = []

    def linked(self) -> bool:
        return self._linked

    async def lookup(self, terms: list[str]) -> list[dict[str, Any]]:
        self.searched.append(list(terms))
        for term in terms:
            hits = [c for c in self._contacts if term.lower() in c["name"].lower()]
            if hits:
                return [json.loads(json.dumps(c)) for c in hits]
        return []

    async def call(self, number: str) -> dict[str, Any]:
        self.calls.append(number)
        return {"ok": self.ok, "why": "pressed Call" if self.ok else "Call didn't turn on after dialing"}

    async def text(self, number: str, body: str) -> dict[str, Any]:
        self.texts.append((number, body))
        return {"ok": self.ok, "why": "sent" if self.ok else "the message box doesn't hold exactly the approved text",
                "recipient": "Sam"}

    async def conversations(self) -> dict[str, Any]:
        return {"ok": self.ok, "items": getattr(self, "rows", []), "why": "" if self.ok else "Phone Link didn't open"}

    async def in_call(self) -> bool:
        return self.on.pop(0) if self.on else False

    async def call_audio(self) -> dict[str, str]:
        return {"speaker": self.speaker, "mic": "Microphone (desk mic OfficeCore Luna)" if "desk mic" in self.speaker else ""}


def ctx(source: str = "voice", turn: int = 1, text: str = "") -> ToolContext:
    return ToolContext(session="zz-phone", source=source, turn_id=turn, user_text=text)


def make(db: Any, bus: Any = None, **driver_kw: Any) -> tuple[Telephony, FakeDriver, ConfirmationManager]:
    db.execute("CREATE TABLE IF NOT EXISTS people(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, "
               "relation TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL, updated_at REAL NOT NULL)")
    for name, relation in (("Sam", "girlfriend"), ("Pat", "mom"), ("Nia", "sister")):
        db.execute("INSERT OR IGNORE INTO people(name, relation, created_at, updated_at) VALUES(?, ?, 0, 0)",
                   (name, relation))
    driver = FakeDriver(**driver_kw)
    gate = ConfirmationManager()
    return Telephony(db, gate, bus=bus, driver=driver), driver, gate
