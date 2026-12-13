"""D15-15: a full disk while the update check saves its state doesn't end the daily update check."""
from __future__ import annotations

import asyncio
import errno
from pathlib import Path

import pytest

from basil import updates
from tests.test_updates import Feed, feed, root, signed, updater  # noqa: F401


def _full(real):
    def write(path, value):
        if path.name == "state.json":
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(path, value)
    return write


async def test_check_returns_when_state_json_cannot_be_written(root: Path, feed: Feed,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    data, sig = signed("0.9.0")
    feed.release("v0.9.0", data, sig)
    monkeypatch.setattr(updates, "_write_json", _full(updates._write_json))
    st = await updater(root).check(force=True)   # before: OSError out of check()
    assert st["current"] == updates.VERSION


async def test_the_daily_loop_keeps_going_after_a_failed_check(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    u = updater(root)
    calls = {"check": 0, "sleep": 0}

    async def bad_check(force: bool = False):
        calls["check"] += 1
        raise OSError(errno.ENOSPC, "No space left on device")

    async def fast_sleep(_s):
        calls["sleep"] += 1
        if calls["sleep"] > 3:
            raise asyncio.CancelledError

    monkeypatch.setattr(u, "check", bad_check)
    monkeypatch.setattr(updates.asyncio, "sleep", fast_sleep)
    with pytest.raises(asyncio.CancelledError):
        await u._loop()
    assert calls["check"] >= 2   # before: the first failure ended the loop
