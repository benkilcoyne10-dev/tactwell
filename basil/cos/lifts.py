"""Lift log: sets by exercise, so the gym glance can show the current exercise and last session's numbers.

The user logs a set by voice or a tap ("bench 185 for 5"). The glance reads: the exercise he's on now (the last
one logged today), today's sets of it, and the same exercise from the last day he did it, with the top set,
so beating last time is one look from across the garage. Everything stays in SQLite on the PC; no Garmin or
model calls here. Sets from a Garmin strength activity are written in by integrations/garmin_strength.py,
keyed by (activity id, set order) so a re-sync updates them instead of adding them twice.
"""
from __future__ import annotations

import re
import time
from datetime import date
from typing import Any, Iterable

SCHEMA = """
CREATE TABLE IF NOT EXISTS lift_sets(
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL,
    exercise TEXT NOT NULL,
    weight REAL NOT NULL DEFAULT 0,
    reps INTEGER NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS lift_sets_ex ON lift_sets(exercise, day);
"""
# A Garmin set carries its activity id and place in it (the dedupe key), Garmin's own label, who named the exercise
# ("garmin", or "owner" once he gave the order, which a re-sync never overwrites) and how long it took. Sets the user logs
# himself leave them empty. Added to older databases on start.
GARMIN_COLUMNS = (("source", "TEXT NOT NULL DEFAULT 'manual'"), ("garmin_activity_id", "INTEGER"),
                  ("set_order", "INTEGER"), ("garmin_label", "TEXT NOT NULL DEFAULT ''"),
                  ("named_by", "TEXT NOT NULL DEFAULT ''"), ("duration_s", "REAL"))
GARMIN_INDEX = "CREATE UNIQUE INDEX IF NOT EXISTS lift_sets_garmin ON lift_sets(garmin_activity_id, set_order)"
MAX_WEIGHT = 2000.0
MAX_REPS = 200
UNLABELED = "unlabeled"  # a Garmin set it couldn't name, until the user says the order


def norm_exercise(name: str) -> str:
    """"Bench Press " and "bench press" are one exercise."""
    return re.sub(r"\s+", " ", (name or "").strip().lower())[:60]


def plural_word(word: str) -> str:
    """crunch -> crunches, fly -> flies, push-up -> push-ups."""
    if re.search(r"[^aeiou]y$", word):
        return word[:-1] + "ies"
    if re.search(r"(ch|sh|x|s|z)$", word):
        return word + "es"
    return word + "s"


def name_variants(name: str) -> tuple[str, ...]:
    """The name with and without a plural ending, so asking for "push-ups" finds sets logged as "push-up" and
    back. Spaces and hyphens still count: "pull ups" isn't "pull-ups"."""
    n = norm_exercise(name)
    out = {n}
    if n.endswith("ies") and len(n) > 4:
        out.add(n[:-3] + "y")
    elif re.search(r"(ch|sh|x|ss|z)es$", n):
        out.add(n[:-2])
    elif n.endswith("s") and not n.endswith("ss"):
        out.add(n[:-1])
    elif n:
        out.add(plural_word(n))
    return tuple(sorted(out))


def _in(names: tuple[str, ...]) -> str:
    return ",".join("?" * len(names))


def _fmt_w(w: float) -> str:
    return str(int(w)) if float(w).is_integer() else f"{w:.1f}"


def set_text(s: dict[str, Any]) -> str:
    """185×5, or "12 reps" for bodyweight."""
    return f"{_fmt_w(s['weight'])}×{s['reps']}" if s["weight"] else f"{s['reps']} reps"


