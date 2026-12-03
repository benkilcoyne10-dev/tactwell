"""Garmin strength sets into the lift log.

Garmin keeps a per-set list for each Strength Training activity (``get_activity_exercise_sets``): the active and rest
sets in order, each with Garmin's ranked guesses at the exercise, the reps, the weight in grams and how long it took.
Every set is kept as Garmin sent it (``garmin_sets``, rest sets and 0-rep blips included). The real ones (active, one
rep or more) go into the lift log keyed by (activity id, set order), so a re-sync updates a set instead of adding it
twice. A set Garmin couldn't name goes in as "unlabeled" until the user says the order ("push-ups, air squats, ...") and
Basil maps it on; his names win over Garmin's from then on. Plain code: the Garmin calls are the sync job's.
"""
from __future__ import annotations

import functools
import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

from ..cos.lifts import UNLABELED, norm_exercise, plural_word, set_text

log = logging.getLogger(__name__)

GRAMS_PER_LB = 453.59237
STRENGTH_TYPES = frozenset({"strength_training"})
FRESH_S = 12 * 3600  # a workout that started longer ago than this lands quietly (a backfill, a first sync)
SKIP = frozenset({"skip", "same", "keep", "?", "-", "garmin", "pass"})  # in the user's order: leave this set's name alone
# the last word of a Garmin exercise name that's counted in reps, so it reads the way he says it ("push-ups")
COUNTED = frozenset({"raise", "curl", "crunch", "lunge", "squat", "row", "fly", "flye", "shrug", "extension",
                     "swing", "chop", "plank", "burpee", "dip", "thrust", "bridge", "kickback", "jack", "climber",
                     "twist", "pulldown", "pushdown", "pullover", "rollout", "kick", "hop", "jump", "slam", "toss",
                     "throw", "walkout", "inchworm", "crawl", "circle", "rotation", "deadbug", "superman", "skater"})

SCHEMA = """
CREATE TABLE IF NOT EXISTS garmin_activities(
    activity_id INTEGER PRIMARY KEY,
    day TEXT NOT NULL,
    start TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT '',
    type_key TEXT NOT NULL DEFAULT '',
    duration_min REAL,
    started_at REAL,
    first_seen REAL NOT NULL,
    summary_key TEXT NOT NULL DEFAULT '',     -- Garmin's list summary (sets, reps, categories): it moves when details land
    summary_active INTEGER NOT NULL DEFAULT 0,
    sets_key TEXT NOT NULL DEFAULT '',        -- the last set list pulled, to tell when two pulls agree
    sets_total INTEGER NOT NULL DEFAULT 0,
    sets_active INTEGER NOT NULL DEFAULT 0,
    sets_real INTEGER NOT NULL DEFAULT 0,
    sets_unlabeled INTEGER NOT NULL DEFAULT 0,
    imported_at REAL,
    settle_until REAL NOT NULL DEFAULT 0,     -- re-check every 2 min until then (a new activity's details post late)
    same_checks INTEGER NOT NULL DEFAULT 0,
    notified_at REAL
);
CREATE TABLE IF NOT EXISTS garmin_sets(
    activity_id INTEGER NOT NULL,
    set_order INTEGER NOT NULL,
    kind TEXT NOT NULL,                       -- active | rest
    category TEXT NOT NULL DEFAULT '',        -- Garmin's best guess: PUSH_UP, UNKNOWN, ...
    garmin_name TEXT NOT NULL DEFAULT '',     -- and its variant, when it gave one (AIR_SQUAT)
    exercise TEXT NOT NULL DEFAULT '',        -- what the lift log calls it ('' for rest)
    reps INTEGER,
    weight_lb REAL,
    duration_s REAL,
    started_at REAL,
    PRIMARY KEY(activity_id, set_order)
);
"""


# ---------------------------------------------------------------------- parsing (pure)
def _int(value: Any) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _round1(value: Any) -> float | None:
    try:
        return round(float(value), 1) if value is not None else None
    except (TypeError, ValueError):
        return None


_STAMP = re.compile(r"(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})")


