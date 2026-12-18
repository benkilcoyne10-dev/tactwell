"""Made-up store contents for tests. The shipped code starts every list empty."""
from __future__ import annotations

from typing import Any


KEY_DATES: list[dict[str, Any]] = []  # a store starts with no dates; tests that need some add their own
PEOPLE: tuple[tuple[str, str], ...] = (("Sam", "girlfriend"), ("Pat", "mom"), ("Nia", "sister"))
MISSIONS: list[dict[str, Any]] = [
    {"id": "coaching", "name": "Acme Coaching launch", "outcome": "Acme Coaching open with paying clients",
     "metric": "paying_clients", "kind": "total", "unit": "paying clients", "target": 3, "start": "2026-11-27",
     "deadline": "2027-01-31",
     "why": "Coaching that's their own, built from the home gym out.",
     "people": ["trial clients", "leads"], "places": ["the home gym"], "dates": [],
     "target_note": "Basil's suggestion: 3 paying by Jan 31; the user sets the real one"},
    {"id": "maple-ave", "name": "Maple Ave as home base", "outcome": "Moved in, set up, and running life from Maple Ave",
     "metric": "move_list", "kind": "total", "unit": "list items", "target": None, "start": "2026-11-20",
     "deadline": "2026-12-31",
     "why": "A home base that makes everything else easier.",
     "people": [], "places": ["Maple Ave"], "dates": [{"date": "2026-12-01", "what": "move-in day"}],
     "target_note": "every item on the move-and-launch list"},
    {"id": "strength", "name": "Strength", "outcome": "Training consistently and getting stronger",
     "metric": "training_days", "kind": "rate", "unit": "training days a week", "target": 4, "start": "2026-11-27",
     "deadline": None,
     "why": "Their own training, kept up through the move and the launch.",
     "people": [], "places": ["the home gym"], "dates": [],
     "target_note": "Basil's suggestion: 4 days a week; the user sets the real one"},
]
TAX_FORMS: list[dict[str, str]] = [
    {"form": "1098", "from": "your mortgage lender", "why": "you bought Maple Ave this year"},
    {"form": "1098-T", "from": "your college", "why": "your online coursework"},
]
