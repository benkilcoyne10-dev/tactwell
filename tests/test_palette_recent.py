"""Command palette, recent and suggested: Ctrl+K opens on what the user ran last and what fits right now.

Ordering, recents and the context rules are unit-tested in hud/tests/palette.test.ts; this pins the wiring and
the safety line: the palette can lock up, never unlock or open the garage."""
from __future__ import annotations

import re
from pathlib import Path

HUD = Path(__file__).resolve().parent.parent / "hud"
PALETTE = HUD / "src" / "components" / "CommandPalette.tsx"


def test_palette_uses_recent_and_suggested() -> None:
    src = PALETTE.read_text(encoding="utf-8")
    assert 'const RECENT_KEY = "basil.palette.recent"' in src
    assert "pushRecent(recent, c.id)" in src and "paletteOrder(" in src and "contextCommandIds(" in src
    assert 'api<{ suggest?: Suggestion[] }>("/api/today")' in src  # only fetched when the palette opens
    lib = (HUD / "src" / "lib.ts").read_text(encoding="utf-8")
    for fn in ("export function pushRecent(", "export function contextCommandIds(", "export function paletteOrder("):
        assert fn in lib
    assert "tests/palette.test.ts" in (HUD / "package.json").read_text(encoding="utf-8")


def test_palette_never_unlocks_or_opens() -> None:
    src = PALETTE.read_text(encoding="utf-8")
    assert "locked: false" not in src and "open: true" not in src
    lib = (HUD / "src" / "lib.ts").read_text(encoding="utf-8")
    block = re.split(r"\r?\n}\r?\n", lib.split("export function contextCommandIds", 1)[1], maxsplit=1)[0]
    pushed = set(re.findall(r'out\.push\("([^"]+)"\)', block))
    assert pushed == {"lockup", "lights:off", "protocol:goodnight", "brief"}  # nothing that unlocks or opens
