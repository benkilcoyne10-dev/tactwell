"""Every PowerShell Basil ships, files and embedded scripts alike, parses. Parsed only: none of it is run."""
from __future__ import annotations

import base64
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from basil import autostart, bluetooth, supervise
from basil.cos import securitywatch

ROOT = Path(__file__).resolve().parent.parent
EXE = shutil.which("powershell.exe")
pytestmark = [pytest.mark.real_powershell,
              pytest.mark.skipif(sys.platform != "win32" or EXE is None, reason="needs Windows PowerShell")]

# reads each file and asks the parser for its errors; the scripts are text here and are never invoked
PARSER = r"""
Get-ChildItem -LiteralPath $env:PARSE_DIR -File | ForEach-Object {
  $errs = $null
  $text = [IO.File]::ReadAllText($_.FullName)
  [void][System.Management.Automation.Language.Parser]::ParseInput($text, [ref]$null, [ref]$errs)
  foreach ($e in $errs) { "{0} line {1}: {2}" -f $_.Name, $e.Extent.StartLineNumber, $e.Message }
  "parsed {0}" -f $_.Name
}
"""


def _parse(scripts: dict[str, str], folder: Path, env_dir: str = "PARSE_DIR") -> list[str]:
    import os

    for name, text in scripts.items():
        (folder / name).write_text(text, encoding="utf-8-sig")
    encoded = base64.b64encode(PARSER.encode("utf-16-le")).decode()
    done = subprocess.run([str(EXE), "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                          env={**os.environ, env_dir: str(folder)}, capture_output=True, text=True, timeout=120,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert done.returncode == 0, done.stderr
    return [line for line in done.stdout.splitlines() if line.strip()]


def _shortcut_scripts(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, str]:
    """The two scripts that are built at run time, caught before they reach PowerShell."""
    caught: list[str] = []
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(supervise.subprocess, "run", lambda cmd, **kw: caught.append(cmd[-1]))
    supervise.install()
    autostart.enable(appdata=str(tmp_path), run=lambda cmd, **kw: caught.append(cmd[-1]))
    monkeypatch.undo()
    return {"supervise-shortcut.ps1": caught[0], "autostart-shortcut.ps1": caught[1]}


def test_every_script_parses(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    files = [*sorted((ROOT / "scripts").rglob("*.ps1")), *sorted(ROOT.glob("*.ps1"))]
    scripts = {"__".join(f.relative_to(ROOT).parts): f.read_text(encoding="utf-8-sig") for f in files}
    assert "scripts__phonelink_ui.ps1" in scripts
    for module in (bluetooth, securitywatch):
        found = {f"{module.__name__}.{name}.ps1": value for name, value in vars(module).items()
                 if name.endswith("_PS") and isinstance(value, str)}
        assert found, module.__name__
        scripts.update(found)
    template = scripts.pop("basil.bluetooth._SET_PS.ps1")  # filled with the radio state before it runs
    scripts.update({f"bluetooth-set-{state}.ps1": template % state for state in ("On", "Off")})
    scripts.update(_shortcut_scripts(monkeypatch, tmp_path))
    folder = tmp_path / "parse"
    folder.mkdir()
    out = _parse(scripts, folder)
    assert [line for line in out if not line.startswith("parsed ")] == []
    assert len(out) == len(scripts)


def test_a_broken_script_is_reported(tmp_path: Path) -> None:
    out = _parse({"broken.ps1": "if ($true) { 'no closing brace'"}, tmp_path)
    assert any(line.startswith("broken.ps1 line 1:") for line in out)

