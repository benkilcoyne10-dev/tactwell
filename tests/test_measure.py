"""Request measurement (basil/measure.py): off by default, daily counts only, closed words, seven days."""
from __future__ import annotations

import json
import socket
import sqlite3
from datetime import timedelta
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil import measure
from basil.app import BasilApp
from basil.server import create_app
from tests.conftest import FakeAnthropic, text_message, tool_message


@pytest.fixture
async def app(settings, clock):  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, fake := FakeAnthropic(), clock=clock, background=False, mcp_config={})
    basil.fake_client = fake  # type: ignore[attr-defined]  # brain.client is the paid-jobs gate around it
    await basil.start()
    yield basil
    await basil.stop()


class Ticks:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def rows(app: Any) -> dict[tuple[str, str], dict[str, Any]]:
    return {(r["category"], r["outcome"]): r for r in app.db.query("SELECT * FROM request_stats")}


def on(app: Any) -> Ticks:
    app.switchboard.set("request_stats", "on")
    ticks = app.measure.clock = Ticks()
    return ticks


async def test_off_by_default_writes_nothing_and_switching_off_stops(app) -> None:  # type: ignore[no-untyped-def]
    assert app.switchboard.values()["request_stats"] == "off"
    await app.chat("what time is it", source="hud")
    await app.voice.handle_text("what time is it", speak=False)
    assert rows(app) == {} and app.measure._last == {}

    on(app)
    await app.chat("what time is it", source="hud")
    app.switchboard.set("request_stats", "off")
    assert app.measure._last == {}
    await app.chat("what's the date", source="hud")
    assert rows(app)[("info", "success")]["requests"] == 1


async def test_success_failure_and_unknown_are_counted_apart(app) -> None:  # type: ignore[no-untyped-def]
    on(app)
    app.fake_client.script = [
        tool_message(("t1", "list_pending_actions", {})), text_message("Nothing waiting."),
        tool_message(("t2", "list_pending_actions", {"nope": 1})), text_message("That failed."),
        text_message("Bears are large."),
    ]
    await app.chat("anything waiting on me at the doors", session="a", source="hud")
    await app.chat("check the pending list again oddly", session="b", source="hud")
    await app.chat("tell me about bears", session="c", source="hud")
    await app.chat("a background job", session="d", source="scheduler")  # not the user's request
    await app.chat("what time is it", session="zz-test", source="hud")

    got = rows(app)
    assert {k: v["requests"] for k, v in got.items()} == {
        ("house", "success"): 1, ("house", "failure"): 1, ("chat", "unknown"): 1}
    assert ("chat", "success") not in got  # nobody knows the words were right: never a success
    assert all(r["v"] == 1 and r["lat_under_1s"] == 1 for r in got.values())


async def test_a_voice_turn_is_timed_to_its_first_sound(app) -> None:  # type: ignore[no-untyped-def]
    ticks = on(app)
    turn = app.measure.heard("voice:office", "what time is it", audible=True)
    ticks.t = 0.2
    measure.mark(audible=False)  # words on a screen don't count for a spoken turn
    ticks.t = 5.0
    measure.mark(audible=True)
    measure.note("info", "success")
    app.measure.finish(turn)
    assert rows(app)[("info", "success")]["lat_3_to_8s"] == 1


async def test_corrections_count_against_the_request_before(app) -> None:  # type: ignore[no-untyped-def]
    ticks = on(app)

    async def say(text: str, at: float) -> None:
        ticks.t = at
        await app.voice.handle_text(text, room="office", speak=False, checked=True)

    await say("what time is it", 0)
    await say("what time is it", 6)       # said again: the first one is corrected
    await say("undo that", 12)            # and the second
    await say("what's the date", 40)
    await say("what's the date", 61)      # past 20 s: no correction
    row = rows(app)[("info", "success")]
    assert (row["requests"], row["corrected_repeat"], row["corrected_cancel"]) == (4, 1, 1)


def test_which_words_are_a_correction() -> None:
    for words in ("cancel that", "Undo.", "never mind", "No, I meant the porch", "hey basil, scratch that"):
        assert measure.correction("kitchen lights on", words) == "cancel", words
    assert measure.correction("turn on the kitchen lights", "turn the kitchen lights on") == "repeat"
    for words in ("cancel my dentist appointment on Friday", "what's the weather", "no"):
        assert measure.correction("kitchen lights on", words) == "", words


async def test_unknown_category_is_dropped_and_the_schema_takes_no_free_text(app) -> None:  # type: ignore[no-untyped-def]
    on(app)
    turn = app.measure.heard("s", "my secret words")
    measure.note("my secret words", "success")
    app.measure.finish(turn)
    assert rows(app) == {}

    good = {"day": "2026-11-26", "category": "info", "outcome": "unknown"}
    for column, bad in [("day", "Sam said"), ("category", "Sam said"), ("outcome", "Sam said"),
                        ("requests", "Sam said"), ("lat_over_20s", "Sam said"), ("v", 2)]:
        row = {**good, column: bad}
        with pytest.raises(sqlite3.IntegrityError):
            app.db.execute(f"INSERT INTO request_stats({', '.join(row)}) VALUES({', '.join('?' * len(row))})",
                           row.values())
    schema = app.db.one("SELECT sql FROM sqlite_master WHERE name='request_stats'")["sql"]
    assert all(f"'{word}'" in schema for word in (*measure.CATEGORIES, *measure.OUTCOMES))


async def test_rows_older_than_seven_days_go(app, clock) -> None:  # type: ignore[no-untyped-def]
    today = clock.now().date()
    for back in (0, 6, 7, 30):
        app.db.execute("INSERT INTO request_stats(day, category, outcome) VALUES(?, 'info', 'unknown')",
                       ((today - timedelta(days=back)).isoformat(),))
    app._prune_measure()  # works with the switch off too
    assert [r["day"] for r in app.db.query("SELECT day FROM request_stats ORDER BY day")] == [
        (today - timedelta(days=6)).isoformat(), today.isoformat()]


async def test_export_and_clear_by_hand_and_nothing_goes_out(app, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    outside: list[Any] = []
    real = socket.socket.connect

    def watch(self: Any, address: Any) -> Any:
        if isinstance(address, tuple) and not str(address[0]).startswith(("127.", "::1", "localhost")):
            outside.append(address)
        return real(self, address)

    monkeypatch.setattr(socket.socket, "connect", watch)
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    try:
        assert (await client.post("/api/settings", json={"key": "request_stats", "value": "on"})).status == 200
        assert (await client.post("/api/chat", json={"text": "what time is it"})).status == 200
        out = await (await client.get("/api/keep/request_stats/export")).json()
        assert out["count"] == 1 and "what time" not in json.dumps(out)
        armed = await (await client.post("/api/keep/request_stats/delete", json={})).json()
        assert len(rows(app)) == 1  # the first tap only arms it
        done = await (await client.post("/api/keep/request_stats/delete", json={"token": armed["token"]})).json()
        assert done["deleted"] == 1 and rows(app) == {}
    finally:
        await client.close()
    assert outside == []


async def test_a_real_spoken_turn_gets_a_latency(app) -> None:  # type: ignore[no-untyped-def]
    app.switchboard.set("request_stats", "on")
    await app.voice.handle_text("what time is it", room="office")
    row = rows(app)[("info", "success")]
    assert sum(row[column] for _, column in measure.LATENCY) == 1
