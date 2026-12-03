"""The overnight builder's protocol (2026-11-28 review of two nights): half-built items are finished before new
work, live fixes don't read as "waiting on you", the review and vision round don't count as upgrades, the morning
brief says what shipped, a rollback touches only the failed change's files, and scripts/night_review.py finds a
stall, a carried test failure and a missing tool."""
from __future__ import annotations

import zipfile
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from basil.clock import Clock
from basil.roadmap import Roadmap, made_something, parse, parse_runs, pick_next
from basil.tools.briefing import BriefingService
from scripts import appllama_budget as ab
from scripts import night_review as nr
from scripts import snapshot as snap

BACKLOG = """# Basil roadmap

## 22. Every night
- [ ] [AUDIT] **Nightly review**: (every night) last night's runs; a blocked item gets "(needs the user: …)". {S, NOW} ★★★★★
- [ ] [RESEARCH] **Nightly vision round**: (every night) tonight's batch. {M, NOW} ★★★★★

## 23. Missions
- [ ] [BUILD] **Scan with the tablet**: scan a page. {M, DEC} ★★★
- [ ] [BUILD] **Starred thing**: The user asked. {S, Q1} ★
- [ ] [BUILD] **Plain thing**: next in line. {S, NOW} ★★★★
- [ ] [BUILD] **Stuck thing**: big. {L, NOW} ★★
- [ ] [BUILD] **Parked thing**: needs a box (needs the user: the box) {S, NOW} ★★★★★
- [x] [BUILD] **Since you slept**: what moved. {M, NOW} ★★★★★
"""


def _entry(at: str, name: str, item: str, result: str, summary: str = "It works.", kind: str = "BUILD",
           files: str = "basil/x.py", tests: str = "2,100 passed", snapshot: str = "data/snapshots/a.zip",
           notes: str = "fine") -> str:
    return (f"### {at} · {kind} · {name} ({item}) · {result}\n{summary}\n- Files: {files}\n- Tests: {tests}\n"
            f"- Snapshot: {snapshot}\n- Notes: {notes}\n\n")


def _log(*entries: str) -> str:
    return "# Automatic changelog\n\n" + "".join(entries)


def test_a_live_fix_logged_without_a_snapshot_still_built_something() -> None:
    assert made_something("- Files: basil/tickets.py (signed), tests/test_tickets.py")
    assert made_something("- Files: hud/research/health/patterns.md (new)")
    assert not made_something('- Files: BACKLOG.md (marked "needs the user")')
    assert not made_something("")
    runs = parse_runs(_log(
        _entry("2026-11-28 21:49", "Tablet station hears again", "tablet-ears", "partial",
               files="basil/tickets.py, tests/test_tickets.py", snapshot="none for this live fix"),
        _entry("2026-11-28 21:40", "VBOC call", "1-vboc", "partial", summary="Waiting on you: the call.",
               files="BACKLOG.md (marked needs the user)", tests="not run (no code change)", snapshot="none")))
    built = {r["id"]: r["nothing_built"] for r in runs}
    assert built == {"tablet-ears": False, "1-vboc": True}


def test_a_files_list_written_as_sub_bullets_still_counts() -> None:
    """Nov 29: "Talking to Basil" listed its files one per indented line under "- Files:" and logged "Snapshot: none",
    so it read as nothing built (and a half-built item written that way would never be finished first)."""
    log = _log("### 2026-11-29 13:55 · BUILD · Talking to Basil (practical-basil) · shipped\nBasil answers and stops.\n"
               "- Files:\n  - basil/brain/persona.py (the user, 13:40: \"Focus on practical use\")\n"
               "  - tests: persona +1, memory +2\n- Tests: 2830 passed.\n- Snapshot: none (three files)\n",
               _entry("2026-11-29 13:40", "Waiting", "1-vboc", "partial", files="", tests="not run",
                      snapshot="none", notes="e.g. the call; a.m. only"))
    built = {r["id"]: r["nothing_built"] for r in parse_runs(log)}
    assert built == {"practical-basil": False, "1-vboc": True}  # "e.g." and "a.m." are not file names
    assert not made_something("- Files: none, e.g. a.m. notes only")


