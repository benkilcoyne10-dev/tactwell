"""HUD 2.0 leftovers, Tasks -> the WatchList above the Inbox: a design-system tile with a count, still hidden
when Basil isn't watching for anything, and Stop still one tap per watch."""
from __future__ import annotations

from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / "hud" / "src" / "components" / "WatchList.tsx").read_text(
    encoding="utf-8")


def test_is_a_tile_with_a_count() -> None:
    assert 'import { Card, TileHead } from "./Tile";' in SRC
    assert '<TileHead icon="send" hue="sky" title="Watching the inbox for">' in SRC
    assert "{watches.length}</span>" in SRC
    assert "deck-eyebrow" not in SRC


def test_hidden_when_nothing_is_watched() -> None:
    assert "if (!watches.length) return null;" in SRC


def test_stop_is_one_tap_and_says_what_happened() -> None:
    assert "post(`/api/watches/${w.id}/remove`)" in SRC
    assert "Stopped watching for ${w.term}" in SRC and "Couldn't stop that watch" in SRC
