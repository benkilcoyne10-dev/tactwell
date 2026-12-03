"""Feature of the day: newest unused feature, mornings only, gone after a tap, never repeated."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from basil.clock import Clock
from basil.cos.featureday import CATALOG, FeatureOfTheDay, pick
from tests.conftest import CHICAGO


def test_picking_newest_unused() -> None:
    shipped = {"21-hold-time-on-the-calendar": "2026-11-27 07:36", "21-pin-to-today": "2026-11-27 08:05",
               "21-what-fits-in-20-minutes": "2026-11-27 07:44"}
    assert pick(CATALOG, [], shipped, set())["key"] == "pin"  # the newest
    assert pick(CATALOG, ["ok basil, pin that"], shipped, set())["key"] == "fits"  # he already pins
    assert pick(CATALOG, ["I've got 20 minutes before my call", "pin it"], shipped, set())["key"] == "hold"
    assert pick(CATALOG, [], shipped, {"pin", "fits", "hold"})["key"] not in ("pin", "fits", "hold")
    assert pick(CATALOG, [], {}, {e["key"] for e in CATALOG}) is None  # everything shown once: nothing more


class Roadmap:
    def runs(self, limit: int = 5) -> list[dict[str, Any]]:
        return [{"id": "21-pin-to-today", "at": "2026-11-27 08:05", "result": "shipped"},
                {"id": "21-what-fits-in-20-minutes", "at": "2026-11-27 07:44", "result": "shipped"}]


def test_mornings_only_gone_after_a_tap_never_repeated(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 11, 27, 4, 30, tzinfo=CHICAGO))
    feat = FeatureOfTheDay(db, clock, Roadmap())
    assert feat.today() == {"show": False}  # before 5 AM
    clock.freeze(datetime(2026, 11, 27, 8, 30, tzinfo=CHICAGO))
    first = feat.today()
    assert first["show"] and first["key"] == "pin" and first["say"] == "Pin that"
    assert feat.today() == first  # the same all morning
    assert feat.dismiss() and feat.today() == {"show": False}  # one tap and it's gone
    clock.freeze(datetime(2026, 11, 27, 12, 5, tzinfo=CHICAGO))
    assert feat.today() == {"show": False}  # past noon
    clock.freeze(datetime(2026, 11, 28, 8, 0, tzinfo=CHICAGO))
    assert feat.today()["key"] == "fits"  # the next day: the next feature, never "pin" again
    clock.freeze(clock.now() + timedelta(days=1))
    db.execute("INSERT INTO episodes(ts, session, role, content) VALUES (?, 'console', 'user', 'Basil, hold Saturday 2 to 4 for the outline')",
               (clock.now().timestamp(),))
    assert feat.today()["key"] not in ("pin", "fits", "hold")  # he's used hold: skipped
