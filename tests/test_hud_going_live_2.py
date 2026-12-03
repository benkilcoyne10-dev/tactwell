"""HUD 2.0 leftovers, Connections -> Going live: the design-system tile, and copy that no longer says the house
runs on a simulator (Basil runs with the house off until Home Assistant is live)."""
from __future__ import annotations

from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / "hud" / "src" / "components" / "GoingLive.tsx").read_text(
    encoding="utf-8")


def test_uses_the_design_system_tile() -> None:
    assert 'import { Card, TileHead } from "./Tile";' in SRC
    assert '<TileHead icon="home" hue="amber" title="Going live">' in SRC
    assert 'className="panel' not in SRC and 'className="title"' not in SRC


def test_progress_and_recheck_stay() -> None:
    assert "`${data.done} of ${data.total}`" in SRC
    assert 'title="Check again" onClick={() => void list.reload()}' in SRC
    assert "style={{ width: `${pct}%` }}" in SRC


def test_copy_doesnt_mention_a_simulator() -> None:
    assert "simulator" not in SRC.lower()
    assert "Each step to the real house, checked live." in SRC


def test_device_map_draft_never_replaces_the_map() -> None:
    """The one action here only drafts: it needs Home Assistant reachable and says it never replaces the map."""
    assert "disabled={!data?.ha_reachable || act.busy}" in SRC
    assert "it never replaces your map." in SRC
