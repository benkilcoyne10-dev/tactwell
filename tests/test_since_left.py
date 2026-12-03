"""Since you left: one line after 4+ hours away, per device, from the missed-digest data, nothing marked seen."""
from __future__ import annotations

from datetime import datetime, timedelta

from basil.cos.since_left import AWAY_S, SinceLeft, one_line
from tests.conftest import CHICAGO


class FakeMissed:
    def __init__(self, groups: list[dict]) -> None:
        self.groups = groups
        self.asked: list[float] = []

    def digest(self, since: float | None = None) -> dict:
        self.asked.append(since)
        return {"groups": self.groups, "count": sum(len(g["items"]) for g in self.groups)}


GROUPS = [
    {"key": "replies", "items": [{"text": "Dana Lopez: Thursday at 2 works"}]},
    {"key": "mail", "items": [{"text": "Xcel: confirm start of service"}, {"text": "Spectrum: install window"}]},
    {"key": "packages", "items": [{"text": "Home Assistant Green: shipped, expected Dec 2"}]},
    {"key": "plan", "items": [{"text": "Book movers: done"}]},
    {"key": "notices", "items": [{"text": "a"}, {"text": "b"}, {"text": "c"}]},
]


def test_one_line_orders_and_compresses() -> None:
    line = one_line(GROUPS, 6 * 3600)
    assert line == ("Since you left 6 h ago: Dana Lopez replied · Home Assistant Green: shipped, expected Dec 2 · "
                    "2 emails with a step · Book movers: done · 3 notices.")


def test_one_line_caps_length_and_counts_the_rest() -> None:
    many = [{"key": "packages", "items": [{"text": f"A long package description from the Black Friday cart, number {i}: shipped"} for i in range(2)]},
            {"key": "plan", "items": [{"text": "x"}, {"text": "y"}]},
            {"key": "mail", "items": [{"text": "m"}]}, {"key": "notices", "items": [{"text": "n"}]}]
    line = one_line(many, 30 * 3600)
    assert line.startswith("Since you left 1 day ago: ") and line.endswith(" more.") and len(line) <= 200


def test_nothing_changed_means_no_line() -> None:
    assert one_line([], 9 * 3600) == ""


def test_per_device_and_only_after_four_hours(db) -> None:  # type: ignore[no-untyped-def]
    now = [datetime(2026, 12, 3, 8, tzinfo=CHICAGO).timestamp()]
    missed = FakeMissed(GROUPS)
    sl = SinceLeft(db, missed, time_fn=lambda: now[0])
    first = sl.seen("phone")
    assert first == {"away_s": 0, "line": "", "count": 0}  # a device's first look has nothing to compare
    now[0] += 3 * 3600
    assert sl.seen("phone")["line"] == ""  # three hours isn't away
    assert sl.seen("laptop")["line"] == ""  # a new device starts its own clock
    left_at = now[0]
    now[0] += AWAY_S + 60
    back = sl.seen("phone")
    assert back["line"].startswith("Since you left 4 h ago: Dana Lopez replied") and back["count"] == 8
    assert missed.asked == [left_at]  # the digest runs from when this device last looked
    assert sl.seen("phone")["line"] == ""  # and only once: the next look is seconds later


def test_device_names_are_cleaned(db) -> None:  # type: ignore[no-untyped-def]
    sl = SinceLeft(db, FakeMissed([]), time_fn=lambda: 1_000_000.0)
    sl.seen("../../etc<script>")
    sl.seen("")
    import json

    assert set(json.loads(db.get_setting("sinceleft.devices"))) == {"etcscript", "hud"}


async def test_real_digest_and_api(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        assert (await (await client.post("/api/since-left", json={"device": "zz-test"})).json())["line"] == ""
        start = clock.now()
        clock.freeze(start + timedelta(hours=5))
        basil.db.execute("INSERT INTO notifications (ts, kind, text, seen) VALUES (?, ?, ?, 0)",
                         (clock.now().timestamp() - 60, "heads_up", "Snow starts at 4 PM, 80% chance"))
        body = await (await client.post("/api/since-left", json={"device": "zz-test"})).json()
        assert body["line"] == "Since you left 5 h ago: 1 notice." and body["away_s"] == 5 * 3600
        unseen = basil.db.query("SELECT id FROM notifications WHERE seen=0")
        assert len(unseen) == 1  # the line never marks anything seen
    finally:
        await client.close()
        await basil.stop()
