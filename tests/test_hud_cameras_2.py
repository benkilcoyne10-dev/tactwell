"""HUD 2.0 leftovers, Home → Cameras: design-system tiles, and one honest tile while there are no cameras."""
from __future__ import annotations

from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / "hud" / "src" / "components" / "Vision.tsx").read_text(
    encoding="utf-8")


def test_cameras_use_the_design_system_tiles() -> None:
    assert 'import { Card, TileHead } from "./Tile";' in SRC
    assert '<TileHead icon="vision" hue="amber" title={c.name}>' in SRC
    assert '<TileHead icon="spark" hue="sky" title="Ask the cameras" />' in SRC
    assert 'className="panel' not in SRC  # every old panel is a deck-card now


def test_no_cameras_shows_one_tile_and_no_ask_box() -> None:
    """While the house is off the page says so in one line, and the dead "Ask the cameras" box isn't drawn."""
    empty = SRC[SRC.index("if (cams.data && !list.length)"):SRC.index("return (\n    <div className=\"grid")]
    assert ">Not connected yet<" in empty and "Ask the cameras" not in empty
    assert empty.count("<p ") == 1  # one line, not a paragraph


def test_status_lines_are_short() -> None:
    assert "Camera reads need an Anthropic API key; frames still update." not in SRC
    assert "Reads need an Anthropic key; frames still update." in SRC


def test_upload_stays_simulator_only() -> None:
    """Uploading a test image is a simulator tool; the restyle never shows it on a live house."""
    assert 'basil.state?.hardware === "simulator" && (' in SRC
