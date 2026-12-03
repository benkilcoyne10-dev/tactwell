"""New since last night: shipped overnight runs on Today, each with a "try it" tab, dismissible."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from basil.roadmap import Roadmap, try_tab

CHANGELOG = """# Automatic changelog

### 2026-11-27 02:10 · BUILD · Flight countdown chips (2-flight-countdown-chips) · shipped
Tomorrow's trip gets live chips.
- Files: x

### 2026-11-27 01:30 · BUILD · Broken thing (2-broken) · failed
Rolled back.

### 2026-11-26 23:40 · BUILD · What Basil has noticed (15-what-basil-has-noticed) · shipped
Basil learns patterns.

### 2026-11-26 22:50 · BUILD · Basil's character, sharpened (16-basil-s-character-sharpened) · partial
Half the character.

### 2026-11-26 19:30 · BUILD · Evening setup (1-setup) · shipped
Before the overnight start.

### 2026-11-24 22:00 · BUILD · Old work (1-old) · shipped
From days ago.
"""
NOW = datetime(2026, 11, 27, 7, 30)


def _roadmap(tmp_path, db) -> Roadmap:  # type: ignore[no-untyped-def]
    (tmp_path / "BACKLOG.md").write_text("# Basil roadmap\n", encoding="utf-8")
    (tmp_path / "CHANGELOG_AUTO.md").write_text(CHANGELOG, encoding="utf-8")
    return Roadmap(tmp_path / "BACKLOG.md", db)


def test_shipped_and_partial_since_the_9pm_start(tmp_path, db) -> None:  # type: ignore[no-untyped-def]
    out = _roadmap(tmp_path, db).overnight(NOW)
    assert [i["id"] for i in out["items"]] == ["2-flight-countdown-chips", "15-what-basil-has-noticed",
                                               "16-basil-s-character-sharpened"]
    assert out["latest"] == "2026-11-27 02:10"
    assert out["items"][0]["summary"] == "Tomorrow's trip gets live chips."
    assert [i["try"] for i in out["items"]] == ["Today", "Memory", "Us"]


def test_dismiss_hides_until_the_next_run(tmp_path, db) -> None:  # type: ignore[no-untyped-def]
    rm = _roadmap(tmp_path, db)
    rm.dismiss_overnight("2026-11-27 02:10")
    assert rm.overnight(NOW)["items"] == []
    rm.dismiss_overnight("2026-11-26 01:00")  # an older stamp never un-hides anything
    assert rm.overnight(NOW)["items"] == []
    with (tmp_path / "CHANGELOG_AUTO.md").open("a", encoding="utf-8") as f:
        f.write("\n### 2026-11-27 07:00 · BUILD · Tool activity ticker (2-tool-activity-ticker) · shipped\nA line.\n")
    items = rm.overnight(NOW)["items"]
    assert [i["id"] for i in items] == ["2-tool-activity-ticker"] and items[0]["try"] == "Activity"
    with pytest.raises(ValueError):
        rm.dismiss_overnight("yesterday")


def test_each_item_once_with_its_latest_result_over_a_long_night(tmp_path, db) -> None:  # type: ignore[no-untyped-def]
    # newest first, as the runs write it: the finished slice sits above its partial, a failure above a ship
    entries = ["# Automatic changelog\n",
               "### 2026-11-27 05:30 · BUILD · Conflict radar (2-conflict-radar) · shipped\nAll of it.\n",
               "### 2026-11-27 05:00 · BUILD · Broken later (2-broken-later) · failed\nRolled back.\n"]
    for n in range(150):  # a long night, far past the 60 entries the card used to read
        stamp = datetime(2026, 11, 27, 4, 59) - timedelta(minutes=n)
        entries.append(f"### {stamp:%Y-%m-%d %H:%M} · BUILD · Item {n} (x-item-{n}) · shipped\nDone.\n")
    entries += ["### 2026-11-26 22:10 · BUILD · Broken later (2-broken-later) · shipped\nLooked fine.\n",
                "### 2026-11-26 21:40 · BUILD · Conflict radar (2-conflict-radar) · partial\nRules only.\n",
                "### 2026-11-26 21:05 · BUILD · First of the night (2-first) · shipped\nAt 9 PM.\n"]
    (tmp_path / "BACKLOG.md").write_text("# Basil roadmap\n", encoding="utf-8")
    (tmp_path / "CHANGELOG_AUTO.md").write_text("\n".join(entries), encoding="utf-8")
    out = Roadmap(tmp_path / "BACKLOG.md", db).overnight(NOW)
    ids = [i["id"] for i in out["items"]]
    radar = [i for i in out["items"] if i["id"] == "2-conflict-radar"]
    assert len(radar) == 1 and radar[0]["result"] == "shipped" and radar[0]["summary"] == "All of it."
    assert radar[0]["about"] == "All of it."  # the newest summary says what it is
    assert "2-broken-later" not in ids  # its latest word is a failure, so there's nothing to try
    assert ids[-1] == "2-first" and len(ids) == 152  # 9 PM's work is still on the morning card
    assert out["latest"] == "2026-11-27 05:30"


def test_items_that_only_wait_on_owner_are_a_footnote(tmp_path, db) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "BACKLOG.md").write_text("# Basil roadmap\n", encoding="utf-8")
    (tmp_path / "CHANGELOG_AUTO.md").write_text(
        "# Automatic changelog\n\n"
        "### 2026-11-27 00:59 · BUILD · Action buttons on notifications (14-action-buttons) · partial\n"
        "First slice of Done and Snooze from a notification.\n\n"
        "### 2026-11-27 00:58 · BUILD · Presence that works (11-presence-that-works) · partial\n"
        "Not started: needs Home Assistant Green running and the companion app.\n- Tests: not run (no code changed)\n\n"
        "### 2026-11-27 00:57 · BUILD · Home maintenance schedule (10-home-maintenance) · shipped\nFilters and gutters.\n",
        encoding="utf-8")
    rm = Roadmap(tmp_path / "BACKLOG.md", db)
    out = rm.overnight(NOW)
    assert [i["id"] for i in out["items"]] == ["14-action-buttons", "10-home-maintenance"]  # a real slice stays
    assert [w["name"] for w in out["waiting"]] == ["Presence that works"]  # nothing built: not "in progress"
    assert out["latest"] == "2026-11-27 00:59"
    rm.dismiss_overnight(out["latest"])
    assert rm.overnight(NOW) == {"items": [], "waiting": [], "latest": "", "areas": []}


def test_waiting_however_the_run_words_it(tmp_path, db) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "BACKLOG.md").write_text("# Basil roadmap\n", encoding="utf-8")
    (tmp_path / "CHANGELOG_AUTO.md").write_text(
        "# Automatic changelog\n\n"
        "### 2026-11-27 01:49 · BUILD · VBOC call follow-through (1-vboc) · partial\n"
        "Waiting on you: nothing yet says the call is booked.\n- Files: BACKLOG.md (marked \"needs the user\")\n"
        "- Tests: 802 passed (no code change)\n- Snapshot: none (nothing edited but the backlog line)\n\n"
        "### 2026-11-27 01:30 · BUILD · Odd wording (1-odd) · partial\n"
        "Parked until the bulbs are in.\n- Tests: not run\n- Snapshot: none\n\n"
        "### 2026-11-27 01:20 · BUILD · Real slice (1-real) · partial\n"
        "The rules half is done.\n- Tests: 790 passed\n- Snapshot: data/snapshots/x.zip\n",
        encoding="utf-8")
    out = Roadmap(tmp_path / "BACKLOG.md", db).overnight(NOW)
    assert [w["id"] for w in out["waiting"]] == ["1-vboc", "1-odd"]
    assert [i["id"] for i in out["items"]] == ["1-real"]  # built something, so it's a real "in progress"


def test_the_card_leads_with_what_owner_starred(tmp_path, db) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "BACKLOG.md").write_text(
        "# Basil roadmap\n\n## 2. HUD\n\n"
        "- [x] [BUILD] **Small polish**: a tweak. {S, DEC}\n"
        "- [x] [BUILD] **Big ask**: The user's top pick. {M, NOW} ★★★★\n"
        "- [x] [BUILD] **Medium ask**: a starred one. {M, NOW} ★★★\n"
        "- [x] [BUILD] **Overhaul**: a big starred one. {L, NOW} ★★★\n", encoding="utf-8")
    (tmp_path / "CHANGELOG_AUTO.md").write_text(
        "# Automatic changelog\n\n"
        "### 2026-11-27 05:00 · BUILD · Small polish (2-small-polish) · shipped\nA tweak.\n\n"
        "### 2026-11-27 01:00 · BUILD · Medium ask (2-medium-ask) · shipped\nStarred.\n\n"
        "### 2026-11-26 21:50 · BUILD · Overhaul (2-overhaul) · shipped\nThe big one.\n\n"
        "### 2026-11-26 21:10 · BUILD · Big ask (2-big-ask) · shipped\nFirst of the night.\n", encoding="utf-8")
    rm = Roadmap(tmp_path / "BACKLOG.md", db)
    for item in ("2-medium-ask", "2-big-ask", "2-overhaul"):
        rm.star(item, True)
    out = rm.overnight(NOW)
    assert [i["id"] for i in out["items"]] == ["2-big-ask", "2-overhaul", "2-medium-ask", "2-small-polish"]
    assert out["latest"] == "2026-11-27 05:00"  # "Got it" still covers everything


def test_about_skips_summaries_that_only_describe_a_slice(tmp_path, db) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "BACKLOG.md").write_text("# Basil roadmap\n", encoding="utf-8")
    (tmp_path / "CHANGELOG_AUTO.md").write_text(
        "# Automatic changelog\n\n"
        "### 2026-11-27 01:00 · BUILD · Command deck (20-deck) · shipped\n"
        "Second slice finishes it: the phone order and the dial.\n\n"
        "### 2026-11-26 22:00 · BUILD · Command deck (20-deck) · partial\n"
        "Today is now a command deck: a dial of the day, right-now list and vitals.\n\n"
        "### 2026-11-26 21:30 · BUILD · Thermostat check (10-thermo) · shipped\n"
        "Snap the old thermostat and Basil says what it is.\n\n"
        "### 2026-11-26 21:20 · BUILD · Thermostat check (10-thermo) · partial\n"
        "The rules half is done.\n", encoding="utf-8")
    items = {i["id"]: i for i in Roadmap(tmp_path / "BACKLOG.md", db).overnight(NOW)["items"]}
    assert items["20-deck"]["about"] == "Today is now a command deck: a dial of the day, right-now list and vitals."
    assert items["20-deck"]["summary"].startswith("Second slice")  # the card's own line is unchanged
    assert items["10-thermo"]["about"] == "Snap the old thermostat and Basil says what it is."


def test_about_when_every_summary_is_a_slice(tmp_path, db) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "BACKLOG.md").write_text("# Basil roadmap\n", encoding="utf-8")
    (tmp_path / "CHANGELOG_AUTO.md").write_text(
        "# Automatic changelog\n\n"
        "### 2026-11-27 01:00 · BUILD · Deck (20-deck) · shipped\nSecond slice finishes it: the phone order.\n\n"
        "### 2026-11-26 22:00 · BUILD · Deck (20-deck) · partial\nFirst slice: today is arranged around the day ring.\n",
        encoding="utf-8")
    item = Roadmap(tmp_path / "BACKLOG.md", db).overnight(NOW)["items"][0]
    assert item["about"] == "Today is arranged around the day ring."  # the first slice, minus the slice talk


def test_grouped_by_area_with_stars_marked(tmp_path, db) -> None:  # type: ignore[no-untyped-def]
    from basil.roadmap import area_of

    rm = _roadmap(tmp_path, db)
    rm.star("15-what-basil-has-noticed", True)
    out = rm.overnight(NOW)
    assert {i["id"]: i["area"] for i in out["items"]} == {
        "15-what-basil-has-noticed": "Basil", "2-flight-countdown-chips": "Today", "16-basil-s-character-sharpened": "Basil"}
    assert out["areas"] == [{"area": "Today", "count": 1}, {"area": "Basil", "count": 2}]
    assert {i["id"]: i["starred"] for i in out["items"]} == {  # the HUD puts starred picks above the groups
        "15-what-basil-has-noticed": True, "2-flight-countdown-chips": False, "16-basil-s-character-sharpened": False}
    names = {"Hold time on the calendar": "Voice", "Status by voice": "Voice", "Sleep debt": "Health",
             "Wall tablet health": "House", "Gate audit trail": "Systems", "Token in a header, not the URL": "Systems",
             "Week capacity bar": "Plan", "Signature what-if": "Plan", "Read me that email": "Voice",
             "Cold outreach digest": "Inbox", "Boarding card": "Today", "App badge on the phone": "Systems",
             "Brain dump capture": "Plan", "Local brain for small jobs": "Systems", "Frigate and Reolink PoE on this PC": "House",
             "Pain journal correlations": "Health", "Daily aside": "Basil", "Bulk unsubscribe list": "Inbox"}
    assert {n: area_of({"name": n, "id": ""}) for n in names} == names


def test_nights_group_by_the_9pm_start(tmp_path, db) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "BACKLOG.md").write_text("# Basil roadmap\n", encoding="utf-8")
    (tmp_path / "CHANGELOG_AUTO.md").write_text(
        "# Automatic changelog\n\n"
        "### 2026-11-27 08:10 · BUILD · Morning build (21-a) · shipped\nAfter breakfast.\n\n"
        "### 2026-11-27 02:00 · BUILD · Deep night (21-b) · shipped\nAt two.\n\n"
        "### 2026-11-27 01:00 · BUILD · Waits (11-presence) · partial\nNot started: needs Home Assistant Green.\n"
        "- Tests: not run (no code changed)\n\n"
        "### 2026-11-26 21:05 · BUILD · First of the night (21-c) · partial\nFirst slice.\n\n"
        "### 2026-11-26 20:55 · BUILD · Before the start (21-d) · shipped\nEvening.\n\n"
        "### 2026-11-25 23:00 · BUILD · Older (21-e) · failed\nRolled back.\n", encoding="utf-8")
    rm = Roadmap(tmp_path / "BACKLOG.md", db)
    rm.star("21-b", True)
    nights = rm.nights()
    assert [n["night"] for n in nights] == ["2026-11-26", "2026-11-25"]
    thursday_night = nights[0]
    assert thursday_night["label"] == "Thu Nov 26" and thursday_night["shipped"] == 2 and thursday_night["partial"] == 1
    assert thursday_night["picks"] == ["Deep night"] and thursday_night["waiting"] == ["Waits"]
    assert [i["id"] for i in thursday_night["items"]] == ["21-a", "21-b", "21-c"]  # Friday 8 AM: still Thursday night
    wednesday_night = nights[1]
    assert wednesday_night["shipped"] == 1 and wednesday_night["failed"] == 1  # Thursday 8:55 PM: before the 9 PM start


def test_try_tab_falls_back_to_today() -> None:
    assert try_tab({"name": "Quiet while flying", "id": "2-quiet-while-flying"}) == "Today"
    assert try_tab({"name": "Readiness-adjusted training", "id": "x"}) == "Health"


async def test_api(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        body = await (await client.get("/api/overnight")).json()
        assert "items" in body
        assert (await client.post("/api/overnight/dismiss", json={"through": "bad"})).status == 400
        ok = await client.post("/api/overnight/dismiss", json={"through": "2026-11-26 09:00"})
        assert (await ok.json())["seen_through"] == "2026-11-26 09:00"
        # the key dates horizon feed (Today's 90-day bar)
        basil.keydates.add("2027-01-05", "Nomination papers due", "17:00")
        horizon = await (await client.get("/api/keydates?days=90")).json()
        assert horizon["today"] == "2026-11-26" and horizon["days"] == 90
        assert any(i["title"] == "Nomination papers due" and i["days_left"] == 40 for i in horizon["items"])
        assert all(0 <= i["days_left"] <= 90 for i in horizon["items"])
        assert (await client.get("/api/keydates?days=abc")).status == 400
    finally:
        await client.close()
        await basil.stop()