def test_the_design_study_comes_after_the_review_and_the_vision_round() -> None:
    """Nov 29: a third every-night item (the Appllama design study) is picked after the review and the vision round,
    and says what it is."""
    sections = parse(BACKLOG.replace(
        "tonight's batch. {M, NOW} ★★★★★\n",
        "tonight's batch. {M, NOW} ★★★★★\n- [ ] [RESEARCH] **Nightly design study**: (every night) While Appllama "
        "credits remain this month, the next items' research. {M, NOW} ★★★★\n"))
    nine = datetime(2026, 11, 29, 21, 5)
    done = [{"id": "22-nightly-review", "kind": "AUDIT", "result": "shipped", "at": "2026-11-29 21:04"},
            {"id": "22-nightly-vision-round", "kind": "RESEARCH", "result": "shipped", "at": "2026-11-29 21:06"}]
    assert pick_next(sections, now=nine)[0]["id"] == "22-nightly-review"
    assert pick_next(sections, runs=done[:1], now=nine)[0]["id"] == "22-nightly-vision-round"
    item, why = pick_next(sections, runs=done, now=nine)
    assert item["id"] == "22-nightly-design-study" and why == "every night: Nightly design study"
    study = {"id": "22-nightly-design-study", "kind": "RESEARCH", "result": "shipped", "at": "2026-11-29 21:30"}
    assert pick_next(sections, runs=[*done, study], now=nine)[0]["id"] == "23-plain-thing"


def test_half_built_items_are_finished_first_within_their_band() -> None:
    sections = parse(BACKLOG)
    nine = datetime(2026, 11, 29, 21, 5)
    tonight = [{"id": "22-nightly-vision-round", "kind": "RESEARCH", "result": "shipped", "at": "2026-11-29 21:06"},
               {"id": "22-nightly-review", "kind": "AUDIT", "result": "shipped", "at": "2026-11-29 21:04"}]
    # the review opens the night, then the vision round
    item, why = pick_next(sections, now=nine)
    assert item["id"] == "22-nightly-review" and "review of last night" in why
    item, why = pick_next(sections, runs=tonight[1:], now=nine)
    assert item["id"] == "22-nightly-vision-round" and "vision round" in why
    # with nothing half-built: The user's star first, then the highest-ranked open item
    assert pick_next(sections, ["23-starred-thing"], tonight, now=nine)[0]["id"] == "23-starred-thing"
    assert pick_next(sections, runs=tonight, now=nine)[0]["id"] == "23-plain-thing"
    # a slice of Scan with the tablet that built something: it goes before new work, but after the user's star
    slice_ = {"id": "23-scan-with-the-tablet", "kind": "BUILD", "result": "partial", "at": "2026-11-28 06:28"}
    item, why = pick_next(sections, runs=[*tonight, slice_], now=nine)
    assert item["id"] == "23-scan-with-the-tablet" and why == "finish what's started (1 slice so far)"
    assert pick_next(sections, ["23-starred-thing"], [*tonight, slice_], now=nine)[0]["id"] == "23-starred-thing"
    item, why = pick_next(sections, ["23-starred-thing", "23-scan-with-the-tablet"], [*tonight, slice_], now=nine)
    assert item["id"] == "23-scan-with-the-tablet" and why.startswith("the user starred it; finish what's started")
    # a "partial" that only parked the item built nothing: nothing to finish
    parked = {**slice_, "nothing_built": True}
    assert pick_next(sections, runs=[*tonight, parked], now=nine)[0]["id"] == "23-plain-thing"
    # four slices and still open: stalled, so it drops back to its normal rank for the review to re-scope
    stuck = [{"id": "23-stuck-thing", "kind": "BUILD", "result": "partial", "at": f"2026-11-28 0{n}:00"}
             for n in range(4)]
    assert pick_next(sections, runs=[*tonight, *stuck], now=nine)[0]["id"] == "23-plain-thing"
    assert pick_next(sections, runs=[*tonight, *stuck[:3]], now=nine)[0]["id"] == "23-stuck-thing"
    # shipped after a slice: done, not half-built
    shipped = {**slice_, "result": "shipped", "at": "2026-11-28 07:00"}
    assert pick_next(sections, runs=[*tonight, shipped, slice_], now=nine)[0]["id"] == "23-plain-thing"


