"""Long run: with paid background jobs off (a new install), the nightly reflection is skipped quietly. It used to
raise every 5 minutes from 21:30 to midnight, each time a traceback in basil.log."""
from __future__ import annotations

from datetime import datetime
import json
from typing import Any

from basil import paid
from basil.memory.curiosity import Curiosity
from conftest import CHICAGO, FakeAnthropic, text_message


class _Brain:
    available = True
    ledger = None

    def __init__(self, db: Any, client: Any) -> None:
        self.guard = paid.Guard(db, lambda: False, lambda: 1.0)
        self.client = paid.gate(client, self.guard)

    def over_budget(self) -> bool:
        return False


async def test_nightly_reflection_with_paid_jobs_off_is_skipped_not_raised(db, bus, clock) -> None:
    db.set_setting(paid.KEY, "off")
    clock.freeze(datetime(2027, 1, 4, 22, 0, tzinfo=CHICAGO))
    fake = FakeAnthropic()
    cur = Curiosity(db, bus, clock, _Brain(db, fake))
    assert cur.due()
    out = await cur.reflect("nightly")
    assert out == {"status": "skipped", "reason": "paid background jobs are off"}
    assert fake.stream_calls == []


async def test_a_reflection_the_user_asks_for_still_runs(db, bus, clock) -> None:
    db.set_setting(paid.KEY, "off")
    empty = {k: [] for k in ("map_additions", "map_updates", "questions", "guesses", "lessons", "map_tidy")}
    fake = FakeAnthropic([text_message(json.dumps({**empty, "journal": ""}))])
    cur = Curiosity(db, bus, clock, _Brain(db, fake))
    with paid.asked():
        out = await cur.reflect("manual")
    assert out["status"] == "ok"
    assert len(fake.stream_calls) == 1
