"""Made-up store contents for tests. The shipped code starts every list empty."""
from __future__ import annotations

from typing import Any

from basil.localpack import L

STEC = L("https://elections.example/timeline")
KEY_DATES: list[dict[str, Any]] = [
    {"date": "2026-12-01", "title": "School board nomination papers can start circulating", "warn_days": 7,
     "tag": "school board", "source": STEC},
    {"date": "2027-01-05", "time": "17:00", "title": "School board nomination papers due", "warn_days": 21,
     "tag": "school board", "source": STEC},
    {"date": "2027-01-08", "time": "17:00", "title": "Last day to challenge nomination papers", "warn_days": 3,
     "tag": "school board", "source": STEC},
    {"date": "2027-02-16", "title": "Spring primary", "warn_days": 7, "tag": "school board",
     "source": L("https://elections.example/school-board")},
    {"date": "2027-04-06", "title": "Spring election", "warn_days": 14, "tag": "school board",
     "source": L("https://elections.example/school-board")},
]
PEOPLE: tuple[tuple[str, str], ...] = (("Sam", "girlfriend"), ("Pat", "mom"), ("Nia", "sister"))
MISSIONS: list[dict[str, Any]] = [
    {"id": "school-board", "name": "School board seat", "outcome": "On the April ballot for the school board",
     "metric": "signatures", "kind": "total", "unit": "signatures", "target": None, "start": "2026-12-01",
     "deadline": "2027-01-05",
     "why": "A seat where decisions about the district's kids get made.",
     "people": ["the district clerk", "supporters"], "places": ["the school district office"],
     "dates": [{"date": "2027-01-05", "what": "nomination papers due, 5 PM"},
               {"date": "2027-02-16", "what": "primary"}, {"date": "2027-04-06", "what": "election"}],
     "target_note": "the clerk's required range plus 25%, once the clerk gives it"},
    {"id": "coaching", "name": "Acme Coaching launch", "outcome": "Acme Coaching open with paying clients",
     "metric": "paying_clients", "kind": "total", "unit": "paying clients", "target": 3, "start": "2026-11-27",
     "deadline": "2027-01-31",
     "why": "Coaching that's his own, built from the garage gym out.",
     "people": ["trial clients", "leads"], "places": ["the garage gym"], "dates": [],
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
     "why": "His own training, kept up through the move and the launch.",
     "people": [], "places": ["the garage gym"], "dates": [],
     "target_note": "Basil's suggestion: 4 days a week; the user sets the real one"},
]
TAX_FORMS: list[dict[str, str]] = [
    {"form": "1098", "from": "your mortgage lender", "why": "you bought Maple Ave this year"},
    {"form": "1098-T", "from": "your college", "why": "your online coursework"},
]
