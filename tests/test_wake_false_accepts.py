import importlib.util
from datetime import datetime
from pathlib import Path

spec = importlib.util.spec_from_file_location("wfa", Path(__file__).resolve().parent.parent / "scripts" / "wake_false_accepts.py")
wfa = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wfa)

LOG = [
    "2026-12-14 10:00:00,000 INFO basil.voice.pipeline: voice: 100 bytes from living_room, heard 0 chars",
    "2026-12-14 10:00:01,000 INFO basil.voice.pipeline: voice: no words in that clip from living_room: ignored",
    "2026-12-14 10:30:00,000 INFO basil.voice.pipeline: voice: 100 bytes from tablet, heard 20 chars",
    "2026-12-14 10:30:01,000 INFO basil.voice.pipeline: voice: a follow-up in tablet (20 chars) was meant for Basil",
    "2026-12-14 11:00:00,000 INFO basil.voice.pipeline: voice: 100 bytes from living_room, heard 8 chars",
    "2026-12-14 11:00:01,000 INFO basil.voice.pipeline: voice: no wake word in those 8 chars: ignored",
    "2026-12-14 11:00:02,000 INFO basil.voice.pipeline: voice: dropped a second copy of 8 chars",
    "2026-12-14 12:00:00,000 INFO basil.voice.pipeline: voice: 9 chars weren't for Basil: no reply",
    "noise without a stamp",
]


def test_counts_each_clip_once_per_room():
    r = wfa.parse(LOG)
    assert r["rooms"]["living_room"] == {"clips": 2, "false": 2}
    assert r["rooms"]["tablet"] == {"clips": 1, "false": 0}
    assert r["hours"] == 2.0


def test_report_rate_and_short_log():
    lines = wfa.report(wfa.parse(LOG))
    assert "living_room: 2 false of 2 wakes, 1.00/h" in lines
    short = wfa.report(wfa.parse(LOG[:2]))
    assert "n/a" in short[1]


def test_since_filters_and_empty_log():
    assert wfa.parse(LOG, since=datetime(2026, 12, 14, 11, 30))["rooms"] == {}
    assert wfa.report({"rooms": {}, "hours": 0}) == ["no wake clips in the log"]