def top_set(sets: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Heaviest set; more reps breaks a tie."""
    return max(sets, key=lambda s: (s["weight"], s["reps"])) if sets else None


# ---------------------------------------------------------------------- progressive overload
# Double progression (the pattern Liftosaur and most hypertrophy programs use): keep the weight and add reps
# until every working set reaches the top of the range, then add weight and drop back to the bottom. Two
# sessions in a row under the bottom of the range at the same weight is a stall: back off 10%.
LOWER = re.compile(r"squat|deadlift|\brdl\b|leg press|hip thrust|lunge|split squat|good morning", re.I)
ISOLATION = re.compile(r"curl|raise|extension|fly|flye|pushdown|kickback|shrug|calf|face pull|pec deck", re.I)
# Bodyweight work (sets logged at 0 lb) gets harder the calisthenics way: reps up to a ceiling for that kind of
# move, then a harder version of it; with no harder version known, one more set, then a slower lowering. Never
# "5 lb added" to a set that had no weight on it.
BW_HARD = re.compile(r"pull-?ups?|chin-?ups?|\bdips?\b|pistol|handstand|muscle-?ups?|nordic", re.I)  # 12 a set
BW_EASY = re.compile(r"squat|lunge|calf|bridge|sit-?ups?|situps?|crunch|leg raise|burpee|jumping jack|"
                     r"mountain climber|step-?ups?|v-?ups?|flutter|bicycle", re.I)  # 25 a set; everything else 20
HARDER = ((re.compile(r"^(knee|incline|wall) push-?ups?$"), "push-ups"),
          (re.compile(r"^push-?ups?$|^pushups?$"), "decline push-ups"),
          (re.compile(r"^(air |bodyweight |bw )?squats?$"), "Bulgarian split squats"),
          (re.compile(r"^(walking |reverse |forward )?lunges?$"), "Bulgarian split squats"),
          (re.compile(r"^(sit-?ups?|situps?|crunch(es)?)$"), "V-ups"),
          (re.compile(r"^(standing )?calf raises?$"), "single-leg calf raises"),
          (re.compile(r"^(glute |hip )?bridges?$"), "single-leg glute bridges"),
          (re.compile(r"^bench dips?$"), "dips"),
          (re.compile(r"^(assisted|negative|band|banded) pull-?ups?$"), "pull-ups"))
BW_MAX_SETS = 4


def bodyweight_ceiling(exercise: str) -> int:
    """Reps a set before a bodyweight move should get harder: 12 for pull-ups and dips, 25 for squats, calf
    raises and core work, 20 for the rest (push-ups, rows)."""
    if BW_HARD.search(exercise):
        return 12
    return 25 if BW_EASY.search(exercise) else 20


def harder_version(exercise: str) -> str | None:
    """The next harder version of a bodyweight move ("push-ups" -> "decline push-ups"), when there's an obvious one."""
    ex = norm_exercise(exercise)
    return next((harder for rx, harder in HARDER if rx.search(ex)), None)
SETS_RX = re.compile(r"^(?P<ex>[a-z][a-z \-']*?)\s*,?\s*(?:(?P<sets>\d{1,2})\s*(?:x|×|sets? of)\s*(?P<reps>\d{1,3})"
                     r"(?:\s*(?:at|@|with|x|×)\s*(?P<w1>\d{1,4}(?:\.\d)?))?|(?P<w2>\d{1,4}(?:\.\d)?)\s*(?:lbs?|pounds)?\s*"
                     r"(?:for|x|×)\s*(?P<reps2>\d{1,3})(?:\s*(?:x|×)\s*(?P<sets2>\d{1,2}))?)\s*(?:lbs?|pounds)?\.?$", re.I)


def rep_range(exercise: str) -> tuple[int, int, float]:
    """(low reps, high reps, pounds to add) for an exercise."""
    if LOWER.search(exercise):
        return 5, 8, 10.0
    if ISOLATION.search(exercise):
        return 8, 12, 5.0
    return 6, 10, 5.0


def parse_sets(text: str) -> dict[str, Any] | None:
    """'bench 3x8 at 185', 'squat 225 for 5', 'deadlift 315x5x3', '3 sets of 10 pull-ups' -> exercise, sets, reps, weight."""
    t = " ".join((text or "").lower().replace("lbs", "").split()).strip(" .")
    m = re.match(r"^(\d{1,2})\s*sets? of\s*(\d{1,3})\s+(?P<ex>[a-z][a-z \-']+?)(?:\s*(?:at|@|with)\s*(\d{1,4}(?:\.\d)?))?$", t)
    if m:
        return {"exercise": norm_exercise(m["ex"]), "sets": int(m[1]), "reps": int(m[2]),
                "weight": float(m[4] or 0)}
    m = re.match(r"^(?P<ex>[a-z][a-z \-']*?)\s*,?\s*(\d{1,4}(?:\.\d)?)\s*(?:pounds)?\s*for\s*(\d{1,2})\s*sets? of\s*"
                 r"(\d{1,3})$", t)
    if m:  # "bench 185 for 3 sets of 5"
        return {"exercise": norm_exercise(m["ex"]), "sets": int(m[3]), "reps": int(m[4]), "weight": float(m[2])}
    m = SETS_RX.match(t)
    if not m:
        return None
    if m["reps"]:
        sets, last = int(m["sets"]), m["w1"]
        if sets > 12 and not re.search(r"@|\bat\b|\bwith\b", t):  # "95x5", "95x5x3": nobody does 95 sets
            return {"exercise": norm_exercise(m["ex"]), "sets": int(float(last or 1)), "reps": int(m["reps"]),
                    "weight": float(sets)}
        return {"exercise": norm_exercise(m["ex"]), "sets": sets, "reps": int(m["reps"]), "weight": float(last or 0)}
    return {"exercise": norm_exercise(m["ex"]), "sets": int(m["sets2"] or 1), "reps": int(m["reps2"]),
            "weight": float(m["w2"])}


def _round5(w: float) -> float:
    return float(max(0, round(w / 5) * 5))


def next_progression(exercise: str, session: list[dict[str, Any]], previous: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """What to do next time, from the latest session's working sets (and the one before, to spot a stall)."""
    lo, hi, inc = rep_range(exercise)
    top = top_set(session)
    assert top is not None
    w = top["weight"]
    working = [s for s in session if s["weight"] == w]
    reps = [s["reps"] for s in working]
    n = len(working)
    last = f"{_fmt_w(w)}×" + ",".join(map(str, reps)) if w else ",".join(map(str, reps)) + " reps"
    if not w:
        return _bodyweight_next(exercise, n, reps, last)
    if min(reps) >= hi:
        nw = w + inc
        return {"sets": n, "reps": lo, "weight": nw, "last": last, "text": f"{n}×{lo} at {_fmt_w(nw)}",
                "why": f"every set reached {hi}: add {_fmt_w(inc)} lb and start the range again"}
    if min(reps) < lo:
        prev_w = [s for s in (previous or []) if s["weight"] == w]
        if prev_w and min(s["reps"] for s in prev_w) < lo:
            nw = _round5(w * 0.9)
            if nw >= w:  # light weights round back to the same plate
                nw = max(0.0, w - 5)
            return {"sets": n, "reps": hi, "weight": nw, "last": last, "text": f"{n}×{hi} at {_fmt_w(nw)}",
                    "why": f"two sessions under {lo} reps at {_fmt_w(w)}: back off 10% and build again"}
        return {"sets": n, "reps": lo, "weight": w, "last": last, "text": f"{n}×{lo} at {_fmt_w(w)}",
                "why": f"same weight; get every set to {lo} first"}
    aim = min(hi, min(reps) + 1)
    return {"sets": n, "reps": aim, "weight": w, "last": last, "text": f"{n}×{aim} at {_fmt_w(w)}",
            "why": f"same weight, one more rep on every set (adds weight once all hit {hi})"}


def _bodyweight_next(exercise: str, n: int, reps: list[int], last: str) -> dict[str, Any]:
    """More reps until every set reaches the ceiling; then the harder version, or one more set, or a slower
    lowering. The weight stays 0."""
    cap = bodyweight_ceiling(exercise)
    harder = harder_version(exercise)
    if min(reps) < cap:
        usual = sorted(reps)[len(reps) // 2]
        if min(reps) < usual * 0.8:  # one short set (a finisher, a miscount) doesn't pull every target down to it
            aim = min(cap, usual)
            return {"sets": n, "reps": aim, "weight": 0.0, "last": last, "text": f"{n}×{aim}",
                    "why": f"get every set to {aim} first"}
        aim = min(cap, min(reps) + 1)
        then = f"{harder} once every set reaches {cap}" if harder else f"up to {cap} a set"
        return {"sets": n, "reps": aim, "weight": 0.0, "last": last, "text": f"{n}×{aim}",
                "why": f"one more rep on every set ({then})"}
    if harder:
        start = max(5, cap // 2)
        return {"sets": n, "reps": start, "weight": 0.0, "last": last, "variation": harder,
                "text": f"{n}×{start} {harder}",
                "why": f"every set reached {cap}: on to {harder}, building the reps back up"}
    if n < BW_MAX_SETS:
        return {"sets": n + 1, "reps": cap, "weight": 0.0, "last": last, "text": f"{n + 1}×{cap}",
                "why": f"every set reached {cap}: one more set"}
    return {"sets": n, "reps": cap, "weight": 0.0, "last": last, "text": f"{n}×{cap}, 3 s down",
            "why": f"{n} sets of {cap}: lower each rep over 3 seconds to make it harder"}


class LiftLog:
    def __init__(self, db: Any, clock: Any) -> None:
        self.db = db
        self.clock = clock
        self.drafts: Any = None  # voicelog.WorkoutDrafts: while it is on, log_set holds the sets until confirmed
        self.db.conn.executescript(SCHEMA)
        have = {r[1] for r in self.db.conn.execute("PRAGMA table_info(lift_sets)").fetchall()}
        for column, decl in GARMIN_COLUMNS:
            if column not in have:
                self.db.conn.execute(f"ALTER TABLE lift_sets ADD COLUMN {column} {decl}")
        self.db.conn.execute(GARMIN_INDEX)

    def _today(self) -> date:
        return self.clock.now().date()

    def add(self, exercise: str, reps: int, weight: float = 0.0) -> dict[str, Any]:
        ex = norm_exercise(exercise)
        if len(ex) < 2:
            raise ValueError("which exercise?")
        reps = int(reps)
        weight = float(weight or 0)
        if not 1 <= reps <= MAX_REPS:
            raise ValueError(f"reps must be 1–{MAX_REPS}")
        if not 0 <= weight <= MAX_WEIGHT:
            raise ValueError(f"weight must be 0–{int(MAX_WEIGHT)}")
        cur = self.db.execute("INSERT INTO lift_sets(day, exercise, weight, reps, created_at) VALUES(?,?,?,?,?)",
                              (self._today().isoformat(), ex, weight, reps, time.time()))
        return self.db.one("SELECT id, day, exercise, weight, reps FROM lift_sets WHERE id=?", (int(cur.lastrowid),))

    def undo_last(self) -> dict[str, Any] | None:
        """Remove today's most recent set he logged himself (a mistyped number), nothing older. Garmin's sets
        aren't his typos, and the next sync would only bring them back."""
        row = self.db.one("SELECT id, day, exercise, weight, reps FROM lift_sets WHERE day=? AND garmin_activity_id "
                          "IS NULL ORDER BY created_at DESC, id DESC LIMIT 1", (self._today().isoformat(),))
        if row:
            self.db.execute("DELETE FROM lift_sets WHERE id=?", (row["id"],))
        return row

    def sets_on(self, exercise: str, day: str) -> list[dict[str, Any]]:
        names = name_variants(exercise)
        return self.db.query(f"SELECT id, day, exercise, weight, reps FROM lift_sets WHERE exercise IN ({_in(names)}) "
                             "AND day=? ORDER BY created_at, id", (*names, day))

    def last_session(self, exercise: str, before: str) -> dict[str, Any] | None:
        names = name_variants(exercise)
        row = self.db.one(f"SELECT MAX(day) AS day FROM lift_sets WHERE exercise IN ({_in(names)}) AND day<?",
                          (*names, before))
        if not row or not row["day"]:
            return None
        sets = self.sets_on(exercise, row["day"])
        top = top_set(sets)
        return {"day": row["day"], "sets": [set_text(s) for s in sets], "top": set_text(top) if top else "",
                "top_weight": top["weight"] if top else 0, "top_reps": top["reps"] if top else 0,
                "volume": round(sum(s["weight"] * s["reps"] for s in sets))}

    def glance(self) -> dict[str, Any]:
        """What the gym glance shows: now, today's sets of it, last time, and how today compares."""
        today = self._today().isoformat()
        per_day = self.db.query("SELECT exercise, COUNT(*) AS sets FROM lift_sets WHERE day=? GROUP BY exercise "
                                "ORDER BY MIN(created_at)", (today,))
        # "unlabeled" is a placeholder, not an exercise to show across the garage or progress on
        latest = self.db.one("SELECT exercise, day FROM lift_sets WHERE exercise != ? ORDER BY created_at DESC, "
                             "id DESC LIMIT 1", (UNLABELED,))
        if not latest:
            return {"exercise": None, "today": [], "last": None, "beat": None, "exercises_today": per_day, "day": today}
        ex = latest["exercise"]
        live = latest["day"] == today
        todays = self.sets_on(ex, today) if live else []
        last = self.last_session(ex, today)
        beat = None
        if todays and last:
            top = top_set(todays)
            beat = (top["weight"], top["reps"]) > (last["top_weight"], last["top_reps"])
        return {"exercise": ex, "live": live, "today": [set_text(s) for s in todays], "last": last, "beat": beat,
                "exercises_today": per_day, "day": today, "next": self.next_for(ex)}

    def add_many(self, exercise: str, sets: int, reps: int, weight: float = 0.0) -> list[dict[str, Any]]:
        """'3x8 at 185' is three sets; validated once, then saved together."""
        if not 1 <= int(sets) <= 12:
            raise ValueError("sets must be 1–12")
        first = self.add(exercise, reps, weight)
        return [first] + [self.add(exercise, reps, weight) for _ in range(int(sets) - 1)]

    def add_each(self, exercise: str, reps: list[int], weight: float = 0.0) -> list[dict[str, Any]]:
        """"5, 5, 4 at 185" is three sets that differ; all of them are checked before the first is saved."""
        if not 1 <= len(reps) <= 12:
            raise ValueError("sets must be 1–12")
        if not all(1 <= int(r) <= MAX_REPS for r in reps):
            raise ValueError(f"reps must be 1–{MAX_REPS}")
        return [self.add(exercise, r, weight) for r in reps]

    def next_for(self, exercise: str) -> dict[str, Any] | None:
        """The next progression for an exercise, from its most recent session (today's counts once logged)."""
        ex = norm_exercise(exercise)
        if ex == UNLABELED:
            return None
        names = name_variants(ex)
        days = self.db.query(f"SELECT DISTINCT day FROM lift_sets WHERE exercise IN ({_in(names)}) ORDER BY day DESC "
                             "LIMIT 2", names)
        if not days:
            return None
        session = self.sets_on(ex, days[0]["day"])
        previous = self.sets_on(ex, days[1]["day"]) if len(days) > 1 else None
        out = next_progression(ex, session, previous)
        return {"exercise": ex, "based_on": days[0]["day"], **out}

    def history(self, exercise: str, limit: int = 5) -> list[dict[str, Any]]:
        names = name_variants(exercise)
        days = self.db.query(f"SELECT DISTINCT day FROM lift_sets WHERE exercise IN ({_in(names)}) ORDER BY day DESC "
                             "LIMIT ?", (*names, max(1, min(limit, 30))))
        out = []
        for d in days:
            sets = self.sets_on(exercise, d["day"])
            top = top_set(sets)
            out.append({"day": d["day"], "sets": [set_text(s) for s in sets], "top": set_text(top) if top else ""})
        return out

    # ------------------------------------------------------------------ Garmin strength sets
    def upsert_garmin(self, activity_id: int, order: int, day: str, exercise: str, reps: int, weight: float,
                      created_at: float, label: str = "", duration_s: float | None = None) -> None:
        """One set from a Garmin strength activity. Keyed by (activity, order): a re-sync updates the set in
        place, and a name the user gave it stays."""
        self.db.execute(
            "INSERT INTO lift_sets(day, exercise, weight, reps, created_at, source, garmin_activity_id, set_order, "
            "garmin_label, named_by, duration_s) VALUES(?,?,?,?,?,'garmin',?,?,?,'garmin',?) "
            "ON CONFLICT(garmin_activity_id, set_order) DO UPDATE SET day=excluded.day, weight=excluded.weight, "
            "reps=excluded.reps, created_at=excluded.created_at, garmin_label=excluded.garmin_label, "
            "duration_s=excluded.duration_s, "
            "exercise=CASE WHEN lift_sets.named_by NOT IN ('', 'garmin') THEN lift_sets.exercise ELSE excluded.exercise END",
            (day, norm_exercise(exercise), float(weight or 0), int(reps), float(created_at), int(activity_id),
             int(order), label, duration_s))

    def garmin_sets(self, activity_id: int) -> list[dict[str, Any]]:
        return self.db.query("SELECT id, day, exercise, weight, reps, set_order, garmin_label, named_by, duration_s "
                             "FROM lift_sets WHERE garmin_activity_id=? ORDER BY set_order", (int(activity_id),))

    def realign_garmin(self, activity_id: int, starts: dict[int, float | None]) -> None:
        """Before a re-sync writes, move each set on file to the place its start time has now (``starts``: new set
        order to start time), so a name the user gave stays on its own set when one before it was deleted. A set whose
        time is gone is dropped. When no time matches at all, places stand as they are."""
        at = {round(t): order for order, t in starts.items() if t}
        old = self.db.query("SELECT id, set_order, created_at FROM lift_sets WHERE garmin_activity_id=?",
                            (int(activity_id),))
        moves = {r["id"]: at.get(round(r["created_at"])) for r in old}
        if not any(moves.values()):
            return
        for r in old:  # no usable time at its place: it stays there
            place = r["set_order"]
            if moves[r["id"]] is None and place in starts and not starts[place] and place not in moves.values():
                moves[r["id"]] = place
        # out of the way first: (activity, order) is unique
        self.db.execute("UPDATE lift_sets SET set_order=-id WHERE garmin_activity_id=?", (int(activity_id),))
        for row_id, place in moves.items():
            if place is None:
                self.db.execute("DELETE FROM lift_sets WHERE id=?", (row_id,))
            else:
                self.db.execute("UPDATE lift_sets SET set_order=? WHERE id=?", (int(place), row_id))

    def prune_garmin(self, activity_id: int, keep: Iterable[int]) -> int:
        """Drop an activity's sets that Garmin no longer lists as real (edited out in Garmin Connect). An empty
        list never wipes a session: that's details not posted yet, not a deletion."""
        orders = sorted({int(k) for k in keep})
        if not orders:
            return 0
        cur = self.db.execute(f"DELETE FROM lift_sets WHERE garmin_activity_id=? AND set_order NOT IN "
                              f"({','.join('?' * len(orders))})", (int(activity_id), *orders))
        return int(cur.rowcount or 0)

    def name_garmin_sets(self, activity_id: int, names: dict[int, str]) -> int:
        """The user's names for an activity's sets, by set order. They win over Garmin's on every later sync."""
        n = 0
        for order, name in names.items():
            cur = self.db.execute("UPDATE lift_sets SET exercise=?, named_by='owner' WHERE garmin_activity_id=? AND "
                                  "set_order=?", (norm_exercise(name), int(activity_id), int(order)))
            n += int(cur.rowcount or 0)
        return n


def register_lift_tools(registry: Any, lifts: LiftLog, readiness: Any = None) -> None:
    """readiness: an optional () -> score|None (today's real readiness; None on demo data or no watch)."""
    from ..skills.registry import Tool, obj_schema

    def _adjusted(nxt: dict[str, Any] | None) -> dict[str, Any] | None:
        if not nxt or readiness is None:
            return nxt
        try:
            score = readiness()
        except Exception:  # noqa: BLE001 - no readiness is no change, never a broken tip
            score = None
        if score is None:
            return nxt
        from .strengthtargets import adjust_for_readiness

        return adjust_for_readiness(nxt["exercise"], nxt, lifts.sets_on(nxt["exercise"], nxt["based_on"]), score)

    async def log_set(a: dict[str, Any], c: Any) -> Any:
        from ..security import PERSON_SOURCES

        if getattr(c, "source", "") not in PERSON_SOURCES:  # only the user logs their own sets
            return {"error": "sets are only logged from the user's own conversation"}
        if lifts.drafts is not None and lifts.drafts.on():
            return lifts.drafts.hold({"kind": "strength", "exercise": a["exercise"], "sets": int(a.get("sets") or 1),
                                      "reps": int(a["reps"]), "weight_lb": float(a.get("weight", 0) or 0), "raw": ""})
        try:
            saved = lifts.add_many(a["exercise"], int(a.get("sets") or 1), int(a["reps"]), float(a.get("weight", 0) or 0))
        except ValueError as e:
            return {"error": str(e)}
        g = lifts.glance()
        return {"saved": f"{len(saved)}× {set_text(saved[0])}" if len(saved) > 1 else set_text(saved[0]),
                "exercise": saved[0]["exercise"], "today": g["today"], "last": g["last"],
                "next_time": _adjusted(g["next"])}

    async def lift_next(a: dict[str, Any], c: Any) -> Any:
        if norm_exercise(a["exercise"]) == UNLABELED:  # Garmin sets with no name yet: nothing to progress on
            return {"exercise": UNLABELED, "note": "Those are Garmin sets with no exercise name yet, so there's no "
                                                   "tip for them; once the user says the order (label_workout_sets) they "
                                                   "count under their real names."}
        nxt = _adjusted(lifts.next_for(a["exercise"]))
        if nxt is None:
            return {"exercise": norm_exercise(a["exercise"]), "note": "No sets of that exercise logged yet; say so."}
        return {**nxt, "note": "Double progression from his own log, not generic advice. Say the next target and "
                               "the one-line why (if 'planned' is set, today's readiness changed it: say so)."}

    async def lift_history(a: dict[str, Any], c: Any) -> Any:
        rows = lifts.history(a["exercise"], int(a.get("limit", 5)))
        return {"exercise": norm_exercise(a["exercise"]), "sessions": rows,
                "note": "" if rows else "No sets of that exercise in the lift log."}

    registry.register(Tool(
        "log_set", "Log lifting sets the user just did ('bench 185 for 5', 'bench 3x8 at 185' = sets 3, reps 8, "
        "'pull-ups, 10'). Weight in pounds; 0 for bodyweight. Reply with the set, how it compares to last "
        "session, and next_time's target, in a few words.",
        obj_schema({"exercise": {"type": "string", "minLength": 2, "maxLength": 60},
                    "sets": {"type": "integer", "minimum": 1, "maximum": 12},
                    "reps": {"type": "integer", "minimum": 1, "maximum": MAX_REPS},
                    "weight": {"type": "number", "minimum": 0, "maximum": MAX_WEIGHT}}, ["exercise", "reps"]),
        log_set, category="health"))
    registry.register(Tool(
        "lift_history", "The user's past sets of one exercise from the lift log, newest day first, with the top set "
        "per day ('what did I bench last time?'). If none, say so rather than guess.",
        obj_schema({"exercise": {"type": "string", "minLength": 2}, "limit": {"type": "integer", "minimum": 1,
                                                                             "maximum": 30}}, ["exercise"]),
        lift_history, category="health"))
    registry.register(Tool(
        "lift_next", "The next progression for one exercise from the user's lift log (double progression: more reps "
        "until the top of the range, then more weight; a 10% back-off after two stalled sessions; bodyweight moves "
        "get more reps, then a harder version, never added weight). Use for 'what should I bench next time?'.",
        obj_schema({"exercise": {"type": "string", "minLength": 2}}, ["exercise"]),
        lift_next, category="health"))
