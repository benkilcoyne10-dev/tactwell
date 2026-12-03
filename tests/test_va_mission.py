"""VA mission: VR&E steps, appointments and claims as a mission with a status and a next move, from the VA hub."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from basil.cos.missions import KEY, VA_ADDED, Missions
from basil.cos.vahub import VAHub


class Clock:
    def __init__(self) -> None:
        self.t = datetime(2026, 12, 2, 9, 0)

    def now(self) -> datetime:
        return self.t


def _va(m: Missions) -> dict[str, Any] | None:
    return next((x for x in m.board()["missions"] if x["id"] == "va"), None)


def test_proposed_once_when_the_hub_has_something(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock()
    hub = VAHub(db, clock)
    m = Missions(db, clock)
    m.va = hub
    m.board()  # first load seeds the usual board
    assert _va(m) is None  # nothing in the VA hub: no VA mission
    hub.add("appointment", "VA primary care visit", "2026-12-04", source="email", ref="m1")
    row = _va(m)
    assert row and row["proposed"] and row["detail"] == "next appointment Dec 4"
    assert row["next_move"]["move"] == "Get ready for: VA primary care visit" and "in 2 days" in row["next_move"]["why"]
    # dropping it sticks: it's never proposed again
    missions = [x for x in json.loads(db.get_setting(KEY, "[]") or "[]") if x.get("id") != "va"]
    db.set_setting(KEY, json.dumps(missions))
    assert db.get_setting(VA_ADDED) and _va(m) is None


def test_vre_tasks_count_and_late_ones_lead(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock()
    hub = VAHub(db, clock)
    a = hub.add("vre", "Send the transcript to the counselor", "2026-11-30")
    b = hub.add("vre", "Fill out the employment plan worksheet", "2026-12-05")
    c = hub.add("vre", "Upload the DD-214", "2026-11-20")
    hub.update(c["id"], status="done")
    hub.add("claim", "Claim status update", "2026-11-25", source="email", ref="m9")
    m = Missions(db, clock)
    m.va = hub
    m.board()
    row = _va(m)
    assert row and (row["value"], row["target"]) == (1, 3)
    assert row["detail"] == "2 VR&E tasks open, 1 past due; latest claim 11-25"
    assert row["next_move"]["move"] == "Finish the VR&E task: Send the transcript to the counselor"
    assert "1 VR&E task past due" in row["next_move"]["why"]
    hub.update(a["id"], status="done")
    row = _va(m)
    assert row["value"] == 2 and row["next_move"]["move"].startswith("Do the VR&E task: Fill out the employment")
    hub.update(b["id"], status="done")
    row = _va(m)
    assert row["value"] == 3 and row["status"] == "done"


async def test_evidence_needed_and_received(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock()
    hub = VAHub(db, clock)
    nexus = hub.add("evidence", "Nexus letter from Dr. Lee", "2026-12-06", note="the knee claim")
    hub.add("evidence", "Service treatment records", "", note="the knee claim")
    m = Missions(db, clock)
    m.va = hub
    m.board()
    row = _va(m)
    assert row and "evidence 0 of 2 in" in row["detail"]
    assert row["next_move"]["move"] == "Get the evidence: Nexus letter from Dr. Lee"
    assert row["next_move"]["why"] == "2 pieces of evidence still needed for the knee claim, needed in 4 days."
    out = await hub.hub()
    assert out["evidence_needed"] == 2 and "2 pieces of evidence still needed" in out["line"]
    assert all(t["kind"] != "evidence" for t in out["timeline"])  # evidence isn't a timeline entry
    hub.update(nexus["id"], status="done")
    row = _va(m)
    assert "evidence 1 of 2 in" in row["detail"] and row["next_move"]["move"] == "Get the evidence: Service treatment records"
    # a past-due VR&E task still outranks evidence
    hub.add("vre", "Send the transcript", "2026-11-30")
    assert _va(m)["next_move"]["move"] == "Finish the VR&E task: Send the transcript"


def test_find_and_no_hub(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock()
    hub = VAHub(db, clock)
    hub.add("vre", "Call the case manager", "2026-12-10")
    m = Missions(db, clock)
    m.va = hub
    m.board()
    assert m.find("va")["id"] == "va" and m.find("my VR&E")["id"] == "va" and m.find("benefits")["id"] == "va"
    plain = Missions(db, clock)  # the app didn't attach the hub (flag off): the mission reads no data
    assert next(x for x in plain.board()["missions"] if x["id"] == "va")["value"] is None
