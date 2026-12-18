"""Who may spend money. Every paid client goes through one Guard.

A request the user starts always goes through. Anything nobody asked for (timers, loops, schedules, device reports)
needs the "paid background jobs" switch and stays under the daily spend cap. A new install starts with the switch
off. A store from before the switch existed has no setting at all and behaves as it always did.

Nothing counts as user-started unless an entry point says so, so a forgotten one is refused, never billed.
"""
from __future__ import annotations

import functools
import inspect
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Callable, Iterator

KEY = "paid.unattended"  # "" = a store from before this switch; "off" | "on"
ASKED: ContextVar[bool | None] = ContextVar("basil_asked", default=None)  # None: nobody said


class Refused(RuntimeError):
    pass


def quiet_refusal(record: Any) -> bool:
    """A log filter: an unattended job stopped by the switch above is the user's choice, not a fault. Its line goes
    in as one INFO line without the traceback, so basil.log and the HUD's error count don't fill with it nightly."""
    exc = record.exc_info[1] if isinstance(getattr(record, "exc_info", None), tuple) else None
    if isinstance(exc, Refused) and record.levelno > 20:
        record.levelno, record.levelname = 20, "INFO"
        record.msg = f"{record.msg} ({str(exc).replace('%', '%%')})" if isinstance(record.msg, str) else record.msg
        record.exc_info, record.exc_text = None, None
    return True


@contextmanager
def _mark(value: bool) -> Iterator[None]:
    token = ASKED.set(value)
    try:
        yield
    finally:
        ASKED.reset(token)


def unattended() -> Any:
    return _mark(False)


def asked() -> Any:
    """The user started this. Inside something already marked unattended (a timed briefing) it stays unattended."""
    return _mark(ASKED.get() is not False)


def asked_by_user(fn: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(fn)
    async def run(*args: Any, **kwargs: Any) -> Any:
        with asked():
            return await fn(*args, **kwargs)

    return run


def by_source(users: set[str], background: frozenset[str]) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """For Brain.ask: its ``source`` says whether a person is waiting on this turn."""
    def wrap(fn: Callable[..., Any]) -> Callable[..., Any]:
        signature = inspect.signature(fn)

        @functools.wraps(fn)
        async def run(*args: Any, **kwargs: Any) -> Any:
            bound = signature.bind(*args, **kwargs)
            source = bound.arguments.get("source", signature.parameters["source"].default)
            if source in background:
                with unattended():
                    return await fn(*args, **kwargs)
            if source in users:
                with asked():
                    return await fn(*args, **kwargs)
            return await fn(*args, **kwargs)

        return run

    return wrap


def state(db: Any) -> str:
    return db.get_setting(KEY, "") or ""


class Guard:
    def __init__(self, db: Any, over_cap: Callable[[], bool], cap: Callable[[], float]) -> None:
        self.db = db
        self.over_cap = over_cap
        self.cap = cap

    def refusal(self) -> str:
        """Why a paid call can't be made right now, or ''."""
        now = state(self.db)
        if ASKED.get() or not now:
            return ""
        if now != "on":
            return "paid background jobs are off"
        if float(self.cap() or 0) <= 0:
            return "paid background jobs need a daily spend cap"
        return "today's spend cap is used up" if self.over_cap() else ""

    def check(self) -> None:
        why = self.refusal()
        if why:
            raise Refused(why)


class Gated:
    """An Anthropic client whose billed methods ask the guard first."""

    def __init__(self, target: Any, guard: Guard) -> None:
        self._target = target
        self._guard = guard

    def __getattr__(self, name: str) -> Any:
        value = getattr(self._target, name)
        if name in ("messages", "beta", "batches"):
            return Gated(value, self._guard)
        if name == "with_options":
            return lambda *a, **k: Gated(value(*a, **k), self._guard)
        if name in ("create", "stream"):
            def billed(*args: Any, **kwargs: Any) -> Any:
                self._guard.check()
                return value(*args, **kwargs)

            return billed
        return value


def gate(client: Any, guard: Guard | None) -> Any:
    return Gated(client, guard) if guard is not None and state(guard.db) else client
