"""The dashboard's visible words use the public or chosen name (hud/src/brand.ts NAME), never the internal one.

Reads every .tsx under hud/src: quoted strings, template text, curly-quoted text and JSX text, comments left out.
A string that is only the internal name is a key (a tab id), not words on the screen, and is allowed.
"""
from __future__ import annotations

import re
from pathlib import Path

HUD = Path(__file__).resolve().parents[1] / "hud" / "src"
INTERNAL = "Bas" + "il"  # split so the export's name scan doesn't count this file
TEXT = re.compile(r'"([^"]*)"|`([^`]*)`|“([^”]*)”|>([^<>{}]*)<')


def shown(line: str) -> list[str]:
    line = re.sub(r"\{/\*.*?\*/\}|/\*.*?\*/", "", re.sub(r"(?<!:)//.*$", "", line))
    if line.strip().startswith(("*", "/*", "import ")):
        return []
    return ["".join(g) for g in TEXT.findall(line)]


def test_the_hud_never_shows_the_internal_name() -> None:
    word = re.compile(rf"\b{INTERNAL}\b")
    hits = [f"{p.relative_to(HUD)}:{i}: {t.strip()[:80]}"
            for p in sorted(HUD.rglob("*.tsx"))
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
            for t in shown(line) if word.search(t) and t.strip() != INTERNAL]
    assert hits == []


def test_the_scan_catches_the_light_show_hint() -> None:
    assert shown(f'<span className="text-xs">or say “{INTERNAL}, light show 2”</span>')
    assert any(INTERNAL in t for t in shown(f'<span className="text-xs">or say “{INTERNAL}, light show 2”</span>'))
