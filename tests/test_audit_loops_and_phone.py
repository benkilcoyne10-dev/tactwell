"""Audit of Nov 30, R6 and R12: the watchdog covers Basil's loops, and Phone Link is driven one action at a time."""
from __future__ import annotations

import asyncio
import inspect

import pytest

from basil.app import BasilApp
from basil.telephony import Telephony
from tests.conftest import FakeAnthropic


@pytest.fixture
async def app(settings, clock):  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    yield basil
    await basil.stop()


async def test_the_watchdog_covers_the_loops_and_can_restart_each(app) -> None:  # type: ignore[no-untyped-def]
    covered = dict(app.watchdog.jobs())
    assert {"netwatch", "receipts", "pagewatch", "presence", "garmin_sync", "leaveby"} <= set(covered)
    for name, obj in covered.items():
        assert hasattr(obj, "_task"), name
        needed = [p for p in inspect.signature(obj.start).parameters.values()
                  if p.default is p.empty and p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD)]
        assert not needed, name


class Db:
    def __init__(self) -> None:
        self.rows: dict = {}

    def get_setting(self, key, default=None):  # type: ignore[no-untyped-def]
        return self.rows.get(key, default)

    def set_setting(self, key, value):  # type: ignore[no-untyped-def]
        self.rows[key] = value


async def test_two_texts_never_drive_phone_link_at_once() -> None:
    busy: list[int] = []
    peak = [0]

    class Driver:
        async def text(self, number, body):  # type: ignore[no-untyped-def]
            busy.append(1)
            peak[0] = max(peak[0], len(busy))
            await asyncio.sleep(0.05)
            busy.pop()
            return {"ok": True}

    phone = Telephony(Db(), driver=Driver())
    await asyncio.gather(phone.execute_text("A", "+17155550101", "one"), phone.execute_text("B", "+17155550102", "two"))
    assert peak[0] == 1


async def test_a_call_with_no_call_window_is_said_plainly() -> None:
    class Driver:
        async def call(self, number):  # type: ignore[no-untyped-def]
            return {"ok": True, "call_window": False}

        async def in_call(self):  # type: ignore[no-untyped-def]
            return False

    phone = Telephony(Db(), driver=Driver())
    out = await phone.execute_call("Mom", "+17155550102")
    assert "no call window appeared" in out["summary"]
    for task in list(phone._tasks):
        task.cancel()
    await asyncio.gather(*phone._tasks, return_exceptions=True)
