"""The nightly sweep never calls something fixed or quiet that it didn't look at."""
from __future__ import annotations

from basil.cos.securitywatch import Knocks, check, check_knocks, check_startup, held_over


def test_a_repointed_startup_entry_is_seen_and_an_update_is_not() -> None:
    before = {"Run: App": r"C:\Apps\app-1.2.3\app.exe", "Run: Tool": r"C:\Tools\tool.exe"}
    same = {"Run: App": r"C:\Apps\app-1.3.0\app.exe", "Run: Tool": r"C:\Tools\tool.exe"}
    assert check_startup(same, before)[0]["status"] == "ok"
    moved = {**same, "Run: Tool": r"C:\Users\x\AppData\Temp\tool.exe"}
    out = check_startup(moved, before)
    assert out[0]["status"] == "warn" and "different program" in out[0]["detail"]


def test_a_timed_out_windows_read_keeps_what_was_open() -> None:
    open_before = [check("firewall", "The firewall", "bad", "off"), check("token", "The API token", "warn", "short")]
    tonight = [check("windows", "Windows security", "unknown", "didn't run"), check("token", "t", "ok", "fine")]
    held = held_over(tonight, open_before, set())
    assert [f["id"] for f in held] == ["firewall"]  # the token check ran, so that one really is fixed


def test_a_fresh_start_says_how_far_back_it_counts() -> None:
    knocks = Knocks()
    assert "since Basil started" in check_knocks(knocks, knocks.started + 3600)["detail"]
    assert "in the last day" in check_knocks(knocks, knocks.started + 90000)["detail"]
