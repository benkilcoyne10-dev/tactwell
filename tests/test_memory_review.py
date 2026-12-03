"""The weekly "is this still true?" (15-memory-review): the most-used facts that haven't been checked in a month,
a few a week, answered yes, not anymore, or in the user's own words. Nothing is deleted."""
from __future__ import annotations

from basil.memory.learning import REVIEW_PER_WEEK, LearningMemory
from basil.memory.store import MemoryStore

DAY = 86400
FACTS = ["My gym is in the garage", "I lift on Mondays", "Coffee is black", "The truck takes diesel",
         "Practice starts in March", "Mom likes calls on Sunday", "The dentist is in Springfield"]


def setup(db):
    clock = [1_000_000.0]
    store = MemoryStore(db, time_fn=lambda: clock[0])
    return LearningMemory(store), store, clock


async def test_only_old_facts_come_up_most_used_first(db):
    learning, store, clock = setup(db)
    old = [store.remember(text) for text in FACTS[:2]]
    store.remember("never read the weather", kind="rule")
    store.remember("You tend to train late", provenance="inferred")
    store.remember("Mondays are long", tags=["insight"])
    assert learning.review_queue() == []  # nothing is a month old yet
    learning.context_block("I lift on Mondays", k=1)
    clock[0] += 31 * DAY
    store.remember("Brand new fact about the porch")
    assert [m["id"] for m in learning.review_queue()] == [old[1], old[0]]


async def test_answers_leave_the_queue_and_a_week_takes_only_a_few(db):
    learning, store, clock = setup(db)
    for text in FACTS:
        store.remember(text)
    clock[0] += 31 * DAY
    first = learning.review_queue()
    assert len(first) == REVIEW_PER_WEEK
    yes, no, fix = (m["id"] for m in first[:3])
    await learning.answer_proposal(yes, "yes")
    await learning.answer_proposal(no, "no")
    await learning.answer_proposal(fix, "", "The old shed is where the mower lives")
    assert store.get(no)["status"] == "rejected"  # set aside, not deleted
    left = [m["id"] for m in learning.review_queue()]
    assert len(left) == REVIEW_PER_WEEK - 3 and not {yes, no, fix} & set(left)
    clock[0] += 8 * DAY
    assert len(learning.review_queue()) == 4  # a new week: the four never answered


async def test_answering_a_new_guess_does_not_use_up_the_week(db):
    learning, store, clock = setup(db)
    for text in FACTS:
        store.remember(text)
    clock[0] += 31 * DAY
    guess = store.remember("You prefer the sauna after lifting", provenance="inferred")
    await learning.answer_proposal(guess, "yes")
    assert len(learning.review_queue()) == REVIEW_PER_WEEK
