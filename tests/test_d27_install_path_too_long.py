"""D27-8: a folder path too long for the release's deepest files gets its own message.

Explorer's Extract All, and Python without long paths turned on, stop at 259 characters. The deepest files in
runtime\\python\\Lib\\site-packages need about 156 of them after the release folder, so a deep OneDrive Desktop
folder runs out. Before this, the installer said files were missing and to download the zip again, which
can't help. PowerShell can't run here: this reads the scripts.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INSTALL = ROOT / "installer" / "install.ps1"
COMMON = ROOT / "installer" / "common.ps1"


def test_common_measures_the_longest_release_path():
    text = COMMON.read_text(encoding="ascii")
    assert re.search(r"^\$MaxPath = 259$", text, re.M)
    body = text[text.index("function Get-LongestReleasePath"):text.index("# ---- Free local chat with Ollama")]
    assert "$ManifestName" in body and "return $Root.Length + 1 + $longest" in body
    assert "HKLM" not in text.upper()   # the installer reads no Windows settings


def test_install_says_too_long_before_saying_missing():
    text = INSTALL.read_text(encoding="ascii")
    longest = text.index("$longest = Get-LongestReleasePath $Root")
    early = text.index("if ($longest -gt $MaxPath) {")
    check = text.index("$problems = Get-BundledProblems $Root")
    late = text.index("if ($longest -gt $MaxPath) { Fail $tooLong }")
    missing = text.index("are missing or don't match the release")
    assert longest < early < check < late < missing
    msg = text[text.index("$tooLong = "):early]
    assert "too long" in msg and "$env:USERPROFILE" in msg and "Nothing was changed" in msg
