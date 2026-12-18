""""When does it reset?" says only the renewal dates Basil already holds."""

import json
from datetime import datetime, time, timedelta

from basil.cos.keydates import KeyDates
from basil.voice.allowance import resets_on


class Db:
    def __init__(self, raw: str | None = None) -> None:
        self.raw = raw

    def get_setting(self, key: str) -> str | None:
        return self.raw


async def test_when_does_it_reset(tmp_path, clock) -> None:  # type: ignore[no-untyped-def]
    dates = KeyDates(tmp_path / "keydates.yaml", clock)
    ask = dates.instant
    today = clock.now().date()
    assert await ask("when does it reset?", True) is None  # nothing held: left to the model
    dates.add((today + timedelta(days=9)).isoformat(), "Squarespace renews ($23.00)")
    dates.add((today + timedelta(days=2)).isoformat(), "Haircut")
    ts = datetime.combine(today + timedelta(days=3), time(12)).timestamp()
    dates.voice_reset = lambda: resets_on(Db(json.dumps({"reset": ts, "days": {}})))
    said, kind = await ask("Basil, when do my credits reset?", True)  # type: ignore[misc]
    assert kind == "resets" and said.startswith("Voice credits renew, ")
    assert "Squarespace renews ($23.00)" in said and "Haircut" not in said
    assert await ask("when does it reset", False) is None
    dates.voice_reset = lambda: today - timedelta(days=1)  # a stale reading isn't said
    assert "Voice" not in (await ask("when does it renew", True))[0]  # type: ignore[index]


def test_resets_on_nothing_saved() -> None:
    assert resets_on(Db()) is None and resets_on(Db("{}")) is None and resets_on(Db("junk")) is None
