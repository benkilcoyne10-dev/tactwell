"""A message that waited on the phone: "in 10 minutes" counts from when it was written, not from when it arrived."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

import pytest

from basil.app import BasilApp
from basil.clock import Clock
from basil.config import Settings
from basil.db import Database
from basil.events import EventBus
from basil.tools.reminders import LAST_TIMER_KEY, WRITTEN, ReminderService


@pytest.fixture()
def late(tmp_path: Path) -> Iterator[tuple[ReminderService, datetime]]:
    """The message was written six minutes before it arrived."""
    db = Database(tmp_path / "t.db")
    service = ReminderService(db, EventBus(), Clock("America/Chicago"))
    now = service.clock.now()
    token = WRITTEN.set(now - timedelta(minutes=6))
    yield service, now
    WRITTEN.reset(token)
    db.close()


def in_minutes(row: dict[str, Any], now: datetime) -> float:
    return (row["due_at"] - now.timestamp()) / 60


def test_it_counts_from_when_it_was_written(late: tuple[ReminderService, datetime]) -> None:
    service, now = late
    assert in_minutes(service.add("Tea", "in 10 minutes"), now) == pytest.approx(4, abs=0.1)
    assert in_minutes(service.add("Tea", timedelta(minutes=10), kind="timer"), now) == pytest.approx(4, abs=0.1)
    assert json.loads(service.db.get_setting(LAST_TIMER_KEY)) == ["Tea", 600]  # "again" means ten minutes, not four


def test_a_time_that_passed_while_it_waited_rings_at_once(late: tuple[ReminderService, datetime]) -> None:
    service, now = late
    for when in ("in 5 minutes", timedelta(minutes=5)):
        assert 0 <= in_minutes(service.add("Oven", when), now) < 0.1
    fixed = datetime.fromtimestamp(now.timestamp() + 60, timezone.utc)
    assert in_minutes(service.add("Call", fixed), now) == pytest.approx(1, abs=0.1)  # an exact time stays


def test_a_message_that_didnt_wait_counts_from_now(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    service = ReminderService(db, EventBus(), Clock("America/Chicago"))
    now = service.clock.now()
    assert in_minutes(service.add("Tea", "in 10 minutes"), now) == pytest.approx(10, abs=0.1)
    with pytest.raises(ValueError):
        service.add("Tea", now - timedelta(minutes=5))
    db.close()


async def test_spoken_timer_and_reminder_through_the_chat(tmp_path: Path) -> None:
    settings = Settings.from_env({
        "BASIL_DATA_DIR": str(tmp_path), "BASIL_SEED_PROFILE": str(tmp_path / "none.yaml"),
        "BASIL_MINDMAP_SEED": str(tmp_path / "none.json"), "BASIL_MCP_CONFIG": str(tmp_path / "mcp.json"),
        "BASIL_TTS": "browser", "BASIL_STT": "none", "BASIL_LOCAL_LLM_URL": ""}, dotenv=None)
    app = BasilApp(settings, background=False, mcp_config={})
    await app.start()
    now = app.clock.now()
    token = WRITTEN.set(now - timedelta(minutes=6))
    try:
        for said in ("set a timer for 10 minutes", "remind me to call mom in 10 minutes"):
            assert not (await app.chat(said)).get("offline"), said
        due = [r["due_at"] for r in app.db.query("SELECT due_at FROM reminders")]
        assert len(due) == 2
        for d in due:
            assert (d - now.timestamp()) / 60 == pytest.approx(4, abs=0.2)
    finally:
        WRITTEN.reset(token)
        await app.stop()
