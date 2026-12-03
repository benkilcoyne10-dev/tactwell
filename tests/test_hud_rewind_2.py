"""HUD 2.0 leftovers, Basil -> Rewind: every section is a design-system tile with an icon header."""
from __future__ import annotations

from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / "hud" / "src" / "components" / "Rewind.tsx").read_text(
    encoding="utf-8")


def test_sections_are_tiles() -> None:
    sec = SRC[SRC.index("function Section("):]
    sec = sec[:sec.index("\n}\n")]
    assert 'import { Card, TileHead } from "./Tile";' in SRC
    assert '<TileHead icon={icon} hue="violet" title={title} />' in sec
    assert "deck-eyebrow" not in sec and "<Card" in sec


def test_the_day_header_still_glows() -> None:
    assert 'className="deck-card deck-card-glow p-5"' in SRC
