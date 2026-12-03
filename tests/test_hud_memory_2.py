"""HUD 2.0 leftovers, Basil -> Memory: the four old panels are design-system tiles, and nothing about what
Memory does changed (guesses still wait for a yes, deleting and forgetting are still explicit taps)."""
from __future__ import annotations

from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / "hud" / "src" / "components" / "Memory.tsx").read_text(
    encoding="utf-8")


def test_every_panel_is_a_tile() -> None:
    assert 'import { Card, TileHead } from "./Tile";' in SRC
    assert 'className="panel' not in SRC and 'className="label' not in SRC
    for head in ('<TileHead icon="spark" hue="violet" title="What I\'ve noticed" />',
                 # Nov 29 (HUD 2.0 Memory pass): one guess at a time, counts as numbers in the headings
                 '<TileHead icon="spark" hue="sky" title="Is this right?"><span className="chip">1 of {proposals.length}</span>',
                 '<TileHead icon="shield" hue="rose" title="Your rules"><span className="num text-[22px]">{rules.length}</span>',
                 '<TileHead icon="memory" hue="violet" title="Memories"><span className="num text-[22px]">{facts.length}</span>'):
        assert head in SRC
    assert "<Card glow" in SRC  # the guesses waiting on the user are the tile that matters now


def test_guesses_still_wait_for_a_yes() -> None:
    assert "These don't change anything until you say yes." in SRC
    assert '{ answer: "yes" }' in SRC and '{ answer: "no" }' in SRC and 'answer: "correct"' in SRC


def test_forgetting_stays_explicit() -> None:
    assert 'className="btn-danger" disabled={forget.trim().length < 2}' in SRC
    assert "del(`/api/memories/${m.id}`)" in SRC


def test_filter_fits_a_phone() -> None:
    assert 'className="input mt-2" placeholder="Filter"' in SRC  # its own full-width row under the heading


def test_memories_are_clamped_and_delete_is_behind_a_tap() -> None:
    assert "facts.slice(0, 8)" in SRC and "More ({facts.length - shown.length})" in SRC
    assert "{sel === m.id && (" in SRC  # Delete only on the row the user opened
    assert '{tools ? "Done" : "Add or forget"}' in SRC
