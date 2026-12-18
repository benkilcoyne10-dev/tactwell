"""The Bluetooth scan starts its PowerShell helper on a worker thread, never on the event loop."""
from __future__ import annotations

import shutil
import subprocess
import threading

from basil.bluetooth import Bluetooth

REAL_PS = Bluetooth._ps  # taken before conftest's guard; subprocess.run is faked here, so nothing really runs


async def test_the_scan_helper_starts_off_the_loop(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    seen: list = []

    def fake_run(argv: list, **kw: object) -> subprocess.CompletedProcess:
        seen.append((threading.current_thread() is threading.main_thread(), argv, kw["timeout"]))
        return subprocess.CompletedProcess(argv, 0, stdout=b" {} \r\n")

    monkeypatch.setattr(shutil, "which", lambda name: "powershell.exe")
    monkeypatch.setattr(subprocess, "run", fake_run)
    service = Bluetooth.__new__(Bluetooth)
    service._runner = None
    assert await REAL_PS(service, "Get-Thing", timeout=7) == "{}"
    on_main, argv, timeout = seen[0]
    assert not on_main and timeout == 7 and "-EncodedCommand" in argv


async def test_powershell_is_looked_up_once_not_on_every_scan(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    looked: list = []
    monkeypatch.setattr(shutil, "which", lambda name: looked.append(name) or "powershell.exe")
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: subprocess.CompletedProcess(argv, 0, stdout=b"{}"))
    service = Bluetooth.__new__(Bluetooth)
    service._runner = None
    await REAL_PS(service, "Get-Thing")
    await REAL_PS(service, "Get-Thing")
    assert looked == ["powershell"]
