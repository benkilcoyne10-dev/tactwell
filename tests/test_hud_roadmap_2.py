"""HUD 2.0 leftovers, Basil -> Roadmap: the roadmap header, "How Basil changed" and the user's picks are design-system
tiles with icon headers; the picks still glow, since they're the ones built first."""
from __future__ import annotations

from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / "hud" / "src" / "components" / "Roadmap.tsx").read_text(
    encoding="utf-8")


def test_headers_are_tiles() -> None:
    assert 'import { Card, TileHead } from "./Tile";' in SRC
    assert '<TileHead icon="flag" hue="violet" title={`${NAME}\'s roadmap`}>' in SRC
    assert '<TileHead icon="activity" hue="violet" title={`How ${NAME} changed`} />' in SRC
    assert '<TileHead icon="target" hue="amber" title="Your picks · built first" />' in SRC
    assert '<Card className="p-4" glow>' in SRC  # the picks keep their glow
    for old in ("deck-eyebrow\">Basil's roadmap", "How Basil changed</div>", "text-warm\">★ Your picks"):
        assert old not in SRC


def test_the_count_and_filters_stay_in_the_header_tile() -> None:
    start = SRC.index("title={`${NAME}'s roadmap`}")
    head = SRC[start:SRC.index("</Card>", start)]
    assert "<CountUp value={data.done} /> shipped · <CountUp value={data.open} /> to go" in head
    assert 'placeholder="Search the roadmap"' in head and "★ Starred" in head
