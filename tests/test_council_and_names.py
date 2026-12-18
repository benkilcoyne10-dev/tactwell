"""A failed set pull retries a Garmin edit, the voice council keeps on-screen answers,
and a drop is said as a drop."""
from __future__ import annotations

import copy
from typing import Any

from basil.cos.councilwalk import CouncilWalk
from basil.cos.lifts import LiftLog
from basil.cos.warcouncil import WarCouncil
from basil.integrations.garmin_strength import GarminStrength


def test_an_edit_stays_changed_until_its_sets_are_in(db, clock) -> None:  # type: ignore[no-untyped-def]
    store = GarminStrength(db, LiftLog(db, clock))
    act = {"activityId": 7, "startTimeLocal": "2026-12-01 07:00:00", "activeSets": 3, "totalSets": 5,
           "totalReps": 30, "activityType": {"typeKey": "strength_training"}}
    first = store.note(act, 0.0, 1200)
    store.import_sets(first, {}, 1.0)
    assert store.note(act, 2.0, 1200)["changed"] is False
    edited = {**act, "totalReps": 36}
    assert store.note(edited, 3.0, 1200)["changed"] is True  # the pull fails here: nothing is imported
    again = store.note(edited, 4.0, 1200)
    assert again["changed"] is True
    store.import_sets(again, {}, 5.0)
    assert store.note(edited, 6.0, 1200)["changed"] is False


def test_the_voice_council_keeps_a_screen_answer() -> None:
    saved: dict[str, Any] = {"sunday": "2026-11-29", "bets": [{"mission": "a"}, {"mission": "b"}],
                             "blocks": [{"mission": "b", "state": "proposed"}]}

    class Council:
        def cached(self, sunday: Any = None) -> dict[str, Any]:
            return copy.deepcopy(saved)

        def _save(self, c: dict[str, Any]) -> None:
            saved.update(c)

    walk = CouncilWalk.__new__(CouncilWalk)
    walk.council, walk._c, walk.index = Council(), Council().cached(), 0
    saved["blocks"][0]["state"] = "accepted"  # tapped on screen mid-walk
    walk._set("accepted")
    assert saved["bets"][0]["state"] == "accepted" and saved["blocks"][0]["state"] == "accepted"


def test_a_drop_reads_as_a_drop() -> None:
    said = WarCouncil.plain([{"name": "Savings", "moved": -200.0, "unit": "dollars"},
                             {"name": "Signatures", "moved": 12.0, "unit": "names"}], [])
    assert "Savings -200 dollars, Signatures +12 names" in said
