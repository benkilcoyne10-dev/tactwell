"""HUD 2.0 leftovers, Basil -> Learning: Basil's question is a design-system tile with an icon header (the Reflect
button and when he last reflected sit at its right), glowing only while a question waits on the user."""
from __future__ import annotations

from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / "hud" / "src" / "components" / "MindCard.tsx").read_text(
    encoding="utf-8")


def test_learning_is_a_tile_with_an_icon_header() -> None:
    assert 'import { Card, TileHead } from "./Tile";' in SRC
    assert '<Card className="p-5" glow={!!q}>' in SRC  # the glow means "this waits on you", so only with a question
    assert '<TileHead icon="spark" hue="violet" title={q ? `${NAME} has a question` : "Learning"}>' in SRC
    head = SRC[SRC.index("<TileHead"):SRC.index("</TileHead>")]
    assert 'post("/api/mind/reflect")' in head and "reflected " in head  # Reflect and the time stay in the header
    assert "deck-eyebrow" not in SRC and "hud-corners" not in SRC


def test_counts_lead_and_text_waits_for_a_tap() -> None:
    # Mind map 2.0 (req-20261129-2047-82e3): three count tiles instead of walls of lists under wide-tracked sub-heads
    assert "tracking-[0.14em]" not in SRC and "uppercase" not in SRC
    for label in ("wondering", "notes to self", "you told me"):
        assert f'label: "{label}"' in SRC
    assert "{c.rows.length}" in SRC and "{shown && (" in SRC  # a list shows only once its count is tapped
    assert "mt-1 line-clamp-3" in SRC and "{reading && <Journal" in SRC  # three lines; the journal opens on a tap
