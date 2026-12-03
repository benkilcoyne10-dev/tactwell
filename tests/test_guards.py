"""The guards in conftest.py hold: no network, no real PowerShell, no writes to the live backlog."""
from __future__ import annotations

import asyncio
import socket
import subprocess
from pathlib import Path

import pytest


def test_only_this_machine_is_reachable() -> None:
    for host in ("api.open-meteo.com", "192.0.2.1"):
        with pytest.raises(OSError, match="tests don't use the network"):
            socket.create_connection((host, 443), timeout=1)
    assert socket.getaddrinfo("127.0.0.1", 80)


async def test_powershell_does_not_start() -> None:
    for exe in ("powershell", r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe", "schtasks.exe"):
        with pytest.raises(OSError, match="tests don't run real PowerShell"):
            subprocess.run([exe, "-?"])
    with pytest.raises(OSError, match="tests don't run real PowerShell"):
        await asyncio.create_subprocess_exec("powershell.exe", "-NoProfile")


def test_the_upgrade_scout_writes_a_copy(clock, db) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.upgrades import UpgradeScout

    live = Path(__file__).resolve().parent.parent / "BACKLOG.md"
    assert UpgradeScout(db, clock, live).backlog != live
