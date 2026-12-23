"""The installer's Tailscale step, checked by reading it (and, on Windows, by running only that step).

Tailscale is what "Connect a phone" uses. From 0.1.5 it is one of the parts the one-step installer lists (each can be
left out), but it is never forced, the installer never signs in for the user, never handles a Tailscale key, and this
step never runs serve or funnel: the last step asks the app's Connect a phone, which does serve; nothing does funnel.
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
START = "# ---- 2e. Phone access with Tailscale"
END = "# ---- 3. One question"


def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8").replace("\r\n", "\n")


def step():
    script = text("installer/install.ps1")
    assert START in script, "install.ps1 has no Tailscale step"
    return script[script.index(START):script.index(END)]


def helpers():
    common = text("installer/common.ps1")
    start = common.index("# ---- Phone access with Tailscale")
    return common[start:common.index("# ---- end Tailscale", start)]


def test_offered_after_local_chat_and_before_the_summary():
    script = text("installer/install.ps1")
    assert script.index("# ---- 2d. Free local chat") < script.index(START) < script.index(END)


def test_installs_only_the_official_signed_package_or_opens_the_official_page():
    common = helpers()
    assert "$TailscaleWingetId = 'Tailscale.Tailscale'" in common
    assert "$TailscalePage = 'https://tailscale.com/download/windows'" in common
    assert "$TailscalePublisher = 'Tailscale Inc'" in common
    s = step()
    assert "install --id $TailscaleWingetId --exact --source winget" in s
    assert "Open-Page $TailscalePage" in s
    # the signature is checked before tailscale.exe is ever run
    assert s.index("Test-Signed $ts $TailscalePublisher") < s.index("Get-TailscaleState $ts")


def test_it_runs_only_when_kept_and_nothing_stops_the_install():
    s = step()
    assert "elseif ($Want['tailscale'])" in s   # left out in the list of parts: nothing happens
    assert not re.search(r"\bFail\b", s), "the Tailscale step must never stop the install"
    assert "-NoTailscale" in text("installer/install.ps1") and "if ($NoTailscale)" in s
    # no winget: the official page is opened and the install goes on
    assert "Open-Page $TailscalePage" in s and "Going on with the rest now" in s


def test_never_signs_in_serves_or_funnels():
    together = step() + helpers()
    for word in ("funnel", "serve", "authkey", "auth-key", "--auth", "logout"):
        assert word not in together.lower(), word
    # the only tailscale.exe command the installer runs is a read-only status
    runs = re.findall(r"Get-ProgramOutput \$\w+ @\(([^)]*)\)", together)
    ts_runs = [r for r in runs if "status" in r or "up" in r or "login" in r]
    assert ts_runs == ["'status', '--json'"], ts_runs
    assert not re.search(r"&\s*\$ts\b", together), "tailscale.exe is never run directly"
    # sign-in is Tailscale's own app: the installer only opens it
    assert "tailscale-ipn.exe" in together and "Test-Signed $ipn $TailscalePublisher" in step()
    # and waits for that sign-in, which the user can stop with Enter
    assert "Wait-Until { (Get-TailscaleState $ts) -eq 'Running' } 300" in step()


def test_dry_run_changes_nothing():
    s = step()
    assert "if (-not $DryRun)" in s   # no waiting for a sign-in that a dry run never opened
    # every install and every app it opens goes through Invoke-Change (Open-Page uses it for the download page)
    assert s.count("Invoke-Change") + s.count("Open-Page") >= 3
    assert "Invoke-Change" in text("installer/common.ps1").split("function Open-Page(")[1].split("\n}\n")[0]


def test_says_it_needs_windows_admin_prompt():
    s = step()
    assert "Windows will ask for an administrator" in s
    assert "for your user only" not in s   # Tailscale installs for the whole PC; don't claim otherwise
    assert "unless you choose to install Tailscale" in text("installer/install.ps1")


def test_uninstaller_says_tailscale_stays():
    assert "Tailscale" in text("installer/uninstall.ps1")


def test_phone_guide_mentions_the_installer_offer():
    assert "Install Tactwell.cmd" in text("docs/PHONE.md") and "offers to install Tailscale" in text("docs/PHONE.md")
    assert "QR code" in text("docs/PHONE.md") and "phone-pair" not in text("docs/PHONE.md")


def _run_step(tmp_path, exe, state, want=True, winget=False):
    """Runs only the Tailscale step with stand-ins: nothing is installed, opened or run."""
    get_command = "[pscustomobject]@{ Source = 'winget.exe' }" if winget else "$null"
    stubs = (
        "function Say([string]$t) { Write-Host $t }\n"
        "function Fail([string]$t) { Write-Host \"FAIL $t\"; exit 1 }\n"
        "function Invoke-Change([string]$w, [scriptblock]$d) { Write-Host \"CHANGE $w\" }\n"
        "function Update-PathFromWindows { }\n"
        "function Open-Page([string]$p) { Invoke-Change \"open $p\" { } }\n"
        "function Show-Part([string]$p) { Write-Host \"PART $p\" }\n"
        "function Wait-Until([scriptblock]$d, [int]$s) { & $d }\n"
        "function Test-Signed([string]$e, [string]$p) { $true }\n"
        f"function Get-Command {{ {get_command} }}\n"
        f"function Get-TailscaleExe {{ {exe} }}\n"
        f"function Get-TailscaleState([string]$e) {{ '{state}' }}\n"
        "$TailscaleWingetId = 'Tailscale.Tailscale'\n$TailscalePage = 'https://tailscale.com/download/windows'\n"
        "$TailscalePublisher = 'Tailscale Inc'\n$AppName = 'Tactwell'\n"
        f"$DryRun = $false\n$NoTailscale = $false\n$Yes = $true\n$State = @{{}}\n"
        f"$Want = @{{ tailscale = ${'true' if want else 'false'} }}\n"
    )
    (tmp_path / "step.ps1").write_text(stubs + step() + "\nWrite-Host \"ACCESS $PhoneAccess\"\nexit 0\n",
                                       encoding="utf-8")
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(tmp_path / "step.ps1")],
                          input="\n", capture_output=True, text=True, timeout=60)
    return done.returncode, done.stdout + done.stderr


@pytest.mark.real_powershell
@pytest.mark.skipif(shutil.which("powershell") is None, reason="needs Windows PowerShell")
@pytest.mark.parametrize("want,winget,changed", [(False, True, None), (True, False, "open https://tailscale.com"),
                                                 (True, True, "winget install Tailscale.Tailscale")])
def test_step_runs_and_never_stops(tmp_path, want, winget, changed):
    code, out = _run_step(tmp_path, "$null", "", want, winget)
    assert code == 0 and "FAIL" not in out, out
    if changed is None:
        assert "CHANGE" not in out and "PART" not in out, out
    else:
        assert f"CHANGE {changed}" in out, out


@pytest.mark.real_powershell
@pytest.mark.skipif(shutil.which("powershell") is None, reason="needs Windows PowerShell")
def test_signed_in_tailscale_asks_nothing(tmp_path):
    code, out = _run_step(tmp_path, "'C:\\Program Files\\Tailscale\\tailscale.exe'", "Running")
    assert code == 0 and "CHANGE" not in out and "signed in" in out and "ACCESS ready" in out, out


def test_services_its_installer_needs_are_checked_first_and_never_changed():
    # Tailscale's installer fails vaguely when one of these is Disabled: say which and how, and skip only this part
    common, s = helpers(), step()
    for name in ("Dnscache", "iphlpsvc", "netprofm", "WinHttpAutoProxySvc"):
        assert name in common
    assert s.index("Get-DisabledServices") < s.index("install --id $TailscaleWingetId")
    assert "going on with the rest now" in s
    code = "\n".join(line for line in (common + s).splitlines() if "Say " not in line)
    assert "Set-Service" not in code and "sc.exe" not in code  # the fix is shown, never run
