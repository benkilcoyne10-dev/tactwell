"""The one-click installer, checked by reading it. Nothing here runs the installer or the release builder."""
import ast
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FILES = [ROOT / "Install Tactwell.cmd", *sorted((ROOT / "installer").glob("*.cmd")),
         *sorted((ROOT / "installer").glob("*.ps1"))]


def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_installer_files_are_filled_in_and_plain():
    assert len(FILES) == 9
    for path in FILES:
        data = path.read_bytes()
        assert data.isascii() and b"{{" not in data, path.name
        if path.suffix == ".cmd":   # cmd.exe needs CRLF; PowerShell does not care
            assert data.count(b"\n") == data.count(b"\r\n"), path.name


def test_installer_never_touches_windows_settings_or_fetches_scripts():
    banned = re.compile(r"Set-ExecutionPolicy|Set-MpPreference|NetFirewallRule|\breg\s+add\b|schtasks|Unblock-File|"
                        r"Invoke-Expression|\biex\b|Invoke-WebRequest|DownloadFile|DownloadString|Start-BitsTransfer|"
                        r"RunAs\b|(?<!Get-ItemProperty ')HKLM:", re.I)  # reading whether UAC is on is fine, any other use isn't
    assert banned.search("Set-ItemProperty 'HKLM:\\x'") and banned.search("Remove-ItemProperty 'HKLM:\\x'")
    for path in FILES:
        assert not banned.search(path.read_text(encoding="utf-8")), path.name


def test_names_the_model_the_app_asks_for():
    # 0.1.5: the installer makes tactwell-fast from its Modelfile, and the app prefers it while nobody chose a model;
    # an older version's "tactwell" copy is still what the app falls back to, and the installer never removes it
    assert "$AppModel = 'tactwell'" in text("installer/common.ps1")
    assert "$FastModel = 'tactwell-fast'" in text("installer/common.ps1")
    assert 'env.get("BASIL_LOCAL_LLM_MODEL", "tactwell")' in text("basil/config.py")
    install = text("installer/install.ps1")
    assert "create $FastModel -f (Join-Path $Root $FastModelfile)" in install
    assert "ollama rm $AppModel $LocalModel" in install and "& $ollama rm" not in install


def test_start_ps1_checks_both_installs_and_skips_the_test_tools():
    start = text("start.ps1")
    assert start.index("pip install --upgrade pip") < start.index("pip could not update itself") < start.index('-e "."')
    assert ".[dev]" not in start


def test_release_builder_parses_and_ships_the_documents():
    src = text("scripts/build_release.py")
    ast.parse(src)
    assert 'PY_TAG = "314"' in src and '"3.11' not in src
    for rel in ("NOTICE.md", "docs/PRIVACY.md", "CHANGELOG.md", "LICENSE"):
        assert f'"{rel}"' in src and (ROOT / rel).is_file()
    assert tomllib.loads(text("pyproject.toml"))["project"]["dependencies"]


@pytest.mark.real_powershell
@pytest.mark.skipif(shutil.which("powershell") is None, reason="needs Windows PowerShell")
def test_powershell_parses_every_script():
    # ParseFile reads the script; it does not run it
    for path in [p for p in FILES if p.suffix == ".ps1"] + [ROOT / "start.ps1"]:
        cmd = ("$e=$null; [void][Management.Automation.Language.Parser]::ParseFile('"
               + str(path).replace("'", "''") + "', [ref]$null, [ref]$e); $e | % { $_.Message }; exit @($e).Count")
        done = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, f"{path.name}: {done.stdout}"


def test_uninstaller_mentions_python_only_when_this_pc_needed_it():
    script = text("installer/uninstall.ps1")
    guard = script.index("if (-not (Get-BundledPython $InstallRoot))")
    assert script.index("Python or Node.js") > guard
    assert "are still installed" not in script


def test_one_zip_notices_cover_what_it_redistributes():
    notices = text("LICENSES/THIRD-PARTY-NOTICES.md")
    for part in ("OpenSSL", "SQLite", "OpenBLAS", "GCC-exception", "Independent JPEG Group", "FreeType Project",
                 "llhttp", "LibYAML", "Microsoft", "onnxruntime", "ThirdPartyNotices.txt", "Whisper base.en"):
        assert part in notices, part
    for name in ("Python-3.14-incorporated-software.txt", "Rust-crates.md", "Dashboard-build-tools.txt", "Geist-OFL.txt",
                 "Other-licence-texts.md", "curl-cffi-native.md"):
        assert name in notices and (ROOT / "LICENSES" / name).is_file(), name
    other = text("LICENSES/Other-licence-texts.md")
    for part in ("dedicated to the public", "XZ Utils", "Permission to use, copy, modify", "LibTom license", "LLVM Exceptions",
                 "UNICODE, INC."):
        assert part in other, part
    assert "@" not in text("LICENSES/Rust-crates.md")   # crate authors by name only
    assert '"LICENSES"' in text("scripts/build_release.py")


