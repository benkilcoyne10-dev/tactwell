"""1-hour prompt cache, per-reply cost, and the optional daily budget cap."""
from __future__ import annotations

from basil.usage import cost
from tests.conftest import text_message


def test_one_hour_cache_writes_bill_at_twice_input():
    assert abs(cost("claude-fable-5-2", {"cache_write_1h": 1_000_000}) - 16.0) < 1e-9
    assert abs(cost("claude-fable-5-2", {"cache_write": 1_000_000}) - 10.0) < 1e-9


def test_ledger_splits_one_hour_writes(db):
    from basil.usage import UsageLedger

    ledger = UsageLedger(db)
    spent = ledger.record("claude-fable-5-2", {"input_tokens": 10, "output_tokens": 10,
                                               "cache_creation_input_tokens": 1000,
                                               "cache_creation": {"ephemeral_1h_input_tokens": 800}})
    row = ledger.day()["claude-fable-5-2"]
    assert row["cache_write_1h"] == 800 and row["cache_write"] == 200 and spent > 0


async def test_system_prompt_uses_the_configured_ttl_and_reply_carries_cost(settings, fake_client):
    from basil.app import BasilApp

    fake_client.script = [text_message("Hi.")]
    app = BasilApp(settings, client=fake_client, background=False)
    try:
        reply = await app.chat("hello")
        assert fake_client.stream_calls[0]["system"][0]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
        assert reply["usage"]["cost_usd"] > 0
    finally:
        app.db.close()


async def test_budget_stops_background_thinking_but_not_the_user(settings, fake_client):
    from basil.app import BasilApp
    from tests.conftest import Recorder

    settings.daily_budget_usd = 0.000001
    fake_client.script = [text_message("First."), text_message("Still here for you.")]
    app = BasilApp(settings, client=fake_client, background=False)
    rec = Recorder(app.bus, "brain.budget")
    try:
        await app.chat("spend something")  # user turn: always runs, and pushes today past the cap
        assert app.brain.over_budget()
        background = await app.brain.ask("check the house", session="autonomous", source="autonomous")
        assert background.stop_reason == "budget" and background.text == ""
        assert rec.of("brain.budget")
        user = await app.chat("what do you think?")
        assert user["text"] == "Still here for you."
        assert len(fake_client.stream_calls) == 2  # the background turn never reached the API
        report = await app.scout.run(reason="weekly")
        assert report["status"] == "budget"
    finally:
        app.db.close()


def test_a_fresh_install_caps_spend_at_two_dollars() -> None:
    from pathlib import Path

    from basil.config import Settings

    assert Settings.from_env({}, dotenv=None).daily_budget_usd == 2.0
    assert Settings.from_env({"BASIL_DAILY_BUDGET_USD": "0"}, dotenv=None).daily_budget_usd == 0  # still how the cap is removed
    example = (Path(__file__).resolve().parents[1] / ".env.example").read_text(encoding="utf-8")
    assert "BASIL_DAILY_BUDGET_USD=2" in example.splitlines()
