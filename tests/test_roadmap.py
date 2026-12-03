"""The roadmap file parses into sections and items, and the user's stars survive edits to the file."""
from __future__ import annotations

import pytest

from basil.roadmap import Roadmap, parse, parse_runs, pick_next

SAMPLE = """# Basil roadmap
Intro text with a fake item:
- [ ] **Not an item**: before any numbered section.

## 1. Time-critical: the next six weeks
- [ ] **School board candidacy kit**: one card that runs Dec 1 → Jan 5. {M, NOW} ★★★ [STEC 2027 timeline](https://news.example/?p=1) · [Ballotpedia](https://ballotpedia.org/x)
- [x] Heads-up engine (weather, events).
- [ ] **Long one**: first part
  continues here. {S, DEC} ★★

## 2. Home
- [~] ~~Departure checklist~~: dropped. The user: "smarter".

## Research log
- [ ] **Not counted**: history.
"""


def test_parse_sections_items_tags_and_sources():
    sections = parse(SAMPLE)
    assert [s["title"] for s in sections] == ["Time-critical: the next six weeks", "Home"]
    kit = sections[0]["items"][0]
    assert kit["name"] == "School board candidacy kit" and kit["effort"] == "M" and kit["when"] == "NOW"
    assert kit["stars"] == 3 and [s["url"] for s in kit["sources"]] == ["https://news.example/?p=1", "https://ballotpedia.org/x"]
    assert "Dec 1" in kit["desc"] and "STEC" not in kit["desc"] and "{" not in kit["desc"]
    assert sections[0]["items"][1]["done"] and sections[0]["items"][2]["desc"] == "first part continues here."
    assert sections[1]["items"][0]["dropped"] and sections[1]["items"][0]["name"] == "Departure checklist"
    assert all(i["name"] != "Not counted" and i["name"] != "Not an item" for s in sections for i in s["items"])


def test_stars_survive_and_count(db, tmp_path):
    path = tmp_path / "BACKLOG.md"
    path.write_text(SAMPLE, encoding="utf-8")
    rm = Roadmap(path, db)
    kit_id = rm.snapshot()["sections"][0]["items"][0]["id"]
    rm.star(kit_id, True)
    path.write_text(SAMPLE.replace("one card", "a card"), encoding="utf-8")  # editing the text keeps the star
    snap = rm.snapshot()
    assert snap["starred"] == [kit_id] and snap["sections"][0]["items"][0]["starred"]
    assert snap["open"] == 2 and snap["done"] == 1  # the dropped item counts as neither
    rm.star(kit_id, False)
    assert rm.snapshot()["starred"] == []


def test_a_big_batch_of_stars_never_drops_the_old_ones_and_junk_is_refused(db, tmp_path):
    rm = Roadmap(tmp_path / "BACKLOG.md", db)
    rm.star("15-what-basil-has-noticed", True)
    for n in range(80):  # one batch of many new stars (the old cap of 50 dropped the user's own)
        rm.star(f"21-new-thing-{n}", True)
    assert "15-what-basil-has-noticed" in rm.starred() and len(rm.starred()) == 81
    for junk in ("{'value': '21-meeting-prep-card', 'PSPath': 'C:\\\\x'}", "", "DROP TABLE", "21 meeting"):
        with pytest.raises(ValueError):
            rm.star(junk, True)
    assert len(rm.starred()) == 81


async def test_the_star_api_refuses_objects(settings, clock):  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        bad = await client.post("/api/roadmap/star", json={"id": {"value": "21-x", "PSPath": "C:\\x"}, "on": True})
        assert bad.status == 400 and basil.roadmap.starred() == []
        assert (await client.post("/api/roadmap/star", json={"id": "not an id"})).status == 400
        ok = await client.post("/api/roadmap/star", json={"id": "21-meeting-prep-card", "on": True})
        assert ok.status == 200 and basil.roadmap.starred() == ["21-meeting-prep-card"]
    finally:
        await client.close()
        await basil.stop()


QUEUE =SAMPLE.replace("## Research log\n- [ ] **Not counted**: history.\n", "") + """
## 21. Overnight queue
- [ ] [AUDIT] **Unlock gate**: prove nothing automated unlocks. {S, NOW} ★★★
- [ ] [RESEARCH] **Round 5**: Reddit and GitHub. {S, NOW} ★★
- [ ] [BUILD] **Later thing**: someday. {L, LATER} ★
"""


def test_kinds_and_the_queue_at_the_bottom_are_parsed():
    sections = parse(QUEUE)
    queue = sections[-1]
    assert queue["n"] == 21 and [i["kind"] for i in queue["items"]] == ["audit", "research", "build"]
    gate = queue["items"][0]
    assert gate["name"] == "Unlock gate" and gate["id"] == "21-unlock-gate" and gate["desc"] == "prove nothing automated unlocks."
    assert QUEUE.splitlines()[gate["line"] - 1].startswith("- [ ] [AUDIT] **Unlock gate**")
    assert sections[0]["items"][0]["kind"] == "build"  # no tag means a build


