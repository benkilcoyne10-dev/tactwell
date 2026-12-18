"""Long-term memory (memory/store.py): edges the other tests left open.

How a light setting is logged, keyed memories and guesses the user said no to, rows with the same words,
update/forget/recall/episodes, and learning routines from repeated actions.
"""
from __future__ import annotations

from datetime import datetime

import numpy as np
import pytest

from basil.memory.embeddings import cosine
from basil.memory.store import MemoryStore, _from_blob, _to_blob, light_action

T0 = 1_800_000_000.0


class FakeTime:
    def __init__(self) -> None:
        self.t = T0

    def __call__(self) -> float:
        self.t += 1
        return self.t


@pytest.fixture
def store(db):  # type: ignore[no-untyped-def]
    return MemoryStore(db, time_fn=FakeTime())


def test_light_action_words() -> None:
    assert light_action(False) == "off"
    assert light_action(True, 0) == "off"
    assert light_action(True, 20) == "on 20%"
    assert light_action(True, 99.6) == "on 100%"
    assert light_action(True, 100) == "on"
    assert light_action(True, 1) == "on 1%"
    assert light_action(True) == "on"
    assert light_action(None, "50") == "on"
    assert light_action(True, 101) == "on"


def test_vectors_round_trip_and_an_empty_blob_is_zeros() -> None:
    vec = np.array([0.5, -1.0, 2.0], dtype=np.float32)
    assert np.array_equal(_from_blob(_to_blob(vec), 3), vec)
    zeros = _from_blob(b"", 4)
    assert zeros.shape == (4,) and not zeros.any()
    assert not _from_blob(None, 2).any()


def test_a_keyed_memory_is_updated_in_place(store) -> None:  # type: ignore[no-untyped-def]
    first = store.remember("the porch light goes off at 11", key="porch")
    again = store.remember("the porch light goes off at midnight", key="porch")
    assert again == first
    row = store.get(first)
    assert row["content"] == "the porch light goes off at midnight" and row["status"] == "active"
    assert len(store.list()) == 1


def test_a_rejected_keyed_guess_stays_rejected_until_it_changes(store) -> None:  # type: ignore[no-untyped-def]
    mid = store.remember("guess: likes the hall lamp dim", key="lamp", provenance="inferred")
    assert store.get(mid)["status"] == "proposed"
    store.set_status(mid, "rejected")
    assert store.remember("guess: likes the hall lamp dim", key="lamp", provenance="inferred",
                          evidence="seen again") == mid
    assert store.get(mid)["status"] == "rejected" and store.get(mid)["evidence"] == ""  # left exactly as it was
    store.remember("guess: likes the hall lamp bright", key="lamp", provenance="inferred")
    assert store.get(mid)["status"] == "proposed"
    assert store.get(mid)["provenance"] == "inferred"
    store.remember("likes the hall lamp bright", key="lamp")  # stated: active and stated
    row = store.get(mid)
    assert (row["status"], row["provenance"]) == ("active", "stated")


def test_a_keyed_guess_never_demotes_an_active_memory(store) -> None:  # type: ignore[no-untyped-def]
    mid = store.remember("the study is for reading", key="study")
    store.remember("the study is for gaming", key="study", provenance="inferred")
    row = store.get(mid)
    assert (row["content"], row["status"], row["provenance"]) == ("the study is for gaming", "active", "stated")


def test_the_closeness_limit_is_inclusive_and_only_for_guesses(store) -> None:  # type: ignore[no-untyped-def]
    old = "Routine: around 07:00, kitchen light is usually set to on"
    new = "Routine: around 07:00, kitchen light is usually set to bright"
    mid = store.remember(old, kind="routine", provenance="inferred")
    store.set_status(mid, "rejected")
    exact = cosine(store.embedder.embed(new), _from_blob(_to_blob(store.embedder.embed(old)), store.embedder.dim))
    assert store.remember(new, kind="routine", provenance="inferred", dedupe_threshold=exact) == mid
    stated = store.remember(new, kind="routine", dedupe_threshold=-2.0)
    assert stated != mid and store.get(stated)["status"] == "active"
    active = store.remember("the den fan is loud", kind="note")
    fresh = store.remember("guess: the den fan is off at night", kind="note", provenance="inferred",
                           dedupe_threshold=-2.0)
    assert fresh != active and store.get(fresh)["status"] == "proposed"


def test_a_guess_close_to_a_rejected_one_is_not_asked_again(store) -> None:  # type: ignore[no-untyped-def]
    mid = store.remember("Routine: around 07:00, kitchen light is usually set to on", kind="routine",
                         provenance="inferred")
    store.set_status(mid, "rejected")
    again = store.remember("Routine: around 07:00, kitchen light is usually set to on.", kind="routine",
                           provenance="inferred")
    assert again == mid and store.get(mid)["status"] == "rejected"
    other = store.remember("Routine: around 07:00, kitchen light is usually set to on", kind="routine",
                           provenance="inferred", dedupe_threshold=1.01)
    assert other == mid  # same words: the same row, still the guess he said no to
    assert store.get(mid)["status"] == "rejected"


