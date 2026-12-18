"""The unlock/open confirmation gate (security.py): edges the other tests left open.

Each test here pins one behaviour that a small wrong change to the code went past unnoticed: the PIN rules, the
default expiry, lockout and failure counts, purging expired requests, the audit trail and what a late yes is told.
"""
from __future__ import annotations

from typing import Any

import pytest

from basil import security
from basil.security import ConfirmationError, ConfirmationManager, hash_pin, verify_pin


class FakeTime:
    def __init__(self, start: float = 1_000_000.0) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t


async def _ran() -> dict[str, Any]:
    return {"ok": True}


def _manager(**kw: Any) -> tuple[ConfirmationManager, FakeTime, list[dict[str, Any]]]:
    clock = FakeTime()
    m = ConfirmationManager(time_fn=clock, **kw)
    events: list[dict[str, Any]] = []
    m.on_audit = events.append
    return m, clock, events


# ------------------------------------------------------------------ PINs
def test_pin_length_and_digits_rules() -> None:
    for bad in ("", "123", "1234567890123", "abcd", "12a4"):
        with pytest.raises(ValueError):
            hash_pin(bad, iterations=1000)
    for good in ("1234", "123456789012"):
        assert verify_pin(good, hash_pin(good, iterations=1000))


def test_pin_hash_uses_the_documented_strength_and_salt_size() -> None:
    algo, iterations, salt_hex, digest_hex = hash_pin("2468").split("$")
    assert algo == "pbkdf2_sha256" and iterations == "200000"
    assert len(bytes.fromhex(salt_hex)) == 16 and len(bytes.fromhex(digest_hex)) == 32


def test_a_hash_with_another_algorithm_name_is_never_accepted() -> None:
    encoded = hash_pin("2468", iterations=1000)
    forged = "md5$" + encoded.split("$", 1)[1]
    assert not verify_pin("2468", forged)


# ------------------------------------------------------------------ defaults: expiry, failures, lockout
async def test_default_expiry_is_two_minutes_and_exactly_two_minutes_is_still_pending() -> None:
    m, clock, _ = _manager()
    a = m.request("unlock", "front door", {}, _ran, turn_id=1)
    clock.t += 120
    assert [p.id for p in m.list_pending()] == [a.id]
    clock.t += 0.5
    assert m.list_pending() == []


async def test_an_expired_request_cannot_be_confirmed() -> None:
    m, clock, events = _manager()
    a = m.request("unlock", "front door", {}, _ran, turn_id=1)
    clock.t += 121
    with pytest.raises(ConfirmationError, match="expired"):
        await m.confirm(a.id, source="chat", turn_id=2, words="yes")
    assert [e["event"] for e in events] == ["requested", "expired", "refused"]


async def test_a_new_request_clears_expired_ones_first() -> None:
    m, clock, events = _manager()
    a = m.request("unlock", "front door", {}, _ran, turn_id=1)
    clock.t += 121
    m.request("open_garage", "garage", {}, _ran, turn_id=2)
    assert [(e["event"], e["id"]) for e in events[:2]] == [("requested", a.id), ("expired", a.id)]


async def test_request_ids_are_six_hex_characters() -> None:
    m, _, _ = _manager()
    a = m.request("unlock", "front door", {}, _ran)
    assert len(a.id) == 6 and int(a.id, 16) >= 0


async def test_default_turn_is_zero_so_the_next_turn_may_confirm() -> None:
    m, _, _ = _manager()
    a = m.request("unlock", "front door", {}, _ran)
    assert await m.confirm(a.id, source="chat", turn_id=1, words="yes") == {"ok": True}


async def test_five_wrong_pins_lock_for_five_minutes_by_default() -> None:
    m, clock, _ = _manager(pin_hash=hash_pin("2468", iterations=1000))
    a = m.request("unlock", "front door", {}, _ran)
    for _ in range(4):
        with pytest.raises(ConfirmationError, match="not right"):
            await m.confirm(a.id, pin="0000", source="chat")
    with pytest.raises(ConfirmationError, match="not right"):
        await m.confirm(a.id, pin="0000", source="chat")  # the fifth starts the lockout
    with pytest.raises(ConfirmationError, match="locked"):
        await m.confirm(a.id, pin="2468", source="chat")
    clock.t += 299  # a fresh request just before the five minutes are up: still locked
    b = m.request("unlock", "front door", {}, _ran)
    with pytest.raises(ConfirmationError, match="locked"):
        await m.confirm(b.id, pin="2468", source="chat")
    clock.t += 1  # five minutes after the lockout began
    c = m.request("unlock", "front door", {}, _ran)
    assert await m.confirm(c.id, pin="2468", source="chat") == {"ok": True}


