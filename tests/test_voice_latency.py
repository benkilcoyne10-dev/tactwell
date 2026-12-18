"""Voice timing: each phone turn split into hearing, thinking and talking; medians and the slowest step named."""
from __future__ import annotations

import json

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil.app import BasilApp
from basil.server import create_app
from basil.voice.latency import KEEP, KEY, LatencyLog, TurnTimer, asks_about_speed
from tests.conftest import FakeAnthropic, text_message


class Tick:
    def __init__(self) -> None:
        self.t = 100.0

    def __call__(self) -> float:
        return self.t


def timed(hear: float, think: float, talk: float) -> TurnTimer:
    c = Tick()
    t = TurnTimer(clock=c)
    c.t += hear
    t.heard()
    c.t += think
    t.clip()
    c.t += 0.2
    t.clip()  # only the first clip counts
    c.t += talk - 0.2
    t.done()
    return t


def test_stages_in_ms() -> None:
    s = timed(0.4, 2.5, 3.0).stages()
    assert s == {"hearing": 400, "thinking": 2500, "talking": 3000, "total": 5900}


def test_turn_with_no_clip_has_no_thinking_stage() -> None:
    c = Tick()
    t = TurnTimer(clock=c)
    c.t += 0.3
    t.heard()
    c.t += 1
    t.done()
    assert t.stages() == {"hearing": 300, "total": 1300}


def test_summary_names_the_slowest_step(db) -> None:  # type: ignore[no-untyped-def]
    log = LatencyLog(db, now=lambda: 1_700_000_000)
    for think in (2.0, 3.0, 9.0):
        log.record(timed(0.5, think, 1.0), "phone", "brain")
    s = log.summary()
    assert s["turns"] == 3 and s["slowest"] == "thinking"
    assert s["median_ms"]["thinking"] == 3000 and s["median_ms"]["hearing"] == 500
    assert "thinking of the answer at 3.0 s" in s["line"] and "first words after 3.5 s" in s["line"]
    assert s["recent"][0]["thinking"] == 9000


def test_p95_shows_the_slow_turns_once_there_are_enough(db) -> None:  # type: ignore[no-untyped-def]
    log = LatencyLog(db)
    for i in range(9):
        log.record(timed(0.1, 1.0, 1.0), "phone", "brain")
    assert log.summary()["p95_ms"] == {}  # too few turns to speak of a slow tail
    for think in [1.0] * 10 + [8.0]:
        log.record(timed(0.1, think, 1.0), "phone", "brain")
    s = log.summary()  # 20 turns, one slow: the 19th of 20 is still ordinary
    assert s["p95_ms"]["thinking"] == 1000
    log.record(timed(0.1, 8.0, 1.0), "phone", "brain")
    assert log.summary()["p95_ms"]["thinking"] == 8000


def test_keeps_only_the_last_turns_and_no_words(db) -> None:  # type: ignore[no-untyped-def]
    log = LatencyLog(db)
    for _ in range(KEEP + 5):
        log.record(timed(0.1, 1, 1), "phone", "brain")
    rows = json.loads(db.get_setting(KEY))
    assert len(rows) == KEEP
    assert set(rows[0]) <= {"at", "path", "handled_by", "hearing", "thinking", "talking", "total"}


def test_test_sessions_never_record(db) -> None:  # type: ignore[no-untyped-def]
    assert LatencyLog(db).record(timed(0.1, 1, 1), session="zz-test-voice") == {}
    assert LatencyLog(db).turns() == []


def test_empty_summary_is_honest(db) -> None:  # type: ignore[no-untyped-def]
    s = LatencyLog(db).summary()
    assert s["turns"] == 0 and "No timed voice turns yet" in s["line"]


def test_bad_row_ignored(db) -> None:  # type: ignore[no-untyped-def]
    db.set_setting(KEY, "garbage")
    assert LatencyLog(db).summary()["turns"] == 0


@pytest.mark.parametrize("said,yes", [
    ("Basil, why are you so slow?", True), ("why are you slow", True), ("how fast are you", True),
    ("what's slowing you down?", True), ("why is the wifi slow", False), ("talk faster", False),
    ("why are you so slow to answer emails from Dana", False),
])
def test_asks_about_speed(said: str, yes: bool) -> None:
    assert asks_about_speed(said) is yes


async def test_phone_stream_records_a_turn(settings, clock) -> None:  # type: ignore[no-untyped-def]
    fake = FakeAnthropic([text_message("Forty-two.")])
    basil = BasilApp(settings, fake, clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        resp = await client.post("/api/voice/phone/stream", json={"text": "what is the tallest mountain"})
        assert resp.status == 200
        await resp.read()
        summary = await (await client.get("/api/voice/latency")).json()
        assert summary["turns"] == 1 and summary["recent"][0]["path"] == "tablet"
        assert "total" in summary["recent"][0]
        asked = await client.post("/api/voice/phone/stream", json={"text": "Basil, why are you so slow?"})
        lines = [json.loads(x) for x in (await asked.text()).splitlines() if x.strip()]
        done = [x for x in lines if x["type"] == "done"][0]
        assert "slowest step" in done["reply"] and len(fake.stream_calls) == 1  # answered with no model call
    finally:
        await client.close()
        await basil.stop()