def utc_epoch(text: Any) -> float | None:
    """Garmin's GMT stamps ("2026-11-28T19:44:31.0", "2026-11-28 19:44:31") as epoch seconds."""
    m = _STAMP.match(str(text or ""))
    if not m:
        return None
    return datetime.strptime(f"{m[1]} {m[2]}", "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp()


def weight_lb(grams: Any) -> float:
    """Garmin's weight is in grams: to pounds, to the nearest half pound (6812 g is the 15 lb dumbbell)."""
    try:
        g = float(grams or 0)
    except (TypeError, ValueError):
        return 0.0
    return round(g / GRAMS_PER_LB * 2) / 2 if g > 0 else 0.0


@functools.lru_cache(maxsize=1)
def _catalog() -> dict[tuple[str, str], str]:
    """Garmin's own display names ("Push-up", "Air Squat") from garminconnect's exercise catalog."""
    try:
        from garminconnect.exercises import EXERCISES  # type: ignore[import-not-found]
    except Exception:  # noqa: BLE001  (an older garminconnect, or none: the enum names stand in)
        return {}
    return {(e["category"], e["exercise"]): e["name"] for e in EXERCISES}


def _plural(display: str) -> str:
    words = display.lower().split(" ")
    last = words[-1]
    if (last.endswith("-up") and last != "warm-up") or last in COUNTED:
        words[-1] = plural_word(last)
    return " ".join(words)


def exercise_name(category: str, name: str = "") -> str:
    """What the lift log calls a Garmin exercise: PUSH_UP -> "push-ups", SQUAT/AIR_SQUAT -> "air squats",
    BENCH_PRESS -> "bench press", UNKNOWN -> "unlabeled"."""
    category, name = (category or "").upper(), (name or "").upper()
    if not category or category == "UNKNOWN":
        return UNLABELED
    cat = _catalog()
    if name:
        display = cat.get((category, name)) or _readable(name)
    else:
        display = cat.get((category, category)) or cat.get((category, "")) or _readable(category)
    return norm_exercise(_plural(display))


def _readable(enum: str) -> str:
    """PUSH_UP -> "Push-Up" when the catalog doesn't know it (an older garminconnect)."""
    return re.sub(r"_UP\b", "-UP", enum).replace("_", " ").title()


def _best(exercises: Any) -> dict[str, Any]:
    """Garmin's most likely exercise for a set (the first listed wins a tie)."""
    cands = [e for e in exercises or [] if isinstance(e, dict)]
    return max(cands, key=lambda e: float(e.get("probability") or 0)) if cands else {}


def parse_sets(payload: Any) -> list[dict[str, Any]]:
    """Garmin's exerciseSets as plain rows in order (1-based), rest sets and 0-rep blips included; ``real`` marks
    the ones that go into the lift log."""
    raw = payload.get("exerciseSets") if isinstance(payload, dict) else payload
    items = [s for s in raw or [] if isinstance(s, dict)]
    items.sort(key=lambda s: (_int(s.get("messageIndex")) is None, _int(s.get("messageIndex")) or 0))
    rows = []
    for order, s in enumerate(items, start=1):
        rest = str(s.get("setType") or "").upper() == "REST"
        guess = {} if rest else _best(s.get("exercises"))
        category = str(guess.get("category") or "").upper()
        sub = str(guess.get("name") or "").upper()
        reps = _int(s.get("repetitionCount"))
        rows.append({"order": order, "kind": "rest" if rest else "active", "category": category, "garmin_name": sub,
                     "exercise": "" if rest else exercise_name(category, sub), "reps": reps,
                     "weight_lb": None if rest else weight_lb(s.get("weight")),
                     "duration_s": _round1(s.get("duration")), "started_at": utc_epoch(s.get("startTime")),
                     "real": not rest and (reps or 0) > 0})
    return rows


def tally(rows: list[dict[str, Any]]) -> dict[str, int]:
    real = [r for r in rows if r["real"]]
    return {"total": len(rows), "active": sum(1 for r in rows if r["kind"] == "active"), "real": len(real),
            "unlabeled": sum(1 for r in real if r["exercise"] == UNLABELED), "reps": sum(r["reps"] or 0 for r in real)}


def _digest(value: Any) -> str:
    return hashlib.sha1(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:16]


def sets_key(rows: list[dict[str, Any]]) -> str:
    return _digest([(r["order"], r["kind"], r["category"], r["garmin_name"], r["reps"], r["weight_lb"]) for r in rows])


def summary_key(act: dict[str, Any]) -> str:
    """Garmin's list summary of an activity: it moves when late details land or the user edits the workout."""
    summary = sorted((str(s.get("category")), s.get("reps"), s.get("sets"))
                     for s in act.get("summarizedExerciseSets") or [] if isinstance(s, dict))
    return _digest([round(float(act.get("duration") or 0)), act.get("averageHR"), act.get("calories"),
                    act.get("activeSets"), act.get("totalSets"), act.get("totalReps"), summary])


def type_key(act: dict[str, Any]) -> str:
    return str((act.get("activityType") or {}).get("typeKey") or "")


def clock_text(hhmm: str) -> str:
    """'13:44' -> '1:44 PM'."""
    try:
        h, m = (int(p) for p in hhmm.split(":")[:2])
    except (ValueError, AttributeError):
        return hhmm or ""
    return f"{h % 12 or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"


# ---------------------------------------------------------------------- The user's order
_SPLIT = re.compile(r"\s*(?:[,;\n]|\s+and then\s+|\s+then\s+|->|→)\s*", re.I)
_REPEAT = re.compile(r"^(?P<name>.+?)\s*[x×]\s*(?P<n>\d{1,2})$", re.I)
_NUMBERED = re.compile(r"^\(?\d{1,2}[.)]\s+")


def parse_order(text: str) -> list[str]:
    """'push-ups, air squats x2, then crunches' -> ['push-ups', 'air squats', 'air squats', 'crunches']."""
    out: list[str] = []
    for part in _SPLIT.split(text or ""):
        part = _NUMBERED.sub("", part.strip()).strip(" .")
        part = re.sub(r"^(?:and|then)\s+", "", part, flags=re.I).strip()
        if not part:
            continue
        n = 1
        m = _REPEAT.match(part)
        if m and 1 <= int(m["n"]) <= 20:
            part, n = m["name"].strip(), int(m["n"])
        out.extend([part] * n)
    return out


def by_exercise(rows: list[dict[str, Any]]) -> dict[str, list[str]]:
    """{"push-ups": ["12 reps", ...], "prone y raises": ["15×15", ...]} in the order he did them."""
    out: dict[str, list[str]] = {}
    for r in rows:
        out.setdefault(r["exercise"], []).append(set_text(r))
    return out


# ---------------------------------------------------------------------- the store
class GarminStrength:
    """The per-set store, the lift-log import and the user's "here's the order" mapping."""

    def __init__(self, db: Any, lifts: Any) -> None:
        self.db = db
        self.lifts = lifts
        db.conn.executescript(SCHEMA)

    def _row(self, activity_id: int) -> dict[str, Any] | None:
        return self.db.one("SELECT * FROM garmin_activities WHERE activity_id=?", (int(activity_id),))

    # -------------------------------------------------- the sync job's side
    def note(self, act: dict[str, Any], now: float, settle_s: float) -> dict[str, Any] | None:
        """Record an activity from Garmin's list; its row with "new" and "changed" flags (None without an id). A new
        one that started recently opens a re-check window: Garmin posts the summary before the sets."""
        aid = _int(act.get("activityId"))
        if aid is None or aid <= 0:
            return None
        stamp = str(act.get("startTimeLocal") or "")
        started = utc_epoch(act.get("startTimeGMT"))
        values = {"day": stamp[:10], "start": stamp[11:16], "kind": type_key(act).replace("_", " ").title() or "Workout",
                  "type_key": type_key(act), "duration_min": round((act.get("duration") or 0) / 60, 1) or None,
                  "started_at": started, "summary_key": summary_key(act),
                  "summary_active": _int(act.get("activeSets")) or 0}
        row = self._row(aid)
        if row is None:
            recent = started is not None and now - started <= FRESH_S
            self.db.execute(
                "INSERT INTO garmin_activities(activity_id, day, start, kind, type_key, duration_min, started_at, "
                "first_seen, summary_key, summary_active, settle_until) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (aid, values["day"], values["start"], values["kind"], values["type_key"], values["duration_min"],
                 started, now, values["summary_key"], values["summary_active"], now + settle_s if recent else 0.0))
            return {**(self._row(aid) or {}), "new": True, "changed": True}
        key = values.pop("summary_key")
        changed = key != row["summary_key"]
        # the new summary key is saved by import_sets: a failed set pull leaves it "changed" for the next round
        self.db.execute("UPDATE garmin_activities SET day=?, start=?, kind=?, type_key=?, duration_min=?, "
                        "started_at=?, summary_active=? WHERE activity_id=?", (*values.values(), aid))
        return {**(self._row(aid) or {}), "summary_key": key, "new": False, "changed": changed}

    def wants_sets(self, row: dict[str, Any], now: float) -> bool:
        """Pull the set list: a strength activity never pulled, one Garmin's summary changed for, one whose summary
        lists more sets than came back, or a new one still inside its window that two pulls haven't agreed on."""
        if row.get("type_key") not in STRENGTH_TYPES:
            return False
        if not row.get("imported_at") or row.get("changed"):
            return True
        if int(row.get("summary_active") or 0) > int(row.get("sets_active") or 0):
            return True
        return now < float(row.get("settle_until") or 0) and int(row.get("same_checks") or 0) < 1

    def unpulled(self, limit: int) -> list[dict[str, Any]]:
        """Strength sessions on file whose sets were never pulled (from the six-week list), newest first."""
        return self.db.query(f"SELECT * FROM garmin_activities WHERE type_key IN "
                             f"({','.join('?' * len(STRENGTH_TYPES))}) AND imported_at IS NULL "
                             "ORDER BY started_at DESC LIMIT ?", (*sorted(STRENGTH_TYPES), int(limit)))

    def settling(self, now: float) -> bool:
        """A new activity is inside its 20-minute re-check window."""
        row = self.db.one("SELECT COUNT(*) AS n FROM garmin_activities WHERE settle_until > ?", (now,))
        return bool(row and row["n"])

    def import_sets(self, row: dict[str, Any], payload: Any, now: float) -> dict[str, Any]:
        """Store one pull of an activity's sets and write the real ones into the lift log."""
        aid = int(row["activity_id"])
        rows = parse_sets(payload)
        counts = tally(rows)
        key = sets_key(rows)
        on_file = self.db.one("SELECT COUNT(*) AS n FROM lift_sets WHERE garmin_activity_id=?", (aid,))
        unchanged = key == row.get("sets_key") and int(on_file["n"] if on_file else 0) == counts["real"]
        if rows and not unchanged:  # an empty answer is details not posted yet: what's on file stays
            self.db.execute("DELETE FROM garmin_sets WHERE activity_id=?", (aid,))
            for r in rows:
                self.db.execute(
                    "INSERT INTO garmin_sets(activity_id, set_order, kind, category, garmin_name, exercise, reps, "
                    "weight_lb, duration_s, started_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (aid, r["order"], r["kind"], r["category"], r["garmin_name"], r["exercise"], r["reps"],
                     r["weight_lb"], r["duration_s"], r["started_at"]))
            base = float(row.get("started_at") or now)
            real = [r for r in rows if r["real"]]
            if real:
                self.lifts.realign_garmin(aid, {r["order"]: r["started_at"] for r in real})
            for r in real:
                label = "/".join(p for p in (r["category"], r["garmin_name"]) if p)
                self.lifts.upsert_garmin(aid, r["order"], row["day"], r["exercise"], int(r["reps"]),
                                         r["weight_lb"] or 0.0, r["started_at"] or base + r["order"], label,
                                         r["duration_s"])
            self.lifts.prune_garmin(aid, [r["order"] for r in real])
        same = bool(rows) and bool(row.get("imported_at")) and key == row.get("sets_key")
        unlabeled = self._unlabeled(aid) if rows else int(row.get("sets_unlabeled") or 0)
        self.db.execute("UPDATE garmin_activities SET sets_key=?, sets_total=?, sets_active=?, sets_real=?, "
                        "sets_unlabeled=?, imported_at=?, same_checks=?, summary_key=? WHERE activity_id=?",
                        (key if rows else row.get("sets_key") or "", counts["total"] or row.get("sets_total") or 0,
                         counts["active"] or row.get("sets_active") or 0, counts["real"] or row.get("sets_real") or 0,
                         unlabeled, now, int(row.get("same_checks") or 0) + 1 if same else 0,
                         row.get("summary_key"), aid))
        log.info("Garmin strength %s: %d sets (%d real, %d unlabeled)%s", aid, counts["total"], counts["real"],
                 unlabeled, " unchanged" if same else "")
        return {"activity_id": aid, "day": row.get("day"), "start": row.get("start"), **counts,
                "unlabeled": unlabeled, "same": same}

    def _unlabeled(self, activity_id: int) -> int:
        row = self.db.one("SELECT COUNT(*) AS n FROM lift_sets WHERE garmin_activity_id=? AND exercise=?",
                          (int(activity_id), UNLABELED))
        return int(row["n"]) if row else 0

    def to_announce(self, now: float) -> list[dict[str, Any]]:
        """Fresh strength sessions with sets on file that two pulls agreed on (or whose window ran out), not yet
        announced. Older ones (a first sync, a backfill) land quietly."""
        rows = self.db.query("SELECT * FROM garmin_activities WHERE notified_at IS NULL AND sets_real > 0 AND "
                             f"type_key IN ({','.join('?' * len(STRENGTH_TYPES))}) AND started_at >= ? "
                             "ORDER BY started_at", (*sorted(STRENGTH_TYPES), now - FRESH_S))
        return [r for r in rows if int(r["same_checks"] or 0) >= 1 or now >= float(r["settle_until"] or 0)]

    def mark_announced(self, activity_id: int, now: float) -> None:
        self.db.execute("UPDATE garmin_activities SET notified_at=? WHERE activity_id=?", (now, int(activity_id)))

    @staticmethod
    def announcement(row: dict[str, Any]) -> str:
        """"Strength session (1:44 PM, 21 min) synced: 15 sets, 8 unlabeled. Say the order and I'll label them.\""""
        bits = [clock_text(row.get("start") or "")]
        if row.get("duration_min"):
            bits.append(f"{round(float(row['duration_min']))} min")
        when = ", ".join(b for b in bits if b)
        text = f"Strength session ({when}) synced: {row['sets_real']} sets" if when else \
            f"Strength session synced: {row['sets_real']} sets"
        if row.get("sets_unlabeled"):
            return text + f", {row['sets_unlabeled']} unlabeled. Say the order and I'll label them."
        return text + "."

    # -------------------------------------------------- The user's side
    def pick(self, activity_id: int | None = None, day: str | None = None) -> dict[str, Any] | None:
        """The workout he means: by id, the latest on a day, or the latest strength session on file."""
        if activity_id:
            return self._row(int(activity_id))
        sql = (f"SELECT * FROM garmin_activities WHERE type_key IN ({','.join('?' * len(STRENGTH_TYPES))}) "
               "AND sets_real > 0")
        args: list[Any] = sorted(STRENGTH_TYPES)
        if day:
            sql += " AND day=?"
            args.append(day)
        return self.db.one(sql + " ORDER BY started_at DESC, activity_id DESC LIMIT 1", args)

    def workout(self, activity_id: int | None = None, day: str | None = None) -> dict[str, Any] | None:
        """One session as the lift log has it: each real set in order, with Garmin's own label beside it."""
        row = self.pick(activity_id, day)
        if row is None:
            return None
        sets = self.lifts.garmin_sets(row["activity_id"])
        raw = self.db.one("SELECT SUM(kind='rest') AS rest, SUM(kind='active' AND COALESCE(reps, 0)=0) AS blips "
                          "FROM garmin_sets WHERE activity_id=?", (row["activity_id"],)) or {}
        return {"activity_id": row["activity_id"], "day": row["day"], "start": clock_text(row["start"]),
                "minutes": row["duration_min"], "sets": [{"set": i, "exercise": s["exercise"], "reps": s["reps"],
                                                          "weight_lb": s["weight"], "garmin": s["garmin_label"]}
                                                         for i, s in enumerate(sets, start=1)],
                "unlabeled": sum(1 for s in sets if s["exercise"] == UNLABELED),
                "rest_sets": int(raw.get("rest") or 0), "skipped_zero_rep": int(raw.get("blips") or 0),
                "by_exercise": by_exercise(sets)}

    def label(self, order: str, activity_id: int | None = None, day: str | None = None,
              preview: bool = False) -> dict[str, Any]:
        """Map the user's exercise order onto a workout: all of its sets in order, or just the unlabeled ones in order.
        "skip" keeps a set's name. His names win over Garmin's on every later sync."""
        names = parse_order(order)
        if not names:
            return {"error": "Say the exercises in order, separated by commas."}
        row = self.pick(activity_id, day)
        if row is None:
            return {"error": "There's no Garmin strength workout in the lift log yet."}
        sets = self.lifts.garmin_sets(row["activity_id"])
        unlabeled = [s for s in sets if s["exercise"] == UNLABELED]
        when = f"{clock_text(row['start'])} workout" if row.get("start") else "workout"
        if len(names) == len(sets):
            targets, mode = sets, "all"
        elif unlabeled and len(names) == len(unlabeled):
            targets, mode = unlabeled, "unlabeled"
        else:
            need = f"all {len(sets)} in order" + (f", or the {len(unlabeled)} unlabeled ones in order" if unlabeled else "")
            return {"error": f"That's {len(names)} names; the {when} has {len(sets)} sets ({len(unlabeled)} "
                             f"unlabeled). Give {need}.", "activity_id": row["activity_id"],
                    "sets": [f"{i}. {s['exercise']} {set_text(s)}" for i, s in enumerate(sets, start=1)]}
        plan: dict[int, str] = {}
        changed: list[dict[str, Any]] = []
        for s, name in zip(targets, names):
            new = norm_exercise(name)
            if new in SKIP or len(new) < 2:
                continue
            plan[int(s["set_order"])] = new
            if new != s["exercise"]:
                changed.append({"set_order": s["set_order"], "was": s["exercise"], "now": new})
        if plan and not preview:
            self.lifts.name_garmin_sets(row["activity_id"], plan)
            self.db.execute("UPDATE garmin_activities SET sets_unlabeled=? WHERE activity_id=?",
                            (self._unlabeled(row["activity_id"]), row["activity_id"]))
        after = [{**s, "exercise": plan.get(int(s["set_order"]), s["exercise"])} for s in sets]
        return {"activity_id": row["activity_id"], "day": row["day"], "start": clock_text(row["start"]), "mode": mode,
                "preview": preview, "named": len([c for c in changed if c["was"] == UNLABELED]),
                "renamed": [{"was": c["was"], "now": c["now"]} for c in changed if c["was"] != UNLABELED],
                "unlabeled_left": sum(1 for s in after if s["exercise"] == UNLABELED),
                "by_exercise": by_exercise(after)}


