"""The doorstep counter's sync: each walk session sends its running total and a revision, so a resent or late
request never counts a signature twice, and a sheet the user removed on the card stays removed."""
from __future__ import annotations

import pytest

from basil.cos.candidacy import Candidacy
from basil.cos.clerk import ClerkPrep


@pytest.fixture
def cand(db, clock):  # type: ignore[no-untyped-def]
    return Candidacy(db, clock, ClerkPrep(db, clock))


def entry(cand, count: int, rev: int, wid: str = "walk-0001", **extra):  # type: ignore[no-untyped-def]
    return {"id": wid, "count": count, "rev": rev, "date": cand.clock.now().date().isoformat(), "hour": 10,
            "where": "Library", **extra}


def test_a_walk_writes_one_sheet_and_a_resend_counts_once(cand) -> None:  # type: ignore[no-untyped-def]
    cand.log(10, "Fair")
    first = cand.walk([entry(cand, 3, 100)])
    again = cand.walk([entry(cand, 3, 100)])
    assert first["saved"] == again["saved"] == ["walk-0001"]
    assert again["kit"]["collected"] == 13
    walked = [s for s in again["kit"]["sheets"] if s.get("walk")]
    assert len(walked) == 1 and walked[0]["where"] == "Library" and walked[0]["hour"] == 10


def test_a_newer_total_replaces_and_a_late_older_one_is_ignored(cand) -> None:  # type: ignore[no-untyped-def]
    cand.walk([entry(cand, 3, 100)])
    cand.walk([entry(cand, 8, 200)])
    out = cand.walk([entry(cand, 5, 150)])
    assert out["saved"] == ["walk-0001"] and out["kit"]["collected"] == 8


def test_undo_to_zero_removes_the_sheet_and_it_can_come_back(cand) -> None:  # type: ignore[no-untyped-def]
    cand.walk([entry(cand, 1, 100)])
    assert cand.walk([entry(cand, 0, 200)])["kit"]["sheets"] == []
    assert cand.walk([entry(cand, 2, 300)])["kit"]["collected"] == 2


def test_a_sheet_removed_on_the_card_stays_removed_and_only_new_taps_count(cand) -> None:  # type: ignore[no-untyped-def]
    kit = cand.walk([entry(cand, 6, 100)])["kit"]
    assert cand.remove(kit["sheets"][0]["id"])
    assert cand.walk([entry(cand, 6, 100)])["kit"]["collected"] == 0  # the resend
    assert cand.walk([entry(cand, 8, 200)])["kit"]["collected"] == 2  # two more at the door
    kit = cand.kit()
    assert cand.remove(kit["sheets"][0]["id"])
    assert cand.walk([entry(cand, 9, 300)])["kit"]["collected"] == 1


def test_bad_entries_are_refused_with_a_reason_and_the_good_ones_still_save(cand) -> None:  # type: ignore[no-untyped-def]
    out = cand.walk([
        entry(cand, 4, 100, "walk-good"),
        entry(cand, 501, 100, "walk-over"),
        entry(cand, 1, 100, "walk-date", date="2031-01-01"),
        entry(cand, 1, 100, "NO"),
        {"id": "walk-none"},
        "junk",
    ])
    assert out["saved"] == ["walk-good"] and out["kit"]["collected"] == 4
    assert [r["id"] for r in out["rejected"]] == ["walk-over", "walk-date", "NO", "walk-none", ""]
    assert all(r["error"] for r in out["rejected"])
    with pytest.raises(ValueError):
        cand.walk({"id": "walk-good"})  # type: ignore[arg-type]


async def test_the_endpoint_saves_a_walk(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        body = {"entries": [entry(basil.candidacy, 4, 100)]}
        for _ in range(2):  # the second is the retry after a lost reply
            res = await client.post("/api/candidacy/walk", json=body)
            assert res.status == 200 and (await res.json())["kit"]["collected"] == 4
        assert (await client.post("/api/candidacy/walk", json={"entries": "no"})).status == 400
    finally:
        await client.close()
        await basil.stop()
