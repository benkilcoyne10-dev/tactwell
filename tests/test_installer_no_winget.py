"""A PC without winget, where the download page can't be opened either (a fresh Windows Server with no browser set up,
as on the clean EC2 install of 0.2.0 rc3): the installer says the link, skips that step and goes on. Before this, the
error from opening Ollama's page ended the whole install with code 1.

The step runs in Windows PowerShell with the installer's own Open-Page and Invoke-Change, and Start-Process failing.
"""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8").replace("\r\n", "\n")


def section(start, end):
    script = text("installer/install.ps1")
    return script[script.index(start):script.index(end)]


def function(name):
    common = text("installer/common.ps1")
    start = common.index(f"function {name}(")
    return common[start:common.index("\n}\n", start) + 3]


CHAT = ("# ---- 2d. Free local chat", "# ---- 2e. Phone access")
PHONE = ("# ---- 2e. Phone access", "# ---- 3. One question")


def test_both_download_pages_go_through_open_page():
    assert "Open-Page $OllamaPage" in section(*CHAT)
    assert "Open-Page $TailscalePage" in section(*PHONE)
    body = function("Open-Page")
    assert "${Label}: $Page" in body and "catch" in body and "-ErrorAction Stop" in body


def test_no_page_is_opened_outside_open_page():
    """Start-Process on an address throws on a PC with no default browser; only Open-Page may do it."""
    for rel in ("installer/install.ps1", "installer/launch.ps1", "installer/common.ps1", "installer/run-bundled.ps1",
                "installer/run-server.ps1", "installer/uninstall.ps1"):
        for line in text(rel).splitlines():
            if "Start-Process" in line and "-FilePath" not in line and not line.lstrip().startswith("#"):
                assert "Start-Process $Page -ErrorAction Stop" in line, f"{rel}: {line.strip()}"
    assert "Open-Page $AppUrl" in text("installer/launch.ps1")


def _run(tmp_path, part, open_fails):
    start_process = ("function Start-Process { throw 'This command cannot be run because no application is associated "
                     "with the specified file' }\n" if open_fails else "function Start-Process { Write-Host 'OPENED' }\n")
    stubs = (
        "$ErrorActionPreference = 'Stop'\n"
        "function Say([string]$t) { Write-Host $t }\n"
        "function Fail([string]$t) { Write-Host \"FAIL $t\"; exit 1 }\n"
        + function("Invoke-Change") + function("Open-Page") + start_process +
        "function Show-Part([string]$p) { }\nfunction Update-PathFromWindows { }\n"
        "function Get-Command { $null }\nfunction Test-OllamaHostLocal { $true }\nfunction Get-OllamaExe { $null }\n"
        "function Get-TailscaleExe { $null }\nfunction Get-DisabledServices { @() }\n"
        "$OllamaPage = 'https://ollama.com/download'\n$TailscalePage = 'https://tailscale.com/download/windows'\n"
        "$TailscaleServices = @{}\n$AppName = 'Tactwell'\n$LocalNote = 'Local chat.'\n"
        "$DryRun = $false\n$NoTailscale = $false\n$Yes = $true\n$State = @{}\n"
        "$Want = @{ chat = $true; tailscale = $true }\n"
    )
    after = "\nWrite-Host \"CHAT $LocalChat\"\nWrite-Host \"PHONE $PhoneAccess\"\nWrite-Host 'WENT ON'\nexit 0\n"
    (tmp_path / "step.ps1").write_text(stubs + section(*part) + after, encoding="utf-8")
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(tmp_path / "step.ps1")],
                          input="\n", capture_output=True, text=True, timeout=60)
    return done.returncode, done.stdout + done.stderr


@pytest.mark.real_powershell
@pytest.mark.skipif(shutil.which("powershell") is None, reason="needs Windows PowerShell")
@pytest.mark.parametrize("open_fails", [True, False])
def test_no_winget_and_the_page_fails_to_open_and_the_install_goes_on(tmp_path, open_fails):
    code, out = _run(tmp_path, CHAT, open_fails)
    assert code == 0 and "FAIL" not in out and "WENT ON" in out, out
    assert "Download link: https://ollama.com/download" in out, out
    assert "CHAT skipped" in out and "Local chat is skipped" in out, out
    assert ("couldn't open it" in out) == open_fails and ("OPENED" in out) != open_fails, out


@pytest.mark.real_powershell
@pytest.mark.skipif(shutil.which("powershell") is None, reason="needs Windows PowerShell")
def test_the_phone_step_goes_on_too_when_the_page_fails_to_open(tmp_path):
    code, out = _run(tmp_path, PHONE, True)
    assert code == 0 and "FAIL" not in out and "WENT ON" in out, out
    assert "Download link: https://tailscale.com/download/windows" in out and "couldn't open it" in out, out
