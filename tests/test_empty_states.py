"""Empty states say what will appear and when, never a bare "Nothing."

Slice 1: digest, open loops, rewind. Slice 2: the copy for the rest moved into hud/src/empty.ts
(calendar, ambient calendar, workouts, habits, upkeep, errors, skills, motion, Fresh Start,
notifications), each entry at least two sentences in every wit setting."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

HUD = Path(__file__).resolve().parent.parent / "hud" / "src"
COMPONENTS = HUD / "components"
EMPTY_TS = HUD / "empty.ts"
BARE = re.compile(r">\s*(Nothing new\.|Nothing open\.|Nothing recorded for this day yet\.)\s*<")

# The bare one-liners slice 2 replaced; none may come back as a literal in a component.
BANNED = [
    "No workouts logged.",
    "Nothing on the calendar for the next two days.</p>",
    "Nothing on the calendar. Enjoy it.</p>",
    "Nothing in the log. Good.</p>",
    ': "Nothing yet"',
    "Put one at <code>",
]
# the wall's agenda (and its empty line) moved from Ambient into StationHome on Nov 28
USERS = ["Health", "StationHome", "Today", "Systems", "Skills", "Streaks", "Upkeep", "FreshStart", "HomeMap"]


@pytest.mark.parametrize("name", ["MissedDigest.tsx", "Tasks.tsx", "Rewind.tsx"])
def test_fixed_empty_states_explain_what_comes_and_when(name):
    text = (COMPONENTS / name).read_text(encoding="utf-8")
    assert not BARE.search(text), f"{name} still has a bare empty state"


def test_open_loops_empty_state_names_both_ways_in():
    text = (COMPONENTS / "Tasks.tsx").read_text(encoding="utf-8")
    assert "say track it" in text and "3 days without a reply" in text


def _entries() -> dict[str, list[str]]:
    src = EMPTY_TS.read_text(encoding="utf-8")
    body = src.split("export const EMPTY = {", 1)[1].split("\n};", 1)[0]
    out: dict[str, list[str]] = {}
    for m in re.finditer(r'^  (\w+): \(wit: Wit = "light"\) => pick\(wit,(.*?)\),$', body, re.S | re.M):
        # off, light, full; a missing or null light is plain's sentence and a missing full is light's (pick())
        raw = [a or None for a in re.findall(r'["`]((?:[^"`\\]|\\.)*)["`]|\bnull\b', m.group(2))]
        plain = raw[0]
        light = raw[1] if len(raw) > 1 and raw[1] is not None else plain
        full = raw[2] if len(raw) > 2 else light
        out[m.group(1)] = [plain, light, full]
    return out


def test_every_shared_empty_state_says_what_and_when():
    entries = _entries()
    assert len(entries) >= 12, sorted(entries)
    for key, texts in entries.items():
        assert len(texts) == 3, (key, texts)  # off / light / full
        for t in texts:
            sentences = [s for s in re.split(r"(?<=[.!?])\s+", t) if s]
            assert len(sentences) >= 2, f"{key}: bare empty state {t!r}"
            assert len(t) <= 160, f"{key}: too long for a card {t!r}"


def test_empty_states_never_nag():
    for key, texts in _entries().items():
        for t in texts:
            assert not re.search(r"grab your|don't forget|remember to", t, re.I), (key, t)


def test_components_use_the_shared_copy():
    for f in COMPONENTS.glob("*.tsx"):
        src = f.read_text(encoding="utf-8")
        for bad in BANNED:
            assert bad not in src, f"{f.name} still has bare empty state {bad!r}"
    for name in USERS:
        src = (COMPONENTS / f"{name}.tsx").read_text(encoding="utf-8")
        assert 'from "../empty"' in src and "EMPTY." in src, name


def test_voice_reexports_empty():
    src = (HUD / "voice.ts").read_text(encoding="utf-8")
    assert 'export { EMPTY } from "./empty"' in src
