"""D27-8: the temp-folder check also catches %TEMP% in its short 8.3 form.

With a space or a long user name, %TEMP% is often C:\\Users\\USERNA~1\\AppData\\Local\\Temp, and GetFullPath
doesn't expand that, so a folder opened from a zip in Temp passed the check. PowerShell can't run here: this
reads the script.
"""
from __future__ import annotations

import re
from pathlib import Path

INSTALL = Path(__file__).resolve().parent.parent / "installer" / "install.ps1"


def _text() -> str:
    return INSTALL.read_text(encoding="ascii")


def test_long_temp_path_is_checked_too():
    text = _text()
    assert "Join-Path $env:LOCALAPPDATA 'Temp'" in text


def test_temp_fail_uses_every_temp_folder():
    text = _text()
    fail = text.index("This looks like a temporary folder")
    gate = text.rfind("\nif (", 0, fail)
    line = text[gate:fail]
    assert "$inTemp" in line and "GetFullPath($env:TEMP)" not in line
    assert re.search(r"\$tempDirs = @\(\$env:TEMP, \$env:TMP,", text)