def test_the_same_words_merge_and_a_stated_one_wins(store) -> None:  # type: ignore[no-untyped-def]
    mid = store.remember("Garage closes at ten", provenance="inferred", importance=0.2)
    assert store.get(mid)["status"] == "proposed"
    again = store.remember("garage closes at ten!", importance=0.9)
    assert again == mid
    row = store.get(mid)
    assert (row["provenance"], row["status"], row["content"]) == ("stated", "active", "garage closes at ten!")
    assert row["importance"] == 0.9
    store.remember("Garage closes at ten", provenance="inferred", importance=0.1)
    row = store.get(mid)
    assert (row["provenance"], row["status"], row["importance"]) == ("stated", "active", 0.9)


def test_rows_never_carry_the_embedding_and_tags_are_a_list(store) -> None:  # type: ignore[no-untyped-def]
    mid = store.remember("the den is cold", tags=["Den", " cold ", ""])
    row = store.get(mid)
    assert "embedding" not in row and row["tags"] == ["cold", "den"]
    assert all("embedding" not in r for r in store.list())


def test_list_keeps_two_hundred_by_default(store) -> None:  # type: ignore[no-untyped-def]
    for i in range(201):
        store.db.execute("INSERT INTO memories(kind, content, tags, importance, source, created_at, updated_at, "
                         "provenance, status) VALUES('note', ?, '', 0.5, 'user', ?, ?, 'stated', 'active')",
                         (f"note {i}", T0 + i, T0 + i))
    assert len(store.list()) == 200


def test_set_status_and_confirm_return_the_row(store) -> None:  # type: ignore[no-untyped-def]
    mid = store.remember("guess: reads at night", provenance="inferred")
    assert store.set_status(mid, "rejected")["status"] == "rejected"
    confirmed = store.confirm(mid)
    assert (confirmed["status"], confirmed["provenance"]) == ("active", "stated")


def test_update_changes_only_what_is_given(store) -> None:  # type: ignore[no-untyped-def]
    mid = store.remember("the den is cold", tags=["den"], importance=0.4, kind="fact")
    with pytest.raises(KeyError):
        store.update(9999, content="x")
    row = store.update(mid, importance=0.8)
    assert (row["content"], row["tags"], row["importance"], row["kind"]) == ("the den is cold", ["den"], 0.8, "fact")
    row = store.update(mid, content="  the den is warm now ", tags=["Den", "warm"], kind="note")
    assert (row["content"], row["tags"], row["importance"], row["kind"]) == \
        ("the den is warm now", ["den", "warm"], 0.8, "note")
    with pytest.raises(ValueError):
        store.update(mid, kind="gossip")
    assert store.recall("den warm", k=1)[0]["id"] == mid  # the embedding followed the new words


def test_forget_says_whether_anything_went(store) -> None:  # type: ignore[no-untyped-def]
    mid = store.remember("the den is cold")
    assert store.forget(mid) is True
    assert store.forget(mid) is False


def test_recall_defaults_proposed_overlap_and_order(store) -> None:  # type: ignore[no-untyped-def]
    for i in range(7):
        store.remember(f"the attic fan number {i} hums", importance=0.1 * i)
    hits = store.recall("attic fan hums")
    assert len(hits) == 5
    scores = [h["score"] for h in hits]
    assert scores == sorted(scores, reverse=True)
    guess = store.remember("guess: the cellar door squeaks", provenance="inferred")
    assert all(h["id"] != guess for h in store.recall("cellar door squeaks"))
    assert store.recall("cellar door squeaks", include_proposed=True)[0]["id"] == guess
    # every word of the question is in the memory: found even when the vectors say no
    exact = store.recall("cellar door squeaks", include_proposed=True, min_score=2.0)
    assert [h["id"] for h in exact] == [guess]
    assert store.recall("", min_score=2.0) == []
    assert store.recall("cellar xylophone", include_proposed=True, min_score=2.0) == []  # half the words: no


def test_the_score_limit_is_inclusive(store) -> None:  # type: ignore[no-untyped-def]
    mid = store.remember("the attic fan hums at night")
    query = "attic noises loud"  # one word in three: the words alone don't find it
    row = store.db.one("SELECT embedding FROM memories WHERE id=?", (mid,))
    sim = cosine(store.embedder.embed(query), _from_blob(row["embedding"], store.embedder.dim))
    assert [h["id"] for h in store.recall(query, min_score=sim)] == [mid]


