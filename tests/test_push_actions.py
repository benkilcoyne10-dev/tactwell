"""Notification action tokens: single-use, expiring, and only for small inward-facing actions."""
from __future__ import annotations

import pytest

from basil.push_actions import ALLOWED, ActionTokens


class T:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


def test_single_use_and_bound_to_one_action(db) -> None:  # type: ignore[no-untyped-def]
    t = T()
    tokens = ActionTokens(db, t)
    tok = tokens.mint("plan_done", "utilities")
    assert len(tok) >= 20
    assert tokens.use(tok) == {"kind": "plan_done", "ref": "utilities"}
    assert tokens.use(tok) is None  # a second tap does nothing
    assert tokens.use("guess") is None and tokens.use("") is None
    snooze = tokens.mint("reminder_snooze", 12, minutes=60)
    assert tokens.use(snooze) == {"kind": "reminder_snooze", "ref": "12", "minutes": 60}


def test_tokens_expire(db) -> None:  # type: ignore[no-untyped-def]
    t = T()
    tokens = ActionTokens(db, t)
    tok = tokens.mint("loop_close", 3, ttl_s=3600)
    t.now += 3601
    assert tokens.use(tok) is None


def test_only_small_inward_actions_can_be_minted(db) -> None:  # type: ignore[no-untyped-def]
    """Never a door, the garage, the alarm, an email or a payment from a lock-screen button."""
    tokens = ActionTokens(db, T())
    for kind in ("unlock", "open_garage", "disarm", "send_email", "inbox_approve", "pay", "delete"):
        with pytest.raises(ValueError):
            tokens.mint(kind, "x")
    # confirm_cancel only ever cancels a pending unlock/open (keeps the house shut); confirming is never a token
    # liberty_undo reverses one thing Basil did on his own; an undo never unlocks, opens or disarms (test_undo.py)
    assert ALLOWED == {"plan_done", "reminder_done", "reminder_snooze", "loop_close", "confirm_cancel", "liberty_undo"}
    assert not any("confirm" in k and k != "confirm_cancel" for k in ALLOWED)
    assert not any(w in k for k in ALLOWED for w in ("lock", "garage", "alarm", "send", "pay", "delete"))


def test_store_stays_bounded(db) -> None:  # type: ignore[no-untyped-def]
    t = T()
    tokens = ActionTokens(db, t)
    first = tokens.mint("plan_done", "a")
    for i in range(250):
        t.now += 1
        tokens.mint("plan_done", str(i))
    assert tokens.use(first) is None  # oldest dropped past the cap
