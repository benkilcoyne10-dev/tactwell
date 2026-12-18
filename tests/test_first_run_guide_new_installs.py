"""A new install shows the first-run pack picker; an update leaves the person's settings as they were.

Every install path makes .env from .env.example, and only when there is no .env yet, so the switch is on in
.env.example and nowhere else.
"""
from __future__ import annotations

import re
from pathlib import Path

from basil import packs

ROOT = Path(__file__).resolve().parents[1]


def _env_lines(text: str) -> dict[str, str]:
    return dict(m.groups() for m in re.finditer(r"(?m)^([A-Z_]+)=(.*)$", text))


def test_the_settings_a_new_install_starts_from_turn_the_picker_on():
    assert _env_lines((ROOT / ".env.example").read_text(encoding="utf-8")).get(packs.ENV) == "on"


def test_every_install_path_copies_the_example_only_when_there_is_no_settings_file():
    guarded = {
        "start.ps1": r'if \(-not \(Test-Path "\.env"\)\) \{\s*Copy-Item "\.env\.example" "\.env"',
        "start.sh": r"if \[ ! -f \.env \]; then\s*cp \.env\.example \.env",
        "installer/common.ps1": r"if \(-not \(Test-Path -LiteralPath \$envFile\)\) \{\s*Copy-Item -LiteralPath \(Join-Path \$Root '\.env\.example'\)",
        "installer/run-bundled.ps1": r"if \(-not \(Test-Path -LiteralPath \$envFile\)\) \{\s*Invoke-Change 'make your \.env settings file from \.env\.example' \{\s*Copy-Item",
        "installer/mac/install.sh": r'\[ -f "\$ROOT/settings\.env" \] \|\| cp "\$ROOT/app/\.env\.example" "\$ROOT/settings\.env"',
        "installer/mac/Install Tactwell.command": r"if \[ ! -f app/\.env \]; then\s*cp app/\.env\.example app/\.env",
    }
    for name, pattern in guarded.items():
        text = (ROOT / name).read_text(encoding="utf-8")
        assert re.search(pattern, text), name
        # no path writes the switch itself, so an update from 0.1.x keeps its .env exactly as it was
        assert packs.ENV not in text, name
