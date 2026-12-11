"""The uninstall .cmd hands back the script's exit code (it used to end "& pause & exit /b", which said 0 to a caller
even when uninstall.ps1 refused), and still pauses so a double-click shows the message. Run for real on Windows."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CMD = ROOT / "installer" / "Uninstall Tactwell.cmd"


@pytest.mark.skipif(sys.platform != "win32", reason="cmd.exe")
@pytest.mark.parametrize("code", [0, 3])
def test_uninstall_cmd_returns_the_scripts_exit_code(tmp_path: Path, code: int) -> None:
    shutil.copy(CMD, tmp_path / CMD.name)
    (tmp_path / "uninstall.ps1").write_text(f'Write-Host "said {code}" $args\r\nexit {code}\r\n', encoding="utf-8")
    # stdin is empty, so pause returns at once; it still runs (its prompt is in the output)
    run = subprocess.run(["cmd.exe", "/d", "/c", "call", str(tmp_path / CMD.name), "-DryRun"], input="",
                         capture_output=True, text=True, timeout=60)
    assert f"said {code} -DryRun" in run.stdout  # the words reach uninstall.ps1 through the copy in %TEMP%
    assert "Press any key" in run.stdout
    assert run.returncode == code, run.stdout + run.stderr


def test_install_cmd_already_returns_its_code_after_the_pause() -> None:
    lines = (ROOT / "Install Tactwell.cmd").read_text(encoding="utf-8").split()
    text = " ".join(lines)
    assert 'set "RC=%ERRORLEVEL%"' in text and text.endswith("pause exit /b %RC%")


@pytest.mark.skipif(sys.platform != "win32", reason="cmd.exe")
def test_uninstall_cmd_is_quiet_when_its_folder_is_removed(tmp_path: Path) -> None:
    # -DeleteEverything removes the folder the .cmd runs from: no "cannot find the path" and still exit 0
    app = tmp_path / "Tactwell"
    app.mkdir()
    shutil.copy(CMD, app / CMD.name)
    (app / "uninstall.ps1").write_text(
        "Remove-Item -LiteralPath $PSScriptRoot -Recurse -Force\r\nWrite-Host 'removed'\r\nexit 0\r\n", encoding="utf-8")
    run = subprocess.run(["cmd.exe", "/d", "/c", "call", str(app / CMD.name)], input="", capture_output=True,
                         text=True, timeout=60)
    assert "removed" in run.stdout and not app.exists()
    assert "cannot find the path" not in (run.stdout + run.stderr).lower(), run.stdout + run.stderr
    assert run.returncode == 0, run.stdout + run.stderr
