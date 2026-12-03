"""Context suggestions: concrete, from the user's own data, at most three, and nothing when nothing applies."""
from __future__ import annotations

from datetime import datetime

from basil.cos.suggest import suggestions

NOW = datetime(2026, 11, 26, 13, 45)


def test_three_concrete_suggestions_in_order() -> None:
    out = suggestions(
        NOW,
        events=[{"id": "e1", "title": "ENGL outline block", "start": "2026-11-26T14:00:00", "end": "2026-11-26T15:00:00"},
                {"id": "e0", "title": "Holiday", "start": "2026-11-26T00:00:00", "end": "2026-11-27T00:00:00", "all_day": True}],
        loops=[{"id": 3, "what": "Send the VBOC brief", "who": "Dana", "direction": "i_owe", "due": "2026-11-25"},
               {"id": 4, "what": "Lease copy", "who": "landlord", "direction": "owed_to_me", "due": "2026-11-20"}],
        next_step={"key": "utilities", "title": "Set up internet", "first_action": "Call Spectrum to book the install"},
    )
    assert [s["text"] for s in out] == ["Start ENGL outline block", "Send the VBOC brief for Dana", "Call Spectrum to book the install"]
    assert out[0]["detail"] == "in 15 min" and out[1]["detail"] == "1 d past date"


def test_nothing_applies_means_no_suggestions() -> None:
    out = suggestions(NOW, events=[{"id": "x", "title": "Later", "start": "2026-11-26T18:00:00", "end": "2026-11-26T19:00:00"}],
                      loops=[{"id": 1, "what": "Next week thing", "who": "", "direction": "i_owe", "due": "2026-12-03"}],
                      next_step=None)
    assert out == []


def test_every_suggestion_names_something_real() -> None:
    """Smarter, not naggy: no generic lines, every text carries a title, a person or a plan step."""
    out = suggestions(NOW, events=[{"id": "l", "title": "Lift", "start": "2026-11-26T13:30:00", "end": "2026-11-26T14:30:00"}],
                      loops=[], next_step={"key": "k", "title": "t", "first_action": "Email the clerk about signatures"})
    assert out[0]["detail"] == "now"
    generic = ("drink water", "take a break", "stay hydrated", "don't forget", "remember to", "grab your")
    assert all(not any(g in s["text"].lower() for g in generic) for s in out)
    assert len(out) <= 3
