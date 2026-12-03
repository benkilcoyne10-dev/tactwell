"""Usage ledger: per-day, per-model tokens and an estimated cost."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from basil.usage import UsageLedger, cost


def test_cost_uses_list_prices():
    row = {"input": 1_000_000, "output": 100_000, "cache_read": 2_000_000, "cache_write": 0, "searches": 3}
    # Fable 5.2: $8 in + $40 * 0.1 out + $0.20 * 2 cache + 3 searches * $0.01
    assert abs(cost("claude-fable-5-2", row) - (8 + 4 + 0.4 + 0.03)) < 1e-9
    assert cost("claude-unknown", {"input": 1_000_000}) == 4.0  # falls back to Opus 5.5 pricing


def test_ledger_records_per_day_and_model(db):
    today = [date(2026, 11, 26)]
    ledger = UsageLedger(db, today_fn=lambda: today[0])
    ledger.record("claude-fable-5-2", {"input_tokens": 1000, "output_tokens": 200, "cache_read_input_tokens": 5000,
                                       "server_tool_use": {"web_search_requests": 2}}, "scout")
    ledger.record("claude-fable-5-2", SimpleNamespace(input_tokens=500, output_tokens=100, cache_read_input_tokens=0,
                                                      cache_creation_input_tokens=0, server_tool_use=None))
    ledger.record("claude-fable-5-2", {"input_tokens": 0, "output_tokens": 0})  # empty: ignored
    row = ledger.day()["claude-fable-5-2"]
    assert row["input"] == 1500 and row["output"] == 300 and row["searches"] == 2 and row["calls"] == 2
    assert row["purposes"] == {"scout": 1, "chat": 1}
    today[0] = date(2026, 11, 27)
    summary = ledger.summary(days=2)
    assert summary["today"]["cost"] == 0 and summary["days"][1]["calls"] == 2 and summary["week_cost"] > 0


async def test_brain_turn_is_recorded(settings, fake_client):
    from basil.app import BasilApp
    from tests.conftest import text_message

    fake_client.script = [text_message("Hello the user.")]
    app = BasilApp(settings, client=fake_client, background=False)
    try:
        await app.chat("hi")
        assert app.usage.day()[settings.model]["calls"] == 1
    finally:
        app.db.close()
