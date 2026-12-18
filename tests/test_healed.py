from datetime import datetime

from basil.healed import healed_overnight

LOG = """==== 2026-12-14 20:10:00 Basil stopped after 100 s, exit 1. ====
==== 2026-12-15 01:30:05 Basil stopped after 900 s, exit 3221225477 (0xC0000005): access violation. ====
traceback line
==== 2026-12-15 03:00:00 Basil stopped after 50 s, exit 4294967295 (0xFFFFFFFF): ended from outside (Stop-Process, Task Manager). ====
==== 2026-12-15 04:45:00 Basil stopped after 3000 s, exit 1. ====
garbage ==== not a header
"""
NOW = datetime(2026, 12, 15, 7, 30)


def _log(tmp_path, text=LOG):
    p = tmp_path / "crashes.log"
    p.write_text(text, "utf-8")
    return p


def test_counts_only_unasked_stops_since_nine_pm(tmp_path):
    got = healed_overnight(_log(tmp_path), NOW)
    assert got["count"] == 2  # the 8 PM stop is before the night; the Stop-Process one was asked for
    assert "4:45 AM" in got["line"] and "2 times" in got["line"]


def test_single_heal_line(tmp_path):
    p = _log(tmp_path, "==== 2026-12-15 01:30:05 Basil stopped after 9 s, exit 1. ====\n")
    assert healed_overnight(p, NOW)["line"] == "Basil stopped on his own and the supervisor brought him back at 1:30 AM."


def test_nothing_broke_says_nothing(tmp_path):
    assert healed_overnight(_log(tmp_path, "==== 2026-12-15 03:00:00 Basil stopped after 5 s, ended from outside ====\n"), NOW) is None
    assert healed_overnight(tmp_path / "missing.log", NOW) is None


def test_afternoon_says_nothing(tmp_path):
    assert healed_overnight(_log(tmp_path), datetime(2026, 12, 15, 14, 0)) is None


def test_briefing_carries_the_line(tmp_path):
    from basil.clock import Clock
    from basil.tools.briefing import BriefingService

    svc = BriefingService.__new__(BriefingService)
    clock = Clock()
    clock.freeze(NOW)
    svc.clock = clock
    svc.crash_log = _log(tmp_path)
    assert svc.healed_overnight()["count"] == 2
