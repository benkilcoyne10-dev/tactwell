"""D15-14a: the admin setup never trusts a C:\\ProgramData\\BasilAdmin (or its inbox / results) that it didn't make.

Any account may make folders in ProgramData. If one already holds an inbox that is a junction to another folder,
icacls follows it: setup would give the user's account "add files" on that folder, and the helper (SYSTEM) would
delete old files there on every run. PowerShell can't run here, so these read the script itself.
"""
from __future__ import annotations

import re
from pathlib import Path

SETUP = Path(__file__).resolve().parent.parent / "scripts" / "admin" / "setup-admin-helper.ps1"


def _function(text: str, name: str) -> str:
    start = text.index(f"function {name} {{")
    depth, i = 0, text.index("{", start)
    while True:
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        i += 1
        if depth == 0:
            return text[start:i]


def test_a_plain_admin_owned_folder_is_checked_before_any_grant():
    body = _function(SETUP.read_text(encoding="ascii"), "Install-DataFolders")
    first_grant = body.index("Invoke-Icacls")
    assert "Assert-PlainFolder $DataDir" in body[:first_grant]
    # inbox and results: checked (or made fresh) after the data folder is locked, before their own icacls
    lock = body.index("Invoke-Icacls $DataDir '/inheritance:r'")
    loop = body.index("foreach ($d in @($inbox, $results))")
    assert lock < loop < body.index("Invoke-Icacls $results") and loop < body.index("Invoke-Icacls $inbox")
    assert "Assert-PlainFolder $d" in body[loop:body.index("Invoke-Icacls $results")]
    # nothing makes inbox or results with -Force (which accepts a junction that's already there)
    assert not re.search(r"New-Item[^\n]*(\$inbox|\$results|\$d)[^\n]*-Force", body)


def test_the_check_refuses_links_and_folders_someone_else_owns():
    check = _function(SETUP.read_text(encoding="ascii"), "Assert-PlainFolder")
    assert "ReparsePoint" in check and "PSIsContainer" in check
    assert "GetOwner" in check and "$SidSystem" in check and "$SidAdmins" in check
    assert check.count("throw") >= 2
