"""The user → Basil → Claude Code, the queue side (basil/claude_inbox.py, scripts/claude_inbox.py, scripts/next_task.py).

A confirmed request waits as one file until the overnight builder takes it, ahead of the roadmap. The builder claims
and closes it; the changelog closes it too if the run forgets, so a request is never built twice, and one that runs
keep dropping goes back to the user instead of looping all night.
"""
from __future__ import annotations

import importlib.util
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from basil.claude_inbox import (HOLD_S, MAX_ATTEMPTS, STALE_S, UNPICKED_S, ClaudeInbox, builder_brief, clean,
                                runs_when, short_name)
from basil.roadmap import parse_runs

CHI = ZoneInfo("America/Chicago")
SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
HEADER = ("# Automatic changelog\n\n    ### YYYY-MM-DD HH:MM · BUILD|RESEARCH|AUDIT · Item name (item-id) · "
          "shipped|failed|partial\n\n")


class Ticker:
    """A clock the test moves by hand (10:51 PM Central to start)."""

    def __init__(self) -> None:
        self.t = datetime(2026, 11, 28, 22, 51, tzinfo=CHI).timestamp()

    def now(self) -> datetime:
        return datetime.fromtimestamp(self.t, CHI)

    def time(self) -> float:
        return self.t


def inbox(root: Path, ticker: Ticker | None = None, changelog: Path | None = None) -> ClaudeInbox:
    t = ticker or Ticker()
    return ClaudeInbox(root / "claude_requests", changelog, now_fn=t.now, time_fn=t.time)


