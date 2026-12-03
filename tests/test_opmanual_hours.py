"""The user's operating manual in the best focus window: his energy lines lean the window, his work rules keep hours clear."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from basil.cos.focuswindow import FocusWindow, best_window
from basil.cos.opmanual import OperatingManual, time_hints
from tests.conftest import CHICAGO

DAY = datetime(2026, 12, 3, 7, 30, tzinfo=CHICAGO)


def _e(section: str, text: str) -> dict[str, Any]:
    return {"section": section, "text": text}


def _ev(h0: int, m0: int, h1: int, m1: int) -> dict[str, Any]:
    return {"title": "x", "start": f"2026-12-03T{h0:02d}:{m0:02d}:00-06:00", "end": f"2026-12-03T{h1:02d}:{m1:02d}:00-06:00"}


def test_time_hints_read_only_his_words() -> None:
    h = time_hints([_e("energy", "I'm sharpest before noon"), _e("rules", "no work after 9"),
                    _e("rules", "no meetings before 10 AM"), _e("drains", "calls after 4 PM"),
                    _e("energy", "I'm foggy in the afternoon")])
    assert h["prefer"] == list(range(5, 12))  # before noon
    assert h["avoid"] == [21, 22]  # "after 9" with no AM/PM is the evening
    assert h["from"] == ["I'm sharpest before noon", "no work after 9"]  # meetings, drains and a foggy line left out
    assert time_hints([_e("energy", "best in the mornings")])["prefer"] == list(range(6, 12))
    assert time_hints([_e("rules", "nothing before 8 a.m.")])["avoid"] == [5, 6, 7]
    assert time_hints([_e("energy", "I get going after 2")])["prefer"] == list(range(14, 23))
    assert time_hints([]) == {"prefer": [], "avoid": [], "from": []}


def test_the_window_leans_to_his_best_hours() -> None:
    events = [_ev(11, 30, 13, 0)]
    s, _ = best_window(DAY, events, {})  # thin history: the late-morning guess
    assert s.hour < 12
    s, e = best_window(DAY, events, {}, prefer=set(range(14, 23)))  # "I get going after 2"
    assert s.hour >= 14


def test_his_rules_keep_hours_clear() -> None:
    now = DAY.replace(hour=19, minute=0)
    s, e = best_window(now, [], {20: 5.0, 21: 5.0}, avoid={21, 22})  # history says 9 PM, his rule says no
    assert e <= now.replace(hour=21, minute=0)
    assert best_window(now.replace(hour=20, minute=30), [], {}, avoid={21, 22}) is None  # 30 minutes isn't a window


class _Cal:
    name = "google"

    async def events(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        return [_ev(11, 30, 13, 0)]


class _Clock:
    def now(self) -> datetime:
        return DAY


async def test_the_chip_quotes_his_manual(db) -> None:  # type: ignore[no-untyped-def]
    fw = FocusWindow(db, _Clock(), _Cal())
    manual = OperatingManual(db, _Clock(), fw)
    fw.manual = manual
    plain = await fw.today()
    assert plain["manual"] == [] and "your manual" not in plain["why"]
    manual.add("energy", "I get going after 2")
    got = await fw.today()
    assert got["window"]["start_iso"] >= DAY.replace(hour=14, minute=0).isoformat()
    assert got["manual"] == ["I get going after 2"] and "“I get going after 2”" in got["why"]


async def test_a_broken_manual_never_breaks_the_window(db) -> None:  # type: ignore[no-untyped-def]
    class Boom:
        def hours(self) -> dict[str, Any]:
            raise RuntimeError("x")

    fw = FocusWindow(db, _Clock(), _Cal())
    fw.manual = Boom()
    assert (await fw.today())["window"] is not None


def test_app_wires_the_manual_into_the_window() -> None:
    from pathlib import Path
    src = Path("basil/app.py").read_text(encoding="utf-8")
    assert "self.focuswindow.manual = self.opmanual" in src
