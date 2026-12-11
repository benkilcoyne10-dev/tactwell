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
                 # One guess at a time, counts as numbers in the headings
                 '<TileHead icon="spark" hue="sky" title="Is this right?"><span className="chip">1 of {proposals.length}</span>',
                 '<TileHead icon="shield" hue="rose" title="Your rules"><span className="num text-[22px]">{rules.length}</span>',
                 '<TileHead icon="memory" hue="violet" title="What I know about you"><span className="num text-[22px]">{facts.length}</span>'):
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


def test_what_it_knows_can_be_read_edited_and_forgotten() -> None:
    assert "Kept on this computer and nowhere else." in SRC
    assert "patch(`/api/memories/${m.id}`, { content: edit.words })" in SRC  # edit, in the user's own words
    assert "disabled={!edit.words.trim() || edit.words.trim() === m.content}" in SRC  # never saved empty
    assert "window.confirm(`Forget this?" in SRC and ">Forget</button>" in SRC  # forgetting asks first


def test_closeness_is_offered_at_first_run_and_in_settings() -> None:
    parts = Path(__file__).resolve().parent.parent / "hud" / "src" / "components"
    picker = (parts / "ClosenessPicker.tsx").read_text(encoding="utf-8")
    card = (parts / "AssistantCard.tsx").read_text(encoding="utf-8")
    assert 'CLOSENESS: Closeness[] = ["reserved", "warm", "close"]' in picker
    assert 'useState<Closeness>("warm")' in picker  # warm until the saved choice loads
    assert 'post("/api/persona", { closeness: c })' in picker and 'role="radiogroup"' in picker
    first_run = card[card.index("export function FirstRun"):]
    settings = card[card.index("export default function AssistantCard"):card.index("export function FirstRun")]
    assert "<ClosenessPicker />" in first_run and "<ClosenessPicker />" in settings
    low = picker.lower()
    for word in ("friend", "streak", "miss you", "basil"):  # a chief of staff, no bait, no fixed name
        assert word not in low
