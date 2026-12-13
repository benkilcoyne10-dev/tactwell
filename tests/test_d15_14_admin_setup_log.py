"""D15-14b: the elevated half of the admin setup writes its log where only administrators write.

%TEMP% belongs to the user's account (and the account can point TEMP anywhere), so an administrator writing a
fixed file name there is a write the account can aim at any file. PowerShell can't run here: this reads the script.
"""
from __future__ import annotations

import re
from pathlib import Path

SETUP = Path(__file__).resolve().parent.parent / "scripts" / "admin" / "setup-admin-helper.ps1"


def test_setup_log_is_not_in_temp():
    text = SETUP.read_text(encoding="ascii")
    line = re.search(r"^\$SetupLog = (.+)$", text, re.M).group(1)
    assert "TEMP" not in line.upper() and "$DataDir" in line
    # the elevated half writes it only into a data folder an administrator owns
    write = next(l for l in text.splitlines() if "WriteAllLines($SetupLog" in l)
    assert write.index("Assert-PlainFolder $DataDir") < write.index("WriteAllLines")