def register_garmin_strength_tools(registry: Any, strength: GarminStrength) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    pick = {"day": {"type": "string", "description": "YYYY-MM-DD; default the latest session"},
            "activity_id": {"type": "integer", "minimum": 1}}

    async def garmin_workout(a: dict[str, Any], c: Any) -> Any:
        out = strength.workout(a.get("activity_id"), a.get("day"))
        return out or {"note": "No Garmin strength workout with sets in the lift log yet; say so."}

    async def label_workout_sets(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "") not in PERSON_SOURCES:  # only the user names his own sets
            return {"error": "sets are only labeled from the user's own conversation"}
        return strength.label(a["order"], a.get("activity_id"), a.get("day"), bool(a.get("preview")))

    registry.register(Tool(
        "garmin_workout", "the user's latest Garmin strength workout (or one day's) as the lift log has it: each set in "
        "order with the exercise ('unlabeled' where Garmin couldn't tell), reps and weight in lb. For 'what did I do "
        "in the gym today?' or before labeling.", obj_schema(pick), garmin_workout, category="health"))
    registry.register(Tool(
        "label_workout_sets", "Name the sets of the user's Garmin strength workout from the exercise order he says "
        "('push-ups, air squats, push-ups, ...'; 'air squats x2' repeats): every set in order, or only the "
        "unlabeled ones in order; 'skip' keeps a set's name. Saves to the lift log, and later syncs keep his names. "
        "Reply with what got named, in a few words.",
        obj_schema({"order": {"type": "string", "minLength": 2, "maxLength": 2000}, **pick,
                    "preview": {"type": "boolean", "description": "show the mapping without saving it"}}, ["order"]),
        label_workout_sets, category="health"))