def load(name: str):  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(f"script_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def entry(rid: str, result: str, summary: str, at: str = "2026-11-28 23:20") -> str:
    return f"### {at} · BUILD · the user's request: bigger Today font ({rid}) · {result}\n{summary}\n- Files: x\n\n"


def test_a_request_is_kept_as_owner_said_it_and_closed_once(tmp_path: Path) -> None:
    box = inbox(tmp_path)
    rec = box.add("Make the Today card's font bigger\x07", words="Basil, tell Claude to make the Today font bigger",
                  readback="Have Claude Code make the Today card's font bigger.", source="voice", session="voice:up")
    assert rec["status"] == "queued" and rec["id"].startswith("req-20261128-2251-") and rec["request"].endswith("bigger")
    assert box.get(rec["id"])["words"] == "Basil, tell Claude to make the Today font bigger"
    assert [r["id"] for r in box.queue()] == [rec["id"]]
    working = box.claim(rec["id"], "overnight builder")
    assert working["status"] == "working" and working["attempts"] == 1 and box.queue() == []  # a run is on it
    done = box.close(rec["id"], "done", "The Today card's text is 18 px now, up from 15.")
    assert done["status"] == "done" and [r["id"] for r in box.unannounced()] == [rec["id"]]
    box.mark_announced(rec["id"])
    assert box.unannounced() == []
    late = box.close(rec["id"], "failed", "changed my mind")  # The user already heard; a late close changes nothing
    assert late["status"] == "done" and box.get(rec["id"])["summary"].startswith("The Today card")
    with pytest.raises(ValueError):
        box.add("  ")


def test_its_id_and_name_make_a_changelog_heading_next_task_can_read(tmp_path: Path) -> None:
    rec = inbox(tmp_path).add("Have Claude fix the · weird dot in the HUD clock. Also check the font.")
    name = short_name(rec)
    assert name == "the user's request: fix the - weird dot in the HUD clock"
    runs = parse_runs(entry(rec["id"], "shipped", "Fixed.").replace("the user's request: bigger Today font", name))
    assert runs and runs[0]["id"] == rec["id"] and runs[0]["name"] == name
    assert short_name({"request": "HUD clock shows seconds"}) == "the user's request: HUD clock shows seconds"


def test_the_changelog_closes_a_request_the_run_forgot_to_close(tmp_path: Path) -> None:
    log = tmp_path / "CHANGELOG_AUTO.md"
    box = inbox(tmp_path, changelog=log)
    first, second = box.add("make the Today font bigger"), box.add("add a dark mode toggle")
    box.claim(first["id"])
    log.write_text(HEADER + entry(first["id"], "shipped", "Today's text is bigger now."), encoding="utf-8")
    changed = box.reconcile()
    assert [r["id"] for r in changed] == [first["id"]]
    closed = box.get(first["id"])
    assert closed["status"] == "done" and closed["summary"] == "Today's text is bigger now."
    assert closed["logged_as"].endswith(f"({first['id']}) · shipped")
    assert box.get(second["id"])["status"] == "queued" and box.reconcile() == []  # nothing new to apply


def test_a_partial_goes_to_the_next_run_and_a_waiting_one_goes_to_owner(tmp_path: Path) -> None:
    log = tmp_path / "CHANGELOG_AUTO.md"
    box = inbox(tmp_path, changelog=log)
    big, blocked = box.add("rebuild the whole HUD in a new style"), box.add("connect the new thermostat")
    box.claim(big["id"])
    box.claim(blocked["id"])
    log.write_text(HEADER + entry(big["id"], "partial", "First slice: the colors changed; the layout is next.")
                   + entry(blocked["id"], "partial", "Not started: needs the user to say which thermostat.", "2026-11-28 23:10"),
                   encoding="utf-8")
    box.reconcile()
    carried = box.get(big["id"])
    assert carried["status"] == "queued" and carried["note"].startswith("First slice") and carried["attempts"] == 1
    assert [r["id"] for r in box.queue()] == [big["id"]]  # the next run carries on, told what the last one did
    assert "the last run on it said: First slice" in builder_brief(carried)
    assert box.get(blocked["id"])["status"] == "needs_you"
    box.claim(big["id"])
    assert box.reconcile() == [] and box.get(big["id"])["status"] == "working"  # the old partial isn't replayed


def test_a_run_that_died_gives_it_back_and_three_runs_is_enough(tmp_path: Path) -> None:
    ticker = Ticker()
    box = inbox(tmp_path, ticker)
    rec = box.add("make the voice faster")
    for attempt in range(1, MAX_ATTEMPTS + 1):
        assert [r["id"] for r in box.queue()] == [rec["id"]]
        assert box.claim(rec["id"])["attempts"] == attempt
        assert box.queue() == []  # being worked on
        ticker.t += STALE_S + 60  # ...and that run died
    assert box.queue() and box.reconcile()[0]["status"] == "needs_you"
    assert box.get(rec["id"])["summary"].startswith(f"{MAX_ATTEMPTS} overnight runs")
    assert box.queue() == []


def test_one_untouched_for_a_whole_night_is_said_once(tmp_path: Path) -> None:
    ticker = Ticker()
    box = inbox(tmp_path, ticker)
    rec = box.add("make the voice faster")
    assert box.unpicked() == []
    ticker.t += UNPICKED_S + 1
    assert [r["id"] for r in box.unpicked()] == [rec["id"]]
    box.mark_warned(rec["id"])
    assert box.unpicked() == []


def test_a_hold_puts_it_off_for_tonight_without_counting_as_a_try(tmp_path: Path) -> None:
    ticker = Ticker()
    box = inbox(tmp_path, ticker)
    rec = box.add("make the wake word more sensitive")
    box.claim(rec["id"])
    why = "Audio files are hands-off tonight while the live session fixes audio."
    held = box.hold(rec["id"], why)
    assert held["status"] == "queued" and held["attempts"] == 0 and box.queue() == []  # off tonight's queue
    assert [r["id"] for r in box.unpicked()] == [rec["id"]]  # Basil tells the user why, once
    box.mark_warned(rec["id"])
    box.hold(rec["id"], why)
    assert box.unpicked() == []  # the same reason again: he already knows
    ticker.t += HOLD_S + 60
    assert [r["id"] for r in box.queue()] == [rec["id"]]  # back the next night
    with pytest.raises(ValueError):
        box.hold(rec["id"], "  ")
    box.close(rec["id"], "done", "Done.")
    with pytest.raises(ValueError):
        box.hold(rec["id"], "too late")


def test_cancel_only_before_a_run_takes_it(tmp_path: Path) -> None:
    box = inbox(tmp_path)
    keep, drop = box.add("make the voice faster"), box.add("make the voice slower")
    assert box.cancel(drop["id"])["status"] == "cancelled" and [r["id"] for r in box.queue()] == [keep["id"]]
    box.claim(keep["id"])
    with pytest.raises(ValueError):
        box.cancel(keep["id"])
    with pytest.raises(ValueError):
        box.close(drop["id"], "done", "built it anyway")


def test_ids_never_reach_outside_the_inbox(tmp_path: Path) -> None:
    box = inbox(tmp_path)
    assert box.get("../../.env") is None and box.get("req-20261128-2251-zzzz") is None
    for bad in ("..\\..\\.env", "req-20261128-2251-ab12/../../x", ""):
        with pytest.raises(KeyError):
            box.claim(bad)
    box.root.mkdir(parents=True, exist_ok=True)
    (box.root / "req-evil.json").write_text('{"id": "../../.env", "status": "queued"}', encoding="utf-8")
    (box.root / "req-20261128-2251-ab12.json").write_text("{not json", encoding="utf-8")
    assert box.all() == [] and box.queue() == [] and box.reconcile() == []


def test_a_lock_left_by_a_crash_does_not_block_the_queue(tmp_path: Path) -> None:
    box = inbox(tmp_path)
    box.root.mkdir(parents=True)
    lock = box.root / ".lock"
    lock.write_text("", encoding="utf-8")
    old = time.time() - 120
    os.utime(lock, (old, old))
    assert box.add("make the voice faster")["status"] == "queued" and not lock.exists()


@pytest.mark.parametrize("hour,minute,tonight", [(22, 0, False), (2, 30, False), (5, 30, False), (5, 45, True),
                                                 (14, 0, True), (20, 59, True)])
def test_when_the_builder_takes_it(hour: int, minute: int, tonight: bool) -> None:
    said = runs_when(datetime(2026, 11, 28, hour, minute, tzinfo=CHI))
    assert ("9 PM" in said) is tonight and "ahead of the roadmap" in said


def test_the_brief_says_exactly_how_to_claim_and_close(tmp_path: Path) -> None:
    rec = inbox(tmp_path).add("Make the Today card's font bigger", words="tell Claude to make the font bigger",
                              source="voice")
    brief = builder_brief(rec)
    rid = rec["id"]
    assert brief.startswith(f"1. [REQUEST] the user's request: make the Today card's font bigger  ({rid})")
    for needed in (f"claude_inbox.py start {rid}", f"claude_inbox.py done {rid} --summary", f"failed {rid}",
                   f"needs-you {rid}", f"hold {rid} --summary", f"snapshot.py {rid}", "no BACKLOG.md line", "by voice",
                   "his own words that turn: \"tell Claude to make the font bigger\"", "never touch .env",
                   f"· BUILD · the user's request: make the Today card's font bigger ({rid}) · shipped|failed|partial"):
        assert needed in brief, needed


def test_the_script_claims_and_closes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    script = load("claude_inbox")
    box = inbox(tmp_path)
    rid = box.add("make the Today font bigger")["id"]
    assert script.main(["next"], inbox=box) == 0 and "[REQUEST]" in capsys.readouterr().out
    assert script.main(["start", rid], inbox=box) == 0 and box.get(rid)["status"] == "working"
    assert script.main(["done", rid], inbox=box) == 2  # Basil needs the sentence for the user
    assert script.main(["done", rid, "--summary", "Bigger now: 18 px."], inbox=box) == 0
    assert box.get(rid)["status"] == "done" and box.get(rid)["summary"] == "Bigger now: 18 px."
    assert script.main(["needs-you", "req-20261128-2251-ffff", "--summary", "?"], inbox=box) == 4
    assert script.main(["start", rid], inbox=box) == 5  # already closed
    assert script.main(["bogus"], inbox=box) == 2 and script.main(["start"], inbox=box) == 2
    capsys.readouterr()
    assert script.main(["next"], inbox=box) == 0 and capsys.readouterr().out.startswith("EMPTY")
    assert script.main(["list"], inbox=box) == 0 and "Bigger now" in capsys.readouterr().out
    later = box.add("make the wake word more sensitive")["id"]
    assert script.main(["hold", later], inbox=box) == 2  # Basil needs the reason for the user
    assert script.main(["hold", later, "--summary", "Audio is hands-off tonight."], inbox=box) == 0
    assert box.get(later)["status"] == "queued" and box.queue() == []


def test_next_task_puts_owners_requests_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                            capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "BACKLOG.md").write_text(
        "# Roadmap\n\n## 1. Now\n- [ ] **Signature tracker**: count sheets. {S, NOW} ★★★\n", encoding="utf-8")
    log = tmp_path / "CHANGELOG_AUTO.md"
    log.write_text(HEADER, encoding="utf-8")
    box = ClaudeInbox(tmp_path / "data" / "claude_requests", log)
    rid = box.add("make the Today font bigger", source="chat")["id"]
    nt = load("next_task")
    monkeypatch.setattr(nt, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["next_task.py"])
    assert nt.main() == 0
    out = capsys.readouterr().out
    assert out.startswith(f"1. [REQUEST] the user's request: make the Today font bigger  ({rid})") and "start " + rid in out
    monkeypatch.setattr(sys, "argv", ["next_task.py", "--top", "3"])
    nt.main()
    listed = capsys.readouterr().out
    assert listed.index("1. [REQUEST]") < listed.index("2. [BUILD] Signature tracker")
    log.write_text(HEADER + entry(rid, "shipped", "Bigger now."), encoding="utf-8")  # the run logged it
    monkeypatch.setattr(sys, "argv", ["next_task.py"])
    nt.main()
    assert capsys.readouterr().out.startswith("1. [BUILD] Signature tracker") and box.get(rid)["status"] == "done"


def test_clean_keeps_his_words_and_drops_junk() -> None:
    assert clean("make it\x00 bigger\r\n\r\n\r\n\r\nplease") == "make it bigger\n\nplease"
    assert clean("x" * 50, 10).endswith("…") and len(clean("x" * 50, 10)) == 10
    assert clean(" a \n b ", one_line=True) == "a b"
