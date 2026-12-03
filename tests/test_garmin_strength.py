"""Garmin strength sets into the lift log: parsing the per-set payload, the dedupe key, "unlabeled" sets and the user's
order mapped onto them. The payload mirrors the user's real session (Sat Nov 28, 2026, 1:44 PM, 21 min): 34 sets, 17
active, two of them 0-rep blips, eight Garmin couldn't name."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

import pytest

from basil.cos.lifts import UNLABELED, LiftLog, name_variants
from basil.db import Database
from basil.integrations.garmin_strength import (GarminStrength, clock_text, exercise_name, parse_order, parse_sets,
                                                register_garmin_strength_tools, tally, utc_epoch, weight_lb)

AID = 25229048174
# the active sets in order, each followed by a rest: (Garmin's top guess, reps, weight in grams)
ACTIVE = [("PUSH_UP", 12, 0), ("UNKNOWN", 15, 0), ("PUSH_UP", 12, 0), ("UNKNOWN", 15, 0), ("UNKNOWN", 15, 6812),
          ("PUSH_UP", 14, 0), ("UNKNOWN", 15, 0), ("UNKNOWN", 10, 9062), ("PUSH_UP", 12, 0), ("UNKNOWN", 15, 0),
          ("LATERAL_RAISE", 20, 9062), ("UNKNOWN", 20, 0), ("PUSH_UP", 12, 0), ("UNKNOWN", 5, 0), ("UNKNOWN", 0, 0),
          ("SIT_UP", 20, 0), ("UNKNOWN", 0, 0)]
OWNERS_ORDER = ("push-ups, air squats, push-ups, air squats, prone Y raises, push-ups, air squats, prone Y raises, "
              "push-ups, air squats, prone Y raises, calf raises, push-ups, air squats, crunches")
START = utc_epoch("2026-11-28 19:44:31")  # 1:44:31 PM Central


def payload(active: list[tuple[str, int, int]] = ACTIVE) -> dict[str, Any]:
    sets: list[dict[str, Any]] = []
    for category, reps, grams in active:
        guesses = [{"category": category, "name": None, "probability": 99.6}]
        if category == "PUSH_UP":  # Garmin's tie: the first listed is its pick
            guesses.append({"category": "TRICEPS_EXTENSION", "name": "BENCH_DIP", "probability": 99.6})
        if category == "SIT_UP":
            guesses.append({"category": "CRUNCH", "name": None, "probability": 99.6})
        if category == "UNKNOWN":
            guesses.append({"category": "CURL", "name": None, "probability": 0.0})
        n = len(sets)
        sets.append({"exercises": guesses, "duration": 30.0, "repetitionCount": reps, "weight": float(grams),
                     "setType": "ACTIVE", "startTime": _stamp(START + n * 35), "messageIndex": n})
        sets.append({"exercises": [], "duration": 5.0, "repetitionCount": None, "weight": None, "setType": "REST",
                     "startTime": _stamp(START + n * 35 + 30), "messageIndex": n + 1})
    return {"activityId": AID, "exerciseSets": sets}


def _stamp(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.0")


def activity(**extra: Any) -> dict[str, Any]:
    act = {"activityId": AID, "activityName": "Strength", "startTimeLocal": "2026-11-28 13:44:31",
           "startTimeGMT": "2026-11-28 19:44:31", "duration": 1284.6, "activityType": {"typeKey": "strength_training"},
           "averageHR": 122, "activeSets": 17, "totalSets": 17, "totalReps": 212,
           "summarizedExerciseSets": [{"category": "PUSH_UP", "reps": 62, "sets": 5},
                                      {"category": "UNKNOWN", "reps": 110, "sets": 10}]}
    act.update(extra)
    return act


class Clock:
    def now(self) -> datetime:
        return datetime(2026, 11, 28, 15, 0)


@pytest.fixture
def store(db: Database) -> GarminStrength:
    return GarminStrength(db, LiftLog(db, Clock()))


def imported(store: GarminStrength, now: float = START + 3600, sets: Any = None, act: Any = None) -> dict[str, Any]:
    row = store.note(act or activity(), now, 1200)
    assert row is not None
    return store.import_sets(row, payload() if sets is None else sets, now)


# ---------------------------------------------------------------------- parsing
def test_parse_keeps_every_set_and_marks_the_real_ones() -> None:
    rows = parse_sets(payload())
    assert tally(rows) == {"total": 34, "active": 17, "real": 15, "unlabeled": 8, "reps": 212}
    assert [r["order"] for r in rows] == list(range(1, 35))
    assert rows[0] == {**rows[0], "kind": "active", "category": "PUSH_UP", "exercise": "push-ups", "reps": 12,
                       "weight_lb": 0.0, "real": True}  # the tie with bench dips goes to Garmin's first pick
    assert rows[1]["kind"] == "rest" and not rows[1]["real"] and rows[1]["exercise"] == ""
    blips = [r for r in rows if r["kind"] == "active" and not r["real"]]
    assert len(blips) == 2 and {r["reps"] for r in blips} == {0}  # the 0-rep blips never reach the lift log
    assert [r["weight_lb"] for r in rows if r["weight_lb"]] == [15.0, 20.0, 20.0]  # 6812 g and 9062 g dumbbells
    assert rows[30]["exercise"] == "sit-ups"  # SIT_UP beats the tied CRUNCH guess
    assert rows[0]["started_at"] == START


def test_parse_orders_by_message_index_and_survives_junk() -> None:
    raw = payload()["exerciseSets"][:4]
    shuffled = {"exerciseSets": [raw[2], raw[0], "junk", raw[3], raw[1]]}
    assert [r["category"] for r in parse_sets(shuffled) if r["kind"] == "active"] == ["PUSH_UP", "UNKNOWN"]
    assert parse_sets(None) == [] and parse_sets({"exerciseSets": None}) == []
    odd = parse_sets([{"setType": "ACTIVE", "exercises": [], "repetitionCount": "8", "weight": "x"}])
    assert odd[0]["exercise"] == UNLABELED and odd[0]["reps"] == 8 and odd[0]["weight_lb"] == 0.0 and odd[0]["real"]


def test_catalog_display_name() -> None:
    pytest.importorskip("garminconnect.exercises", reason="optional garminconnect is not installed")
    assert exercise_name("FLYE") == "flies"  # Garmin's own catalog name; without it the enum reads "flyes"


def test_names_and_units() -> None:
    assert exercise_name("PUSH_UP") == "push-ups" and exercise_name("SIT_UP") == "sit-ups"
    assert exercise_name("LATERAL_RAISE") == "lateral raises" and exercise_name("CRUNCH") == "crunches"
    assert exercise_name("SQUAT", "AIR_SQUAT") == "air squats" and exercise_name("CALF_RAISE") == "calf raises"
    assert exercise_name("BENCH_PRESS") == "bench press" and exercise_name("DEADLIFT") == "deadlift"
    assert exercise_name("WARM_UP") == "warm-up"
    assert exercise_name("UNKNOWN") == UNLABELED and exercise_name("") == UNLABELED
    assert exercise_name("SOMETHING_NEW") == "something new"  # not in the catalog: Garmin's enum, readable
    assert weight_lb(6812) == 15.0 and weight_lb(9062) == 20.0 and weight_lb(20411.7) == 45.0
    assert weight_lb(None) == 0.0 and weight_lb(0) == 0.0 and weight_lb("x") == 0.0
    assert clock_text("13:44") == "1:44 PM" and clock_text("00:05") == "12:05 AM" and clock_text("") == ""


def test_owners_order_parses() -> None:
    assert len(parse_order(OWNERS_ORDER)) == 15
    assert parse_order("push-ups, air squats x2, and crunches") == ["push-ups", "air squats", "air squats", "crunches"]
    assert parse_order("1. push-ups\n2. air squats then calf raises") == ["push-ups", "air squats", "calf raises"]
    assert parse_order("clean and jerk; skip") == ["clean and jerk", "skip"]
    assert parse_order("  ,, ") == []


# ---------------------------------------------------------------------- import and dedupe
def test_real_sets_land_in_the_lift_log(store: GarminStrength) -> None:
    out = imported(store)
    assert out["real"] == 15 and out["unlabeled"] == 8 and out["same"] is False
    sets = store.lifts.garmin_sets(AID)
    assert [s["reps"] for s in sets] == [12, 15, 12, 15, 15, 14, 15, 10, 12, 15, 20, 20, 12, 5, 20]
    assert {s["day"] for s in sets} == {"2026-11-28"}  # the workout's own day, not the sync's
    assert sum(1 for s in sets if s["exercise"] == UNLABELED) == 8
    assert [s["exercise"] for s in sets if s["exercise"] != UNLABELED] == ["push-ups"] * 4 + ["lateral raises",
                                                                                              "push-ups", "sit-ups"]
    assert [h["sets"] for h in store.lifts.history("push-up")] == [["12 reps", "12 reps", "14 reps", "12 reps",
                                                                    "12 reps"]]  # either spelling finds them
    raw = store.db.one("SELECT COUNT(*) AS n, SUM(kind='rest') AS rest FROM garmin_sets WHERE activity_id=?", (AID,))
    assert raw == {"n": 34, "rest": 17}  # every set kept as Garmin sent it


def test_a_resync_never_duplicates_and_updates_in_place(store: GarminStrength) -> None:
    imported(store)
    again = imported(store, START + 3720)
    assert again["same"] is True
    assert store.db.one("SELECT COUNT(*) AS n FROM lift_sets")["n"] == 15
    edited = list(ACTIVE)
    edited[0] = ("PUSH_UP", 13, 0)  # The user fixed a rep count in Garmin Connect
    out = imported(store, START + 3840, payload(edited), activity(totalReps=213))
    assert out["same"] is False and store.lifts.garmin_sets(AID)[0]["reps"] == 13
    assert store.db.one("SELECT COUNT(*) AS n FROM lift_sets")["n"] == 15


def test_an_empty_pull_never_wipes_and_a_removed_set_goes(store: GarminStrength) -> None:
    imported(store)
    empty = imported(store, START + 3720, {"activityId": AID, "exerciseSets": []})
    assert empty["real"] == 0 and store.db.one("SELECT COUNT(*) AS n FROM lift_sets")["n"] == 15
    trimmed = ACTIVE[:-3]  # the last real set (and the blips around it) deleted in Garmin Connect
    imported(store, START + 3840, payload(trimmed), activity(activeSets=14))
    assert store.db.one("SELECT COUNT(*) AS n FROM lift_sets")["n"] == 14


def test_manual_sets_and_garmin_sets_live_side_by_side(store: GarminStrength) -> None:
    lifts = store.lifts
    lifts.add("push-ups", 20)
    imported(store)
    assert lifts.db.one("SELECT COUNT(*) AS n FROM lift_sets WHERE source='manual'")["n"] == 1
    assert lifts.undo_last()["reps"] == 20  # undo only takes back what he typed
    assert lifts.undo_last() is None
    assert lifts.db.one("SELECT COUNT(*) AS n FROM lift_sets")["n"] == 15
    g = lifts.glance()
    assert g["exercise"] == "sit-ups"  # the newest named set; "unlabeled" is never the exercise on screen
    assert {"exercise": UNLABELED, "sets": 8} in g["exercises_today"]
    assert lifts.next_for(UNLABELED) is None


def test_an_old_lift_log_gets_the_garmin_columns(tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.executescript("CREATE TABLE lift_sets(id INTEGER PRIMARY KEY, day TEXT NOT NULL, exercise TEXT NOT NULL, "
                      "weight REAL NOT NULL DEFAULT 0, reps INTEGER NOT NULL, created_at REAL NOT NULL);"
                      "INSERT INTO lift_sets(day, exercise, weight, reps, created_at) "
                      "VALUES('2026-11-20', 'bench press', 185, 5, 1.0);")
    con.commit()
    con.close()
    db = Database(path)
    try:
        lifts = LiftLog(db, Clock())
        cols = {r[1] for r in db.conn.execute("PRAGMA table_info(lift_sets)")}
        assert {"source", "garmin_activity_id", "set_order", "garmin_label", "named_by", "duration_s"} <= cols
        assert db.one("SELECT source, named_by FROM lift_sets") == {"source": "manual", "named_by": ""}
        lifts.upsert_garmin(1, 1, "2026-11-28", "push-ups", 12, 0, 2.0)
        lifts.upsert_garmin(1, 1, "2026-11-28", "push-ups", 13, 0, 2.0)
        assert db.one("SELECT COUNT(*) AS n FROM lift_sets")["n"] == 2
        LiftLog(db, Clock())  # a second start is a no-op
    finally:
        db.close()


def test_name_variants() -> None:
    assert name_variants("Push-ups") == ("push-up", "push-ups")
    assert set(name_variants("crunch")) == {"crunch", "crunches"} and "fly" in name_variants("flies")
    assert name_variants("bench press") == ("bench press", "bench presses")
    assert "pull-ups" not in name_variants("pull ups")  # a space isn't a hyphen


# ---------------------------------------------------------------------- The user's order
def test_the_full_order_maps_onto_every_set(store: GarminStrength) -> None:
    imported(store)
    preview = store.label(OWNERS_ORDER, preview=True)
    assert preview["mode"] == "all" and preview["named"] == 8 and preview["unlabeled_left"] == 0
    assert store.lifts.garmin_sets(AID)[1]["exercise"] == UNLABELED  # a preview saves nothing
    out = store.label(OWNERS_ORDER)
    assert out["by_exercise"] == {"push-ups": ["12 reps", "12 reps", "14 reps", "12 reps", "12 reps"],
                                  "air squats": ["15 reps", "15 reps", "15 reps", "15 reps", "5 reps"],
                                  "prone y raises": ["15×15", "20×10", "20×20"],
                                  "calf raises": ["20 reps"], "crunches": ["20 reps"]}
    assert out["renamed"] == [{"was": "lateral raises", "now": "prone y raises"}, {"was": "sit-ups", "now": "crunches"}]
    assert store.workout()["unlabeled"] == 0
    assert store.db.one("SELECT sets_unlabeled FROM garmin_activities")["sets_unlabeled"] == 0
    imported(store, START + 3720)  # a re-sync keeps his names over Garmin's
    assert [s["exercise"] for s in store.lifts.garmin_sets(AID)][-5:] == ["prone y raises", "calf raises", "push-ups",
                                                                          "air squats", "crunches"]
    assert store.lifts.history("air squat")[0]["sets"] == ["15 reps"] * 4 + ["5 reps"]


def test_just_the_unlabeled_ones_or_a_clear_no(store: GarminStrength) -> None:
    imported(store)
    out = store.label("air squats, air squats, prone y raises, air squats, prone y raises, air squats, calf raises, "
                      "air squats")
    assert out["mode"] == "unlabeled" and out["named"] == 8 and out["renamed"] == []
    assert [s["exercise"] for s in store.lifts.garmin_sets(AID)][:3] == ["push-ups", "air squats", "push-ups"]
    wrong = store.label("push-ups, squats")
    assert "That's 2 names" in wrong["error"] and "15 sets (0 unlabeled)" in wrong["error"]
    kept = store.label(", ".join(["skip"] * 14 + ["crunches"]))
    assert kept["renamed"] == [{"was": "sit-ups", "now": "crunches"}]
    assert store.label("")["error"]


def test_nothing_to_label_yet(store: GarminStrength) -> None:
    assert "no Garmin strength workout" in store.label("push-ups")["error"]
    assert store.workout() is None


async def test_tools_label_only_from_owner(store: GarminStrength) -> None:
    imported(store)
    tools: dict[str, Any] = {}
    register_garmin_strength_tools(SimpleNamespace(register=lambda t: tools.__setitem__(t.name, t)), store)
    shown = await tools["garmin_workout"].handler({}, SimpleNamespace(source="chat"))
    assert shown["unlabeled"] == 8 and shown["rest_sets"] == 17 and shown["skipped_zero_rep"] == 2
    assert shown["sets"][1] == {"set": 2, "exercise": UNLABELED, "reps": 15, "weight_lb": 0.0, "garmin": "UNKNOWN"}
    refused = await tools["label_workout_sets"].handler({"order": OWNERS_ORDER}, SimpleNamespace(source="autonomous"))
    assert "error" in refused and store.workout()["unlabeled"] == 8
    done = await tools["label_workout_sets"].handler({"order": OWNERS_ORDER}, SimpleNamespace(source="voice"))
    assert done["unlabeled_left"] == 0
    assert tools["label_workout_sets"].category == "health"


# ---------------------------------------------------------------------- announcing
def test_announced_once_two_pulls_agree_and_only_when_fresh(store: GarminStrength) -> None:
    now = START + 3600
    imported(store, now)
    assert store.to_announce(now + 60) == []  # one pull: Garmin may still be posting
    imported(store, now + 120)
    ready = store.to_announce(now + 120)
    assert [r["activity_id"] for r in ready] == [AID]
    assert GarminStrength.announcement(ready[0]) == ("Strength session (1:44 PM, 21 min) synced: 15 sets, 8 unlabeled. "
                                                     "Say the order and I'll label them.")
    store.mark_announced(AID, now + 120)
    assert store.to_announce(now + 300) == []
    assert GarminStrength.announcement({"start": "06:15", "duration_min": 55, "sets_real": 12, "sets_unlabeled": 0}) \
        == "Strength session (6:15 AM, 55 min) synced: 12 sets."


def test_an_old_session_lands_quietly(store: GarminStrength) -> None:
    later = START + 3 * 86400  # first seen three days on (a first sync, a backfill)
    row = store.note(activity(), later, 1200)
    assert row["settle_until"] == 0 and store.settling(later) is False
    store.import_sets(row, payload(), later)
    assert store.to_announce(later) == [] and store.lifts.garmin_sets(AID)


def test_a_deleted_set_never_slides_owners_names_onto_another(store: GarminStrength) -> None:
    imported(store)
    before = store.lifts.garmin_sets(AID)
    last = before[-1]
    store.lifts.name_garmin_sets(AID, {last["set_order"]: "dips"})
    edited = payload()
    items = [s for s in edited["exerciseSets"] if s["setType"] == "ACTIVE" and (s.get("repetitionCount") or 0) > 0]
    edited["exerciseSets"].remove(items[0])  # deleted in Garmin Connect
    for n, s in enumerate(edited["exerciseSets"]):
        s["messageIndex"] = n  # Garmin renumbers what is left
    imported(store, START + 7200, edited)
    after = store.lifts.garmin_sets(AID)
    assert len(after) == len(before) - 1
    assert [s["id"] for s in after] == [s["id"] for s in before[1:]]
    assert [s["exercise"] for s in after] == [s["exercise"] for s in before[1:-1]] + ["dips"]


def test_sets_without_times_keep_their_places(store: GarminStrength) -> None:
    bare = payload()
    for s in bare["exerciseSets"]:
        s.pop("startTime", None)
    imported(store, sets=bare)
    first = store.lifts.garmin_sets(AID)[0]
    store.lifts.name_garmin_sets(AID, {first["set_order"]: "dips"})
    bare["exerciseSets"][0]["repetitionCount"] = 99
    imported(store, START + 7200, bare)
    again = store.lifts.garmin_sets(AID)[0]
    assert again["id"] == first["id"] and again["exercise"] == "dips" and again["reps"] == 99
