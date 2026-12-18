"""D27-8: -DeleteEverything won't remove the real Desktop or Documents when OneDrive moved them.

With OneDrive backup on, Desktop is ...\\OneDrive\\Desktop (or OneDrive - Company\\Desktop), which the old guard,
built from %USERPROFILE%\\Desktop, didn't cover. PowerShell can't run here: this reads the scripts.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UNINSTALL = ROOT / "installer" / "uninstall.ps1"


def test_guard_uses_the_folders_windows_reports():
    text = UNINSTALL.read_text(encoding="ascii")
    guard = text.index("$notThese -contains $InstallRoot")
    before = text[:guard]
    assert "[Environment]::GetFolderPath($known)" in before
    loop = next(l for l in before.splitlines() if l.startswith("foreach ($known in"))
    assert "'Desktop'" in loop and "'MyDocuments'" in loop
    assert "$env:OneDriveCommercial" in before[before.index("$notThese = @("):]


def test_installer_scripts_stay_ascii():
    # Windows PowerShell 5.1 reads a script without a byte-order mark as the PC's code page
    for name in ("install.ps1", "common.ps1", "uninstall.ps1"):
        (ROOT / "installer" / name).read_bytes().decode("ascii")
