"""A pretend house for the reactor tests: records every call, can fail on the garage."""
from __future__ import annotations

from typing import Any


class FakeHome:
    def __init__(self, clock: Any) -> None:
        self.clock = clock
        self.state: dict[str, Any] = {"mode": "home", "garage": {"open": False},
                                      "locks": {"front": {"locked": True}, "back": {"locked": True}}}
        self.calls: list[tuple[str, Any, str]] = []
        self.fail = False

    async def get_state(self) -> dict[str, Any]:
        return self.state

    async def set_garage(self, open_: bool, source: str = "") -> Any:
        if self.fail:
            raise RuntimeError("motor jammed")
        self.calls.append(("garage", open_, source))

    async def set_lock(self, door: str, locked: bool, source: str = "") -> Any:
        self.calls.append(("lock", (door, locked), source))

    async def set_light(self, room: str, on: bool, source: str = "") -> Any:
        self.calls.append(("light", (room, on), source))


class FakeNotifier:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def notify(self, kind: str, text: str, urgent: bool = False, **_: Any) -> dict[str, Any]:
        item = {"kind": kind, "text": text, "urgent": urgent}
        self.sent.append(item)
        return item
