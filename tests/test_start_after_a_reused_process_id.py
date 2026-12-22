"""Closing the Tactwell window leaves "running <id>" in installer\\last-run.txt. Windows gives that id to another
program sooner or later, and the launcher then waited half an hour for an app nobody had started."""
from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

LAUNCH = Path(__file__).resolve().parent.parent / "installer" / "launch.ps1"
EXE = shutil.which("powershell.exe")
pytestmark = [pytest.mark.real_powershell,
              pytest.mark.skipif(sys.platform != "win32" or EXE is None, reason="needs Windows PowerShell")]

# Test-StartUnderWay alone: running launch.ps1 whole would ask the real port
BODY = r"""
$ErrorActionPreference = 'Stop'
$ast = [Management.Automation.Language.Parser]::ParseFile($env:LAUNCH_PS, [ref]$null, [ref]$null)
$fn = $ast.Find({ param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Test-StartUnderWay' }, $true)
. ([scriptblock]::Create($fn.Extent.Text))
$Status = $env:STATUS_FILE
$written = [int]$env:WRITTEN_MINUTES
[IO.File]::WriteAllText($Status, "running $(if ($env:WHO -eq 'system') { 4 } else { $PID })")
(Get-Item -LiteralPath $Status).LastWriteTime = (Get-Process -Id $PID).StartTime.AddMinutes($written)
Test-StartUnderWay
"""


def under_way(tmp_path: Path, written_minutes: int, who: str = "me") -> bool:
    done = subprocess.run([str(EXE), "-NoProfile", "-NonInteractive", "-EncodedCommand",
                           base64.b64encode(BODY.encode("utf-16-le")).decode()],
                          env={**os.environ, "LAUNCH_PS": str(LAUNCH), "STATUS_FILE": str(tmp_path / "last-run.txt"),
                               "WRITTEN_MINUTES": str(written_minutes), "WHO": who},
                          capture_output=True, text=True, timeout=120,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert done.returncode == 0, done.stderr + done.stdout
    return done.stdout.strip() == "True"


def test_the_window_that_wrote_the_file_is_waited_for(tmp_path: Path) -> None:
    assert under_way(tmp_path, 1)


def test_another_program_that_got_the_same_id_later_is_not(tmp_path: Path) -> None:
    assert not under_way(tmp_path, -60)


def test_a_program_windows_will_not_tell_about_is_not(tmp_path: Path) -> None:
    assert not under_way(tmp_path, 1, "system")
