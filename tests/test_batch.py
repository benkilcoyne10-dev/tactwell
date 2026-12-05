"""Nightly work through the Message Batches API: half price, 1-hour cache, resume after a restart, and the
live call whenever the batch doesn't come back. A fake batches API; nothing reaches Anthropic."""
from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

from basil.brain.batch import PENDING_PREFIX, BatchPending, run_batched, with_hour_cache
from basil.usage import UsageLedger, cost

MSG = {"content": [{"type": "text", "text": "Quiet Tuesday."}], "stop_reason": "end_turn",
       "usage": {"input_tokens": 1000, "output_tokens": 100}}


class FakeBatches:
    def __init__(self, polls_until_done: int = 1, outcome: str = "succeeded", fail_create: bool = False) -> None:
        self.created: list[Any] = []
        self.polls = 0
        self.until = polls_until_done
        self.outcome = outcome
        self.fail_create = fail_create
        self.cancelled: list[str] = []

    async def create(self, requests):  # type: ignore[no-untyped-def]
        if self.fail_create:
            raise RuntimeError("batches not enabled for this key")
        self.created.append(list(requests))
        return SimpleNamespace(id=f"msgbatch_{len(self.created)}", processing_status="in_progress")

    async def retrieve(self, batch_id):  # type: ignore[no-untyped-def]
        self.polls += 1
        return SimpleNamespace(id=batch_id, processing_status="ended" if self.polls >= self.until else "in_progress")

    async def cancel(self, batch_id):  # type: ignore[no-untyped-def]
        self.cancelled.append(batch_id)

    async def results(self, batch_id):  # type: ignore[no-untyped-def]
        outcome = self.outcome

        async def gen():  # type: ignore[no-untyped-def]
            if outcome == "succeeded":
                yield SimpleNamespace(custom_id="x", result=SimpleNamespace(type="succeeded", message=MSG))
            else:
                yield SimpleNamespace(custom_id="x", result=SimpleNamespace(type=outcome))
        return gen()


def client_with(batches: FakeBatches) -> Any:
    return SimpleNamespace(messages=SimpleNamespace(batches=batches))


async def no_sleep(_s: float) -> None:
    return None


PARAMS = {"model": "claude-opus-5-5", "max_tokens": 400, "system": "Write the diary.",
          "messages": [{"role": "user", "content": "<day>{}</day>"}]}


def test_system_prompt_gets_a_one_hour_cache_breakpoint():
    out = with_hour_cache(PARAMS)
    assert out["system"] == [{"type": "text", "text": "Write the diary.",
                              "cache_control": {"type": "ephemeral", "ttl": "1h"}}]
    assert PARAMS["system"] == "Write the diary."  # the caller's request is untouched
    blocks = with_hour_cache({**PARAMS, "system": [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]})
    assert "cache_control" not in blocks["system"][0] and blocks["system"][1]["cache_control"]["ttl"] == "1h"


async def test_submits_polls_and_returns_the_message(db) -> None:  # type: ignore[no-untyped-def]
    fake = FakeBatches(polls_until_done=3)
    msg = await run_batched(client_with(fake), PARAMS, "rewind-2026-11-27", db, sleep=no_sleep)
    assert msg == MSG and fake.polls == 3
    req = fake.created[0][0]
    assert req["custom_id"] == "rewind-2026-11-27" and req["params"]["system"][0]["cache_control"]["ttl"] == "1h"
    assert not db.get_setting(PENDING_PREFIX + "rewind-2026-11-27")  # cleared once collected


async def test_a_restart_resumes_the_same_batch_instead_of_paying_twice(db) -> None:  # type: ignore[no-untyped-def]
    db.set_setting(PENDING_PREFIX + "review-2026-11-23", json.dumps({"id": "msgbatch_old", "at": 1000.0}))
    fake = FakeBatches()
    msg = await run_batched(client_with(fake), PARAMS, "review-2026-11-23", db, sleep=no_sleep, time_fn=lambda: 2000.0)
    assert msg == MSG and fake.created == []


async def test_a_day_old_pending_batch_is_not_reused(db) -> None:  # type: ignore[no-untyped-def]
    db.set_setting(PENDING_PREFIX + "k", json.dumps({"id": "msgbatch_old", "at": 0.0}))
    fake = FakeBatches()
    await run_batched(client_with(fake), PARAMS, "k", db, sleep=no_sleep, time_fn=lambda: 2 * 86400.0)
    assert len(fake.created) == 1


async def test_too_slow_cancels_and_makes_no_live_call_yet(db) -> None:  # type: ignore[no-untyped-def]
    fake = FakeBatches(polls_until_done=10_000)
    clock = [0.0]

    async def tick(s: float) -> None:
        clock[0] += s

    with pytest.raises(BatchPending):
        await run_batched(client_with(fake), PARAMS, "k", db, sleep=tick, time_fn=lambda: clock[0], timeout_s=600)
    assert fake.cancelled == ["msgbatch_1"] and "msgbatch_1" in db.get_setting(PENDING_PREFIX + "k")


async def test_errors_and_no_batch_access_fall_back(db) -> None:  # type: ignore[no-untyped-def]
    assert await run_batched(client_with(FakeBatches(outcome="errored")), PARAMS, "k", db, sleep=no_sleep) is None
    assert await run_batched(client_with(FakeBatches(fail_create=True)), PARAMS, "k", db, sleep=no_sleep) is None
    assert await run_batched(SimpleNamespace(), PARAMS, "k", db, sleep=no_sleep) is None