async def test_lockout_ends_at_exactly_its_time() -> None:
    m, clock, _ = _manager(pin_hash=hash_pin("2468", iterations=1000), max_failures=1, lockout_s=60, ttl_s=1000)
    a = m.request("unlock", "front door", {}, _ran)
    with pytest.raises(ConfirmationError, match="not right"):
        await m.confirm(a.id, pin="0000", source="chat")
    clock.t += 60
    assert await m.confirm(a.id, pin="2468", source="chat") == {"ok": True}


async def test_after_a_lockout_it_takes_the_full_count_again() -> None:
    m, clock, _ = _manager(pin_hash=hash_pin("2468", iterations=1000), max_failures=3, lockout_s=10, ttl_s=1000)
    a = m.request("unlock", "front door", {}, _ran)
    for _ in range(3):
        with pytest.raises(ConfirmationError, match="not right"):
            await m.confirm(a.id, pin="0000", source="chat")
    clock.t += 11
    for _ in range(2):
        with pytest.raises(ConfirmationError, match="not right"):
            await m.confirm(a.id, pin="0000", source="chat")
    assert await m.confirm(a.id, pin="2468", source="chat") == {"ok": True}  # two misses: not locked


async def test_a_right_pin_resets_the_count() -> None:
    m, _, _ = _manager(pin_hash=hash_pin("2468", iterations=1000), max_failures=3, ttl_s=1000)
    a = m.request("unlock", "front door", {}, _ran)
    for _ in range(2):
        with pytest.raises(ConfirmationError):
            await m.confirm(a.id, pin="0000", source="chat")
    await m.confirm(a.id, pin="2468", source="chat")
    b = m.request("unlock", "front door", {}, _ran)
    for _ in range(2):
        with pytest.raises(ConfirmationError, match="not right"):
            await m.confirm(b.id, pin="0000", source="chat")
    assert await m.confirm(b.id, pin="2468", source="chat") == {"ok": True}


# ------------------------------------------------------------------ audit trail and change callbacks
async def test_refusals_for_a_late_yes_and_a_yes_for_something_else_are_audited() -> None:
    m, _, events = _manager()
    a = m.request("unlock", "front door", {}, _ran, turn_id=1)
    with pytest.raises(ConfirmationError, match="something else"):
        await m.confirm(a.id, source="chat", turn_id=2, words="yes, open the garage")
    await m.confirm(a.id, source="chat", turn_id=2, words="yes")
    with pytest.raises(ConfirmationError, match="already confirmed"):
        await m.confirm(a.id, source="chat", turn_id=3, words="yes")
    reasons = [(e["event"], e["reason"]) for e in events if e["event"] != "requested"]
    assert reasons == [("refused", "the yes named something else"), ("confirmed", "yes"),
                       ("refused", "already confirmed")]


async def test_confirming_tells_the_listeners() -> None:
    m, _, _ = _manager()
    calls: list[int] = []
    m.on_change = lambda: calls.append(1)
    a = m.request("unlock", "front door", {}, _ran, turn_id=1)
    await m.confirm(a.id, source="chat", turn_id=2, words="yes")
    assert len(calls) == 2  # the request and the confirmation


# ------------------------------------------------------------------ what a late yes is told
async def test_a_late_yes_hears_how_it_was_confirmed_and_what_came_of_it() -> None:
    m, _, _ = _manager()

    async def with_summary() -> dict[str, Any]:
        return {"summary": "Front door unlocked."}

    a = m.request("unlock", "front door", {}, with_summary, turn_id=1)
    await m.confirm(a.id, source="hud_button")
    with pytest.raises(ConfirmationError) as tapped:
        await m.confirm(a.id, source="chat", turn_id=5, words="yes")
    assert "by a tap in the HUD. Front door unlocked." in str(tapped.value)
    b = m.request("unlock", "front door", {}, _ran, turn_id=1)
    await m.confirm(b.id, source="chat", turn_id=2, words="yes")
    with pytest.raises(ConfirmationError) as spoken:
        await m.confirm(b.id, source="chat", turn_id=3, words="yes")
    assert "by an earlier yes." in str(spoken.value)


async def test_the_last_twenty_confirmed_ids_are_remembered() -> None:
    m, _, _ = _manager()
    ids = []
    for _ in range(21):
        a = m.request("unlock", "front door", {}, _ran, turn_id=1)
        await m.confirm(a.id, source="chat", turn_id=2, words="yes")
        ids.append(a.id)
    with pytest.raises(ConfirmationError, match="may have expired"):
        await m.confirm(ids[0], source="chat", turn_id=3, words="yes")  # the oldest is forgotten
    with pytest.raises(ConfirmationError, match="already confirmed"):
        await m.confirm(ids[1], source="chat", turn_id=3, words="yes")


def test_module_defaults_are_the_documented_ones() -> None:
    assert security.DEFAULT_ITERATIONS == 200_000