def test_next_item_order_stars_research_cadence_and_failures():
    sections = parse(QUEUE)
    item, why = pick_next(sections)
    assert item["id"] == "21-unlock-gate"  # NOW ★★★, and audits go before builds of the same rank
    item, why = pick_next(sections, starred=["21-later-thing"])
    assert item["id"] == "21-later-thing" and why == "the user starred it"
    three = [{"kind": "BUILD", "result": "shipped", "id": f"x{n}"} for n in range(3)]
    assert pick_next(sections, runs=three)[0]["id"] == "21-round-5"
    research = {"kind": "RESEARCH", "result": "shipped", "id": "r"}  # runs are newest first
    assert pick_next(sections, runs=[research] + three)[0]["id"] == "21-unlock-gate"  # research just happened
    assert pick_next(sections, runs=three + [research])[0]["id"] == "21-round-5"  # three builds since the last round
    twice = [{"kind": "AUDIT", "result": "failed", "id": "21-unlock-gate"}] * 2
    assert pick_next(sections, runs=twice)[0]["id"] != "21-unlock-gate"  # failed twice: waits for the user
    assert pick_next(sections, skip=["21-unlock-gate"])[0]["id"] == "1-school-board-candidacy-kit"
    waiting = parse(QUEUE.replace("prove nothing automated unlocks.", "prove it (needs the user: the HA token)."))
    assert pick_next(waiting)[0]["id"] != "21-unlock-gate"  # marked as waiting for the user: later runs skip it


VISION = QUEUE.replace("## 21. Overnight queue", """## 22. Every night
- [x] [RESEARCH] **Nightly vision round**: (every night) write tonight's batch; never tick. {M, NOW} ★★★★★

## 23. JARVIS 2.0
- [ ] [BUILD] **Missions engine**: ambitions as missions. (vision 2026-11-27) {L, NOW} ★★★★
- [ ] [BUILD] **War council**: Sunday review. (vision 2026-11-27) {M, NOW} ★★★★
- [ ] [BUILD] **Old vision pick**: from last night. (vision 2026-11-26) {S, NOW} ★★★★

## 21. Overnight queue""")


def test_every_night_opens_with_the_vision_round_then_its_picks():
    from datetime import datetime

    from basil.roadmap import night_of

    sections = parse(VISION)
    nine_pm, three_am = datetime(2026, 11, 27, 21, 1), datetime(2026, 11, 28, 3, 0)
    assert night_of(nine_pm) == night_of(three_am)  # one night across midnight
    assert night_of(datetime(2026, 11, 28, 20, 59)) == night_of(nine_pm)  # daytime runs stay on last night
    item, why = pick_next(sections, starred=["21-later-thing"], now=nine_pm)
    assert item["id"] == "22-nightly-vision-round" and "vision round" in why  # recurs even though it's ticked
    tonight = [{"kind": "RESEARCH", "result": "shipped", "id": "22-nightly-vision-round", "at": "2026-11-27 21:40"}]
    item, why = pick_next(sections, starred=["21-later-thing"], runs=tonight, now=three_am)
    assert item["id"] == "23-war-council" and why == "tonight's vision pick"  # smaller first among tonight's picks
    item, _ = pick_next(sections, starred=["21-later-thing"], runs=tonight, skip=["23-war-council"], now=three_am)
    assert item["id"] == "23-missions-engine"
    item, why = pick_next(sections, starred=["21-later-thing"], runs=tonight,
                          skip=["23-war-council", "23-missions-engine"], now=three_am)
    assert item["id"] == "21-later-thing" and why == "the user starred it"  # last night's tag doesn't jump the queue
    tomorrow = datetime(2026, 11, 28, 21, 0)
    assert pick_next(sections, runs=tonight, now=tomorrow)[0]["id"] == "22-nightly-vision-round"  # the next night


def test_overnight_runs_show_newest_first(db, tmp_path):
    (tmp_path / "BACKLOG.md").write_text(SAMPLE, encoding="utf-8")
    (tmp_path / "CHANGELOG_AUTO.md").write_text(
        "# Automatic changelog\n\n"
        "### 2026-11-27 01:04 · BUILD · Clerk questions prep (1-clerk-questions-prep) · shipped\n"
        "Basil drafts the clerk questions.\n- Tests: 400 passed\n\n"
        "### 2026-11-27 03:02 · AUDIT · Unlock gate (21-unlock-gate) · failed\n"
        "- Tests: 2 failed; rolled back\n", encoding="utf-8")
    runs = Roadmap(tmp_path / "BACKLOG.md", db).snapshot()["runs"]
    assert [r["id"] for r in runs] == ["21-unlock-gate", "1-clerk-questions-prep"]
    assert runs[1]["summary"] == "Basil drafts the clerk questions." and runs[0]["summary"] == ""
    assert parse_runs("### 2026-11-27 01:04 · BUILD · Bad heading · shipped") == []  # no id: not a run
