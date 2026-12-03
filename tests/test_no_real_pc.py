"""The guard in conftest: no test reaches the real radio, screen lock, keys or program launcher."""
from __future__ import annotations

import os

import pytest

from basil import pc
from basil.bluetooth import Bluetooth


async def test_the_real_pc_is_out_of_reach() -> None:
    out = await Bluetooth(platform="win32").set_radio(False, "chat")
    assert out["ok"] is False and "tests don't run" in out["reason"]
    for call in (lambda: pc.press("mute"), pc.lock_screen, lambda: os.startfile("calc.exe")):  # type: ignore[attr-defined]
        with pytest.raises(OSError):
            call()