def test_stats_count_by_kind(store) -> None:  # type: ignore[no-untyped-def]
    store.remember("a fact here")
    store.remember("a note here", kind="note")
    store.remember("another note", kind="note")
    assert store.stats() == {"fact": 1, "note": 2}


def test_episodes_are_trimmed_kept_per_session_and_in_order(store) -> None:  # type: ignore[no-untyped-def]
    store.log_episode("a", "user", "x" * 20001)
    store.log_episode("b", "assistant", "hello", meta={"room": "den"})
    store.log_episode("a", "assistant", "bye")
    everything = store.recent_episodes()
    assert [e["content"][:5] for e in everything] == ["xxxxx", "hello", "bye"]
    assert len(everything[0]["content"]) == 20000 and everything[0]["meta"] == {}
    assert everything[1]["meta"] == {"room": "den"}
    assert [e["content"] for e in store.recent_episodes(session="a")][1] == "bye"
    assert len(store.recent_episodes(session="a")) == 2


def _at(day: int, hour: int, minute: int) -> float:
    return datetime(2026, 11, 2 + day, hour, minute).timestamp()  # local wall time, as learn_routines reads it


def test_routines_need_three_days_in_one_window(store) -> None:  # type: ignore[no-untyped-def]
    store._time = lambda: _at(10, 12, 0)
    for d in range(3):
        store.log_action("kitchen light", "on", ts=_at(d, 7, 5 + d))
    store.log_action("porch light", "off", ts=_at(0, 22, 0))
    store.log_action("porch light", "off", ts=_at(1, 22, 0))
    store.log_action("hall lamp", "on", ts=_at(0, 6, 0))
    store.log_action("hall lamp", "on", ts=_at(0, 6, 1))
    store.log_action("hall lamp", "on", ts=_at(0, 6, 2))  # three times, one day: not a routine
    found = store.learn_routines()
    assert [(f["device"], f["action"], f["time"], f["days"]) for f in found] == [("kitchen light", "on", "07:06", 3)]
    assert found[0]["status"] == "proposed"


def test_routines_look_back_exactly_three_weeks(store) -> None:  # type: ignore[no-untyped-def]
    now = _at(25, 8, 0)
    store._time = lambda: now
    store.log_action("fan", "on", ts=_at(20, 7, 59))
    store.log_action("fan", "on", ts=_at(21, 7, 59))
    store.log_action("fan", "on", ts=now - 21 * 86400 - 10)  # ten seconds too old
    assert store.learn_routines() == []
    store.log_action("fan", "on", ts=_at(22, 7, 59))
    assert [f["days"] for f in store.learn_routines()] == [3]


def test_routine_buckets_are_half_hours(store) -> None:  # type: ignore[no-untyped-def]
    store._time = lambda: _at(10, 12, 0)
    store.log_action("blinds", "up", ts=_at(0, 8, 29))
    store.log_action("blinds", "up", ts=_at(1, 8, 29))
    store.log_action("blinds", "up", ts=_at(2, 8, 30))  # the next half hour
    assert store.learn_routines() == []
    store.log_action("radio", "on", ts=_at(0, 9, 0))
    store.log_action("radio", "on", ts=_at(1, 9, 29))
    store.log_action("radio", "on", ts=_at(2, 9, 14))
    assert [f["time"] for f in store.learn_routines()] == ["09:14"]


def test_forgotten_and_rejected_routines_are_not_raised_again(store) -> None:  # type: ignore[no-untyped-def]
    store._time = lambda: _at(10, 12, 0)
    for d in range(3):
        store.log_action("kettle", "on", ts=_at(d, 6, 40))
        store.log_action("heater", "on", ts=_at(d, 5, 10))
    store.forgotten_check = lambda text: "kettle" in text
    found = store.learn_routines()
    assert [f["device"] for f in found] == ["heater"]
    store.set_status(found[0]["id"], "rejected")
    assert store.learn_routines() == []


def test_log_action_uses_the_given_time_or_now(store) -> None:  # type: ignore[no-untyped-def]
    store._time = lambda: 1234.0
    store.log_action("lamp", "on", ts=99.0)
    store.log_action("lamp", "off")
    rows = store.db.query("SELECT ts, device, action, source FROM actions ORDER BY id")
    assert [(r["ts"], r["action"], r["source"]) for r in rows] == [(99.0, "on", "user"), (1234.0, "off", "user")]


def test_start_of_day_is_not_special(store) -> None:  # type: ignore[no-untyped-def]
    # minute of the day is hour * 60 + minute: 00:59 on three days is one routine at 00:59
    store._time = lambda: _at(10, 12, 0)
    for d in range(3):
        store.log_action("night light", "on", ts=_at(d, 0, 59))
    assert [f["time"] for f in store.learn_routines()] == ["00:59"]