def test_the_review_and_the_vision_round_are_not_counted_as_upgrades(tmp_path, db) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "BACKLOG.md").write_text(BACKLOG, encoding="utf-8")
    (tmp_path / "CHANGELOG_AUTO.md").write_text(_log(
        _entry("2026-11-29 22:10", "Since you slept", "23-since-you-slept", "shipped", summary="What moved."),
        _entry("2026-11-29 21:06", "Nightly vision round", "22-nightly-vision-round", "shipped", kind="RESEARCH",
               files="BACKLOG.md, RESEARCH_LOG.md"),
        _entry("2026-11-29 21:04", "Nightly review", "22-nightly-review", "shipped", kind="AUDIT",
               files="BACKLOG.md, scripts/night_review.py")), encoding="utf-8")
    rm = Roadmap(tmp_path / "BACKLOG.md", db)
    morning = datetime(2026, 11, 30, 7, 30)
    assert [i["id"] for i in rm.overnight(morning)["items"]] == ["23-since-you-slept"]
    assert rm.debrief_line(morning).startswith("Good morning, friend. While you slept I shipped 1 upgrade. ")
    night = rm.nights()[0]
    assert night["shipped"] == 1 and night["partial"] == 0
    assert {i["id"] for i in night["items"]} >= {"22-nightly-review", "23-since-you-slept"}  # still listed


def _clock(hour: int) -> Clock:
    c = Clock("America/Chicago")
    c.freeze(datetime(2026, 11, 30, hour, 30, tzinfo=ZoneInfo("America/Chicago")))
    return c


class FakeRoadmap:
    def __init__(self, items: list[dict[str, Any]], waiting: list[dict[str, Any]] | None = None,
                 broken: bool = False) -> None:
        self.items, self.waiting, self.broken = items, waiting or [], broken

    def overnight(self, now: datetime, include_seen: bool = False) -> dict[str, Any]:
        if self.broken:
            raise RuntimeError("changelog locked")
        assert include_seen  # the brief counts the whole night, "Got it" on the card or not
        return {"items": self.items, "waiting": self.waiting}


NIGHT = [{"name": "Since you slept", "result": "shipped"}, {"name": "Captain's log", "result": "shipped"},
         {"name": "War council, by voice", "result": "shipped"}, {"name": "Bundle budget", "result": "partial"},
         {"name": "House manual", "result": "shipped"}]


async def test_the_morning_brief_says_what_shipped_overnight(db, bus) -> None:  # type: ignore[no-untyped-def]
    s = BriefingService(_clock(7), bus, db, user_name="the user")
    s.roadmap = FakeRoadmap(NIGHT, waiting=[{"name": "VBOC call"}])
    data = await s.gather()
    assert data["built_overnight"] == {
        "shipped": 4, "first": ["Since you slept", "Captain's log", "War council, by voice"], "in_progress": 1,
        "waiting_on_you": ["VBOC call"], "where": "Basil → Roadmap"}
    text = s.plain_text(data)
    assert ("While you slept I shipped 4 upgrades, first Since you slept, Captain's log and War council by voice. "
            "1 thing waits on you. It's all in Roadmap.") in text


async def test_no_overnight_line_in_the_afternoon_or_without_builds(db, bus) -> None:  # type: ignore[no-untyped-def]
    for hour, roadmap in ((15, FakeRoadmap(NIGHT)), (7, FakeRoadmap([{"name": "Half", "result": "partial"}])),
                          (7, FakeRoadmap([], broken=True)), (7, None)):
        s = BriefingService(_clock(hour), bus, db, user_name="the user")
        s.roadmap = roadmap
        data = await s.gather()
        assert "built_overnight" not in data and "While you slept" not in s.plain_text(data)


async def test_claude_is_told_to_give_the_builds_their_own_line(db, bus) -> None:  # type: ignore[no-untyped-def]
    seen: dict[str, str] = {}

    class Brain:
        available = True

        def reset(self, session: str) -> None:
            pass

        async def ask(self, prompt: str, **kw: Any) -> Any:
            seen["prompt"] = prompt
            return type("R", (), {"text": "Morning. I shipped four upgrades overnight."})()

    s = BriefingService(_clock(7), bus, db, brain=Brain(), user_name="the user")
    s.roadmap = FakeRoadmap(NIGHT)
    await s.run(speak=False)
    assert "If built_overnight is present, give it one short line of its own" in seen["prompt"]
    assert '"built_overnight"' in seen["prompt"]


def _repo(tmp_path, monkeypatch):  # type: ignore[no-untyped-def]
    root = tmp_path / "repo"
    (root / "basil").mkdir(parents=True)
    (root / "basil" / "mine.py").write_text("old mine\n", encoding="utf-8")
    (root / "basil" / "theirs.py").write_text("old theirs\n", encoding="utf-8")
    (root / "CHANGELOG_AUTO.md").write_text("# log\n", encoding="utf-8")
    monkeypatch.setattr(snap, "ROOT", root)
    monkeypatch.setattr(snap, "OUT", root / "data" / "snapshots")
    monkeypatch.setattr(snap, "TREES", ["basil"])
    monkeypatch.setattr(snap, "FILES", [])
    monkeypatch.setenv("BASIL_API_TOKEN", "not-in-any-file-0123456789")
    return root