def test_batched_calls_cost_half_in_the_ledger(db) -> None:  # type: ignore[no-untyped-def]
    ledger = UsageLedger(db)
    live = ledger.record("claude-opus-5-5", MSG["usage"], "rewind")
    batched = ledger.record("claude-opus-5-5", MSG["usage"], "rewind", batch=True)
    assert batched == live / 2
    assert set(ledger.day()) == {"claude-opus-5-5", "claude-opus-5-5 (batch)"}
    assert cost("claude-opus-5-5 (batch)", {"input": 1_000_000}) == 2.0  # $4/M input at half


async def test_nightly_rewind_uses_the_batch_and_manual_does_not(db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.rewind import Rewind

    fake = FakeBatches()
    live_calls: list[Any] = []

    async def create(**kw):  # type: ignore[no-untyped-def]
        live_calls.append(kw)
        return SimpleNamespace(content=[SimpleNamespace(text="Live entry.")], usage=None, model="claude-opus-5-5")

    client = SimpleNamespace(messages=SimpleNamespace(batches=fake, create=create))
    brain = SimpleNamespace(client=client, available=True, settings=SimpleNamespace(model="claude-opus-5-5"),
                            ledger=UsageLedger(db))
    r = Rewind(db, clock, None, None, None, brain)
    facts = {"date": "2026-11-27", "weekday": "Friday", "steps_done": ["x"]}
    assert await r._write(facts, batched=True) == "Quiet Tuesday." and live_calls == []
    assert await r._write(facts) == "Live entry." and len(fake.created) == 1


async def test_scheduled_review_goes_through_the_batch(db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.review import WeeklyReview

    review_json = {"headline": "Three steps done.", "wins": ["a"], "slipped": [], "moves": [], "note_to_self": ""}
    fake = FakeBatches()

    async def results(batch_id):  # type: ignore[no-untyped-def]
        async def gen():  # type: ignore[no-untyped-def]
            yield SimpleNamespace(result=SimpleNamespace(type="succeeded", message={
                "content": [{"type": "text", "text": json.dumps(review_json)}], "usage": None}))
        return gen()

    fake.results = results  # type: ignore[method-assign]

    class NoStream:
        def stream(self, **kw):  # type: ignore[no-untyped-def]
            raise AssertionError("the scheduled review shouldn't make a live call when the batch works")

    client = SimpleNamespace(messages=SimpleNamespace(batches=fake), beta=SimpleNamespace(messages=NoStream()))
    brain = SimpleNamespace(client=client, available=True, settings=SimpleNamespace(model="claude-opus-5-5"),
                            ledger=None)
    wr = WeeklyReview(db, None, clock, brain=brain)
    out = await wr.run("scheduled")
    assert out["headline"] == "Three steps done." and len(fake.created) == 1

class Flaky(FakeBatches):
    """Status checks and the results read fail a few times first, as after a sleeping laptop."""

    def __init__(self, error: Exception, times: int = 3) -> None:
        super().__init__()
        self.error, self.left, self.result_fails = error, times, 1

    async def retrieve(self, batch_id):  # type: ignore[no-untyped-def]
        if self.left:
            self.left -= 1
            raise self.error
        return await super().retrieve(batch_id)

    async def results(self, batch_id):  # type: ignore[no-untyped-def]
        if self.result_fails:
            self.result_fails -= 1
            raise self.error
        return await super().results(batch_id)


async def test_a_passing_error_keeps_the_paid_batch(db) -> None:  # type: ignore[no-untyped-def]
    fake = Flaky(ConnectionError("asleep"))
    assert await run_batched(client_with(fake), PARAMS, "k", db, sleep=no_sleep) == MSG
    assert len(fake.created) == 1 and fake.cancelled == []


async def test_a_batch_that_is_gone_falls_back_at_once(db) -> None:  # type: ignore[no-untyped-def]
    gone = RuntimeError("not found")
    gone.status_code = 404  # type: ignore[attr-defined]
    fake = Flaky(gone)
    assert await run_batched(client_with(fake), PARAMS, "k", db, sleep=no_sleep) is None
    assert fake.left == 2 and not db.get_setting(PENDING_PREFIX + "k")


async def test_a_batch_that_cannot_be_cancelled_is_kept_for_next_time(db) -> None:  # type: ignore[no-untyped-def]
    fake = FakeBatches(polls_until_done=10_000)
    clock = [0.0]

    async def tick(s: float) -> None:
        clock[0] += s

    async def cancel(batch_id):  # type: ignore[no-untyped-def]
        raise ConnectionError("offline")

    fake.cancel = cancel  # type: ignore[method-assign]
    with pytest.raises(BatchPending):
        await run_batched(client_with(fake), PARAMS, "k", db, sleep=tick, time_fn=lambda: clock[0], timeout_s=600)
    assert "msgbatch_1" in db.get_setting(PENDING_PREFIX + "k")


async def test_the_nightly_diary_respects_the_spend_cap(db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.rewind import Rewind

    fake = FakeBatches()
    brain = SimpleNamespace(client=client_with(fake), available=True,
                            settings=SimpleNamespace(model="claude-opus-5-5"), ledger=None,
                            over_budget=lambda: True)
    r = Rewind(db, clock, None, None, None, brain)
    facts = {"date": "2026-11-27", "weekday": "Friday", "steps_done": ["x"]}
    assert await r._write(facts, batched=True) == r.plain(facts) and fake.created == []


async def test_a_restart_during_the_wait_writes_tonights_entry_afterwards(db, clock) -> None:  # type: ignore[no-untyped-def]
    import asyncio

    from basil.cos.rewind import Rewind

    r = Rewind(db, clock, None, None, None, None)
    r.write_time = "00:00"

    async def cut_off(*a, **k):  # type: ignore[no-untyped-def]
        raise asyncio.CancelledError

    r.diary = cut_off  # type: ignore[method-assign]
    try:
        await r.nightly()
    except asyncio.CancelledError:
        pass
    assert not db.get_setting("rewind.nightly_date")
