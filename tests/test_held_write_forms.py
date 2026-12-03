"""Tools that read in one form and write in another are held in the writing form after outside content."""
from __future__ import annotations

import pytest

from basil.brain import taint

MAIL = ["email_summary"]


@pytest.mark.parametrize("name,write,read", [
    ("focus", {}, {"action": "status"}),
    ("launch_list", {"action": "remove", "name": "Jake"}, {"action": "list"}),
    ("coaching_trials", {"action": "close", "name": "Jake"}, {"action": "list"}),
    ("thermostat_check", {"terminals": ["R"], "save": True}, {"terminals": ["R"]}),
    ("price_watch", {"bar_usd": 9000}, {"check_now": True}),
])
def test_only_the_read_form_is_free(name: str, write: dict, read: dict) -> None:
    assert taint.should_hold(name, None, MAIL, "what's in my email?", "chat", write)
    assert not taint.should_hold(name, None, MAIL, "what's in my email?", "chat", read)
    assert not taint.should_hold(name, None, [], "what's in my email?", "chat", write)


def test_owners_own_words_still_work() -> None:
    assert not taint.should_hold("price_watch", None, MAIL, "set the bar to 2200", "chat", {"bar_usd": 2200})
    assert not taint.should_hold("focus", None, MAIL, "focus for an hour", "voice", {})
    assert taint.should_hold("staff_answer", None, MAIL, "any email?", "chat", {"work_id": 1, "answer": "in"})
    assert not taint.should_hold("staff_answer", None, MAIL, "I'm in", "voice", {"work_id": 1, "answer": "in"})