def test_a_rollback_puts_back_only_the_failed_changes_files(tmp_path, monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    root = _repo(tmp_path, monkeypatch)
    zip_path = snap.snapshot("item")
    (root / "basil" / "mine.py").write_text("my broken change\n", encoding="utf-8")
    (root / "basil" / "new_mine.py").write_text("new\n", encoding="utf-8")
    (root / "basil" / "theirs.py").write_text("a live session's work\n", encoding="utf-8")
    (root / "CHANGELOG_AUTO.md").write_text("# log\n### an entry written since\n", encoding="utf-8")
    assert snap.changed(zip_path) == [("changed", "CHANGELOG_AUTO.md"), ("changed", "basil/mine.py"),
                                      ("changed", "basil/theirs.py"), ("new", "basil/new_mine.py")]
    put = snap.restore(zip_path, only=["basil\\mine.py", "./basil/new_mine.py"])
    out = capsys.readouterr().out
    assert put == ["basil/mine.py"] and "restored 1 file from" in out
    assert "not in the snapshot (new since it; delete it if your change made it): basil/new_mine.py" in out
    assert (root / "basil" / "mine.py").read_text(encoding="utf-8") == "old mine\n"
    assert (root / "basil" / "theirs.py").read_text(encoding="utf-8") == "a live session's work\n"  # untouched
    assert "entry written since" in (root / "CHANGELOG_AUTO.md").read_text(encoding="utf-8")
    with zipfile.ZipFile(zip_path) as z:  # a full restore is still there for a run with the repo to itself
        assert sorted(z.namelist()) == ["CHANGELOG_AUTO.md", "basil/mine.py", "basil/theirs.py"]


REVIEW_LOG = _log(
    _entry("2026-11-28 23:40", "House manual", "23-house-manual", "shipped",
           notes="Basil restarted and came back in 10 s."),
    _entry("2026-11-28 21:43", "HUD 2.0: Home", "23-plain-thing", "partial", files="hud/src/x.tsx",
           tests="2,114 Python passed, 1 failed: tests/test_tablet_hearing.py, the same external failure",
           notes="the Appllama MCP wasn't available on this run"),
    _entry("2026-11-28 21:37", "HUD 2.0: Missions", "23-plain-thing", "partial", files="hud/src/y.tsx",
           tests="2,113 Python passed, 1 failed: tests/test_tablet_hearing.py",
           notes="no screenshots (browser pane refused). HUD-only, no restart."),
    _entry("2026-11-28 21:05", "Since you slept", "23-since-you-slept", "shipped"),
    "### 2026-11-28 21:01 - BUILD - A heading in the wrong format (x) - shipped\nNot readable.\n\n",
    _entry("2026-11-27 23:00", "Stuck thing", "23-stuck-thing", "partial"),
    _entry("2026-11-27 22:00", "Stuck thing", "23-stuck-thing", "partial"),
    _entry("2026-11-27 21:30", "Stuck thing", "23-stuck-thing", "partial"),
    _entry("2026-11-27 21:10", "Stuck thing", "23-stuck-thing", "partial"),
)


def test_last_night_is_the_last_finished_night() -> None:
    assert nr.last_night(datetime(2026, 11, 29, 21, 5)) == date(2026, 11, 28)  # the night's first run
    assert nr.last_night(datetime(2026, 11, 30, 0, 40)) == date(2026, 11, 28)  # a first run that started late
    assert nr.last_night(datetime(2026, 11, 30, 10, 0)) == date(2026, 11, 29)  # the morning after


def test_the_review_finds_stalls_carried_failures_and_missing_tools() -> None:
    r = nr.review(REVIEW_LOG, BACKLOG, date(2026, 11, 28), now=datetime(2026, 11, 29, 21, 5))
    assert (r["entries"], r["items"], r["shipped"], r["partial"], r["failed"]) == (4, 3, 2, 1, 0)
    assert r["suite"] == (2100, 2100)
    assert [(f"{a:%H:%M}", f"{b:%H:%M}") for a, b in r["quiet"]] == [("21:43", "23:40"), ("23:40", "06:15")]
    assert r["carried"] == [("tests/test_tablet_hearing.py", 2)]
    assert [e.split(" ", 1)[1] for e in r["excused"]] == ["HUD 2.0: Home"]
    assert dict(r["tools"]) == {"appllama": 1, "browser pane": 1}
    assert r["restarts"] == 1  # "HUD-only, no restart" isn't one
    assert r["stalled"] == [("23-stuck-thing", 4)] and ("23-plain-thing", 2) in r["in_progress"]
    assert all(k != "23-parked-thing" for k, _ in r["in_progress"])
    assert r["waiting"] == [("23-parked-thing", "the box")]
    assert [n for n, _ in r["unreadable"]] == [REVIEW_LOG.splitlines().index(
        "### 2026-11-28 21:01 - BUILD - A heading in the wrong format (x) - shipped") + 1]
    assert r["order"][0].startswith("Nightly review (22-nightly-review)")
    assert r["appllama"] == 0 and r["design_entries"] == 2  # two HUD builds, no credits logged
    text = nr.render(r)
    for line in ("Carried test failures", "tests/test_tablet_hearing.py in 2 entries", "Stalled: still open",
                 "23-stuck-thing: 4 slices", "21:43 → 23:40 (117 min)", "Waiting on the user", "Next picks",
                 "HUD and app builds went without design research"):
        assert line in text, line


def test_the_appllama_budget_front_loads_whats_left() -> None:
    """Nov 29, the user: "use up applama now": tonight may use everything that's left, up to the daily limit."""
    now = datetime(2026, 11, 28, 22, 50)
    reset = datetime(2026, 12, 27, 18, 0)  # Dec 28 00:00 UTC, in Chicago
    log = _log(
        _entry("2026-11-28 22:40", "HUD 2.0 leftovers", "21-hud-2-0-leftovers", "partial", files="hud/src/a.tsx",
               notes="Appllama: 18 credits (1,467 left). Appllama: 8 credits tonight in all."),
        _entry("2026-11-28 21:30", "Health", "20-health", "shipped", notes="Appllama: 6 credits (1,479 left)"),
        _entry("2026-11-28 20:10", "A live fix", "x-live", "shipped", notes="Appllama: 50 credits (before 9 PM)"))
    assert ab.spent_tonight(log, now) == 24  # a running total and the evening's live work don't count
    assert ab.nights_left(now, reset) == 29  # Nov 28 … Dec 26; the night of Dec 27 starts after the reset
    assert ab.nights_left(datetime(2026, 11, 29, 2, 0), reset) == 29  # still the night of Nov 28
    assert ab.nights_left(datetime(2026, 11, 29, 21, 5), reset) == 28
    b = ab.budget(1461, date(2026, 12, 28), now, log, reset_local=reset)
    assert b["target"] == ab.PER_DAY == 400 and b["spent"] == 24 and b["nights"] == 29
    assert b["tonight_left"] == 376 and b["item"] == ab.BUILD_SHARE == 40 and b["study"] == ab.STUDY_SHARE == 150
    text = ab.render(b, date(2026, 12, 28))
    assert "Tonight's target: 400 credits" in text and "This build: up to 40" in text
    assert "The nightly design study: up to 150" in text and "use up applama now" in text
    assert "hud/research/INDEX.md" in text and "scripts/appllama_sheet.py" in text
    assert 'Log it in the entry\'s Notes as "Appllama: <N> credits (<left after> left)".' in text
    # a little left: all of it, shares capped at what's left
    low = ab.budget(30, date(2026, 12, 28), now, reset_local=reset)
    assert (low["target"], low["tonight_left"], low["item"], low["study"]) == (30, 30, 30, 30)
    # the daily limit reached tonight: it says so; nothing left this month: it says that instead
    big = _log(_entry("2026-11-28 23:00", "Big", "20-big", "shipped", notes="Appllama: 400 credits"))
    capped = ab.budget(900, date(2026, 12, 28), now, big, reset_local=reset)
    assert capped["tonight_left"] == 0 and "Tonight's budget is spent (the daily limit)" in ab.render(
        capped, date(2026, 12, 28))
    gone = ab.budget(0, date(2026, 12, 28), now, big, reset_local=reset)
    assert gone["tonight_left"] == 0 and "This month's credits are spent" in ab.render(gone, date(2026, 12, 28))
    assert ab.budget(9000, date(2026, 12, 28), datetime(2026, 12, 26, 21, 5), reset_local=reset)["target"] == 400


def test_an_afternoon_before_the_reset_has_one_night_left() -> None:
    assert ab.nights_left(datetime(2026, 12, 27, 14, 0), datetime(2026, 12, 28, 0, 0)) == 1