def _terms_step() -> str:
    script = text("installer/install.ps1").replace("\r\n", "\n")
    start = script.index("    Say ''\n    Get-Content -LiteralPath (Join-Path $PSScriptRoot 'END-USER-TERMS.txt')")
    return script[start:script.index("\n}\n\n\nfunction Request-Install", start)]


def test_terms_ship_and_are_asked_before_the_first_change():
    script = text("installer/install.ps1")
    assert "Microsoft" in text("installer/END-USER-TERMS.txt")
    assert script.index("Type agree and press Enter") < script.index("Invoke-Change")
    assert "$Yes" not in _terms_step()


@pytest.mark.real_powershell
@pytest.mark.skipif(shutil.which("powershell") is None, reason="needs Windows PowerShell")
@pytest.mark.parametrize("flag,answer,accepted", [("$false", "agree", True), ("$false", "yes", False),
                                                  ("$false", "", False), ("$true", "", True)])
def test_terms_need_agreement(tmp_path, flag, answer, accepted):
    # runs only the terms step, with stand-ins for the installer's own Say and Fail: nothing is installed
    (tmp_path / "END-USER-TERMS.txt").write_text(text("installer/END-USER-TERMS.txt"), encoding="ascii")
    (tmp_path / "step.ps1").write_text(
        "function Say([string]$t) { Write-Host $t }\nfunction Fail([string]$t) { Write-Host $t; exit 1 }\n"
        f"$AcceptTerms = {flag}\n$DryRun = $false\n$Yes = $true\n$Root = $PSScriptRoot\n"
        "$TermsAccepted = 'terms-accepted.txt'\n" + _terms_step() + "\nexit 0\n", encoding="utf-8")
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(tmp_path / "step.ps1")],
                          input=answer + "\n", capture_output=True, text=True, timeout=60)
    assert (done.returncode == 0) is accepted, done.stdout + done.stderr
    assert "Terms for the Microsoft files" in done.stdout
    assert (tmp_path / "terms-accepted.txt").is_file() is accepted


@pytest.mark.real_powershell
@pytest.mark.skipif(sys.platform != "win32" or shutil.which("powershell") is None, reason="needs Windows PowerShell")
def test_launchers_wait_for_the_terms(tmp_path):
    # a stand-in release folder: empty Python, and a port that reads as busy so that nothing can ever start
    for rel in ("installer", "runtime/python", ".venv", "hud/dist"):
        (tmp_path / rel).mkdir(parents=True)
    for rel in ("start.ps1", "installer/common.ps1", "installer/launch.ps1", "installer/run-bundled.ps1"):
        shutil.copy(ROOT / rel, tmp_path / rel)
    for rel in ("pyproject.toml", ".env", ".venv/.installed", "hud/dist/index.html", "runtime/python/python.exe",
                "MANIFEST.sha256"):
        (tmp_path / rel).write_text("", encoding="ascii")
    with open(tmp_path / "installer/common.ps1", "a", encoding="utf-8") as f:
        f.write("\nfunction Test-AppRunning { $false }\nfunction Test-PortBusy { $true }\n")

    def run(script, *args):
        done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(tmp_path / script),
                               *args], input="\n", capture_output=True, text=True, timeout=60)
        return done.stdout + done.stderr

    for script, args in (("installer/launch.ps1", ["-FromInstaller"]), ("installer/run-bundled.ps1", []),
                         ("start.ps1", [])):
        assert "agree to the terms" in run(script, *args), script
    (tmp_path / "installer/terms-accepted.txt").write_text("accepted", encoding="ascii")
    assert "Another program" in run("installer/launch.ps1", "-FromInstaller")


def test_release_zip_leaves_out_the_owners_work_notes(tmp_path):
    """BACKLOG.md, CHANGELOG_AUTO.md and the overnight prompt name the owner and his folders; a zip built straight
    from a git archive must still leave them out (the scanned public export already does)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("build_release", ROOT / "scripts" / "build_release.py")
    br = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(br)
    app = tmp_path / "app"
    for rel in ("basil/__init__.py", "hud/dist/index.html", "README.md", "BACKLOG.md", "CHANGELOG_AUTO.md",
                "RESEARCH_LOG.md", "scripts/overnight_prompt.md", "scripts/release_scan.py"):
        (app / rel).parent.mkdir(parents=True, exist_ok=True)
        (app / rel).write_text("x\n", encoding="utf-8")
    copied = br.stage_app(str(app), str(tmp_path / "out"))
    assert sorted(copied) == ["README.md", "basil/__init__.py", "hud/dist/index.html", "scripts/release_scan.py"]
