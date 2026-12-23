"""Workouts logged by voice, with a confirm step (the fitness pack's core job). Off unless BASIL_TRAINING_LOG=on.

"bench 185 for 3 sets of 5", said or typed, is read into exercise, weight, sets and reps and held as a draft.
Nothing is saved until the draft is confirmed: one tap on the Gym page (the numbers can be changed first) or "yes"
within a few minutes. On confirm the sets go into the lift log, a new best (heaviest weight or estimated one-rep
max) is marked, and a rest timer starts. All of it is local: no wearable, no account, no network.

The switch is read each time, so turning the pack on or off needs no restart. Drafts live in memory on purpose: a
draft is not saved data, and a restart drops it.
"""
from __future__ import annotations

import asyncio
import itertools
import os
import re
from datetime import timedelta
from typing import Any, Mapping

from aiohttp import web

from ..cos.lifts import name_variants, norm_exercise
from ..cos.strengthtargets import e1rm
from .fitlog import CANT_READ, CARDIO, describe, parse_workout, spell_to_digits, uneven_sets

ENV = "BASIL_TRAINING_LOG"
VOICE_WINDOW_S = 180  # "yes" only answers a draft this fresh; after that it is a tap on the Gym page
KEEP = 5  # drafts held at once; the oldest goes first
REST_HEAVY_S, REST_S = 180, 90  # sets of 6 or fewer with weight get the long rest
REST_LABEL = "Rest"
OFF = "Workout logging by voice is off."

# every name a lift goes by -> the one name it is filed under
LIFTS: dict[str, tuple[str, ...]] = {
    "bench press": ("bench", "barbell bench", "barbell bench press", "flat bench", "flat bench press"),
    "incline bench press": ("incline bench", "incline press", "incline barbell bench"),
    "squat": ("squats", "back squat", "back squats", "barbell squat", "barbell squats"),
    "front squat": ("front squats",),
    "deadlift": ("deadlifts", "dead lift", "dead lifts", "barbell deadlift", "conventional deadlift"),
    "romanian deadlift": ("romanian deadlifts", "rdl", "rdls"),
    "overhead press": ("ohp", "shoulder press", "military press", "barbell overhead press", "standing press"),
    "barbell row": ("barbell rows", "bent over row", "bent over rows", "bent-over row", "bent-over rows"),
    "pull-ups": ("pull-up", "pull ups", "pull up", "pullups", "pullup"),
    "chin-ups": ("chin-up", "chin ups", "chin up", "chinups", "chinup"),
    "push-ups": ("push-up", "push ups", "push up", "pushups", "pushup"),
    "dips": ("dip",),
    "bicep curl": ("bicep curls", "biceps curl", "biceps curls", "curls", "curl"),
    "lat pulldown": ("lat pulldowns", "lat pull down", "lat pull downs", "pulldown", "pulldowns"),
    "hip thrust": ("hip thrusts", "barbell hip thrust"),
    "leg press": (),
    "lunges": ("lunge",),
}
_FILED = {alias: name for name, aliases in LIFTS.items() for alias in (name, *aliases)}

_NUM = r"(\d+(?:\.\d+)?)"
_UNIT = r"(\s*(?:kgs?|kilos?|kilograms?|lbs?|pounds?))?"
# "185 for 3 sets of 5", "185 3 by 5" -> "3x5 at 185": the weight-first order the lift log's reader doesn't take
_WEIGHT_SETS_REPS = re.compile(rf"{_NUM}{_UNIT}\s*,?\s+(?:for\s+)?(\d{{1,2}})\s*(?:sets?\s*(?:of|x)?|x|by)\s*(\d{{1,3}})"
                               r"(?:\s*reps?)?$")
# "185 for 5 reps for 3 sets" -> "3x5 at 185"
_WEIGHT_REPS_SETS = re.compile(rf"{_NUM}{_UNIT}\s+(?:for|x)\s+(\d{{1,3}})(?:\s*reps?)?\s*,?\s*(?:(?:for|x|and)\s+)?(\d{{1,2}})"
                               r"\s*sets?$")
_SAID_LOG = re.compile(r"^(?:log|logged|i did|i hit|i just did|just did|add)\b", re.I)
_YES = re.compile(r"(?:yes|yeah|yep|yup|correct|confirm|save it|log it|that's right|looks good|yes,? (?:save|log) it)", re.I)
_UNDO = re.compile(r"(?:undo|scratch|take back|remove|delete) (?:that|the|my)(?: last)? (?:set|lift)", re.I)
_NO = re.compile(r"(?:no|nope|cancel(?: that| it)?|never ?mind|scratch that|drop it|don't (?:save|log) (?:it|that))", re.I)


def enabled(env: Mapping[str, Any] | None = None) -> bool:
    value = (env if env is not None else os.environ).get(ENV, "")
    return str(value).strip().lower() in ("1", "on", "yes", "true")


def filed_as(name: str) -> str:
    """bench, bench press and barbell bench are one lift. A name not in the list is kept as said."""
    n = norm_exercise(name)
    return _FILED.get(n, n)


def names_for(name: str) -> tuple[str, ...]:
    """Every name the lift may already be saved under, so sets logged as "bench" count toward bench press."""
    filed = filed_as(name)
    return tuple(sorted({v for n in (filed, *LIFTS.get(filed, ())) for v in name_variants(n)}))


def read(text: str) -> dict[str, Any] | None:
    """One line as an entry (fitlog.parse_workout's shape) with the lift's filed name, or None. Saves nothing."""
    raw = " ".join(str(text or "").split())
    line = spell_to_digits(raw.lower().replace("×", "x")).strip(" .!?")
    line = _WEIGHT_SETS_REPS.sub(r"\3x\4 at \1\2", line)
    line = _WEIGHT_REPS_SETS.sub(r"\4x\3 at \1\2", line)
    entry = parse_workout(line)
    if entry is None:
        return None
    entry["raw"] = raw
    if entry["kind"] == "strength":
        entry["exercise"] = filed_as(entry["exercise"])
    return entry


def _sure(text: str, entry: dict[str, Any]) -> bool:
    """Is this plainly a workout line? Only then is it answered without the model."""
    if entry["kind"] == "strength":
        return entry["exercise"] in LIFTS or bool(_SAID_LOG.match(text))
    words = re.findall(r"[a-z]+", text.lower())
    return entry["kind"] == "cardio" and bool(words) and (words[0] in CARDIO or (words[0] == "i" and words[1:2] and words[1] in CARDIO))


def _g(x: float) -> str:
    return f"{x:g}"


def spoken(entry: dict[str, Any]) -> str:
    """The entry as it is read back: 'bench press, 3 sets of 5 at 185 pounds'."""
    if entry["kind"] != "strength":
        return describe(entry)
    sets, reps, weight = int(entry.get("sets") or 1), int(entry["reps"]), float(entry.get("weight_lb") or 0)
    if several := entry.get("reps_list"):
        count = f"{', '.join(map(str, several[:-1]))} and {several[-1]}" if len(several) > 1 else f"{several[0]} reps"
        return f"{entry['exercise']}, {count}" + (f" at {_g(weight)} pounds" if weight else "")
    count = f"{sets} sets of {reps}" if sets > 1 else f"{reps} rep{'' if reps == 1 else 's'}"
    return f"{entry['exercise']}, {count}" + (f" at {_g(weight)} pounds" if weight else "")


def _span(seconds: int) -> str:
    minutes, rest = divmod(int(seconds), 60)
    return f"{minutes} minute{'' if minutes == 1 else 's'}" if not rest else f"{seconds} seconds"


class WorkoutDrafts:
    """The held lines, and what happens when one is confirmed. ``workouts`` is fitlog.WorkoutLog (it does the
    saving); ``reminders`` runs the rest timer; ``bus`` tells the screen to look again."""

    def __init__(self, workouts: Any, reminders: Any = None, clock: Any = None, bus: Any = None) -> None:
        self.workouts, self.reminders, self.bus = workouts, reminders, bus
        self.clock = clock or workouts.clock
        self.items: list[dict[str, Any]] = []  # newest last
        self.last: dict[str, Any] | None = None  # what the last confirm saved, for the Gym page
        self._ids = itertools.count(1)
        self._rest_id: int | None = None
        self.plan: Any = None  # cos/trainplan.TrainingPlan: names, weights and rest from the plan, and what comes next

    def on(self) -> bool:
        return enabled()

    # ------------------------------------------------------------------ drafts
    def _tell(self, topic: str) -> None:
        if self.bus is None:
            return
        try:
            asyncio.get_running_loop()
        except RuntimeError:  # no loop running (a plain call): there is no screen to tell
            return
        self.bus.spawn(self.bus.publish(topic, {}))  # the bus keeps the task until it is done

    def hold(self, entry: dict[str, Any], heard: str = "") -> dict[str, Any]:
        """Keep an entry as a draft. Saves nothing. The answer has the same shape WorkoutLog.log gives."""
        entry = dict(entry)
        if entry["kind"] == "strength":
            entry = self._planned(entry)
            if entry.get("weight_lb") is None:
                return {"logged": False, "heard": heard, "say": f"What weight was that {entry['exercise']}? Say it like \"{entry['exercise']} 40 for 8, 8, 7\". "
                                                               "Nothing is saved yet."}
        draft = {"id": next(self._ids), "at": self.clock.now().timestamp(), "entry": entry, "text": self._text(entry)}
        self.items = [*self.items, draft][-KEEP:]
        self._tell("gym.draft")
        return {"logged": False, "draft": draft["id"], "heard": heard or entry.get("raw", ""),
                "say": f"I heard {draft['text']}. Nothing is saved yet. Say yes to save it, or change it on the Workouts page."}

    @staticmethod
    def _text(entry: dict[str, Any]) -> str:
        return (f"{entry['client']}: " if entry.get("client") else "") + spoken(entry)

    def _planned(self, entry: dict[str, Any]) -> dict[str, Any]:
        """The lift under its name in the plan, with the plan's weight when none was said. A set of the person the user coaches
        only counts for them when they were named."""
        found = self.plan.lift(entry["exercise"]) if self.plan is not None else None
        if found is None or found[1] != entry.get("client", ""):
            return {**entry, "exercise": filed_as(entry["exercise"])}
        weight = entry.get("weight_lb") or self.plan.weight(found[0])
        return {**entry, "exercise": found[0], "weight_lb": weight}

    def _read(self, text: str) -> dict[str, Any] | None:
        """``read``, which also knows whose set it is and takes "bench 5, 5, 4" when the plan has the weight."""
        client, line = self.plan.whose(text) if self.plan is not None else ("", text)
        entry = read(line)
        if entry is None and self.plan is not None and (entry := uneven_sets(line)) and self.plan.lift(entry["exercise"]) is None:
            entry = None
        return {**entry, "raw": " ".join(str(text).split()), **({"client": client} if client else {})} if entry else None

    def propose(self, text: str) -> dict[str, Any]:
        entry = self._read(text)
        if entry is None:
            heard = " ".join(str(text).split())[:160]
            return {"logged": False, "heard": heard, "say": f'I heard "{heard}" and couldn\'t read a workout in it. '
                                                           f"Nothing was saved. {CANT_READ}"}
        return self.hold(entry, entry["raw"][:160])

    def _find(self, draft_id: int) -> dict[str, Any]:
        for draft in self.items:
            if draft["id"] == int(draft_id):
                return draft
        raise LookupError("That draft is gone. Nothing was saved.")

    def discard(self, draft_id: int) -> None:
        draft = self._find(draft_id)
        self.items = [d for d in self.items if d is not draft]
        self._tell("gym.draft")

    def drop_fresh(self) -> None:
        """Let go of the line just read back: it was misread, and the right one is on its way."""
        fresh = self._fresh()
        if fresh:
            self.discard(fresh["id"])

    def _fresh(self) -> dict[str, Any] | None:
        now = self.clock.now().timestamp()
        return self.items[-1] if self.items and now - self.items[-1]["at"] <= VOICE_WINDOW_S else None

    # ------------------------------------------------------------------ records
    def best(self, exercise: str) -> dict[str, float] | None:
        """The heaviest weight and the highest estimated one-rep max on record for a lift, under any of its names."""
        names = names_for(exercise)
        rows = self.workouts.db.query(f"SELECT weight, reps FROM lift_sets WHERE weight>0 AND exercise IN "
                                      f"({','.join('?' * len(names))})", names)
        if not rows:
            return None
        return {"weight": max(r["weight"] for r in rows), "e1rm": max(e1rm(r["weight"], r["reps"]) for r in rows)}

    def records(self) -> list[dict[str, Any]]:
        """The best of each lift on record, heaviest first, for the Gym page."""
        rows = self.workouts.db.query("SELECT exercise, weight, reps FROM lift_sets WHERE weight>0")
        out: dict[str, dict[str, Any]] = {}
        for r in rows:
            name = filed_as(r["exercise"])
            best = out.setdefault(name, {"exercise": name, "weight": 0.0, "e1rm": 0.0})
            best["weight"] = max(best["weight"], r["weight"])
            best["e1rm"] = max(best["e1rm"], e1rm(r["weight"], r["reps"]))
        return sorted(out.values(), key=lambda b: -b["weight"])[:8]

    # ------------------------------------------------------------------ confirm
    def confirm(self, draft_id: int, changes: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Save a draft, with any numbers changed first. The draft stays if it can't be saved."""
        draft = self._find(draft_id)
        entry = dict(draft["entry"])
        strength = entry["kind"] == "strength"
        if changes and strength:
            try:
                if str(changes.get("exercise") or "").strip():
                    entry["exercise"] = filed_as(str(changes["exercise"]))
                for key, kind in (("sets", int), ("reps", int), ("weight_lb", float)):
                    if changes.get(key) not in (None, ""):
                        entry[key] = kind(changes[key])
                if changes.get("sets") not in (None, "") or changes.get("reps") not in (None, ""):
                    entry.pop("reps_list", None)  # the sets are all alike again
            except (TypeError, ValueError):
                return {"logged": False, "say": "Sets, reps and weight need to be numbers. Nothing was saved."}
        result = self._save(entry)
        if result.get("logged"):
            self.items = [d for d in self.items if d is not draft]
        return result

    def save_now(self, exercise: str, weight: Any, reps: Any) -> dict[str, Any]:
        """A lift of the plan with the numbers typed beside it on the page: the tap is the yes. Raises ValueError."""
        found = self.plan.lift(exercise)
        if found is None:
            return {"logged": False, "say": "That lift isn't in the plan. Nothing was saved."}
        counts = [int(n) for n in re.split(r"[\s,/-]+", str(reps or "").strip(" ,")) if n]
        load = float(weight) if weight not in (None, "") else self.plan.weight(found[0])
        if not counts or load is None:
            return {"logged": False, "say": "Reps are missing. Nothing was saved." if not counts else "The weight is missing. Nothing was saved."}
        return self._save({"kind": "strength", "exercise": found[0], "sets": len(counts), "reps": max(counts), "reps_list": counts,
                           "weight_lb": load, "distance_m": None, "duration_s": None, "said": "", "raw": "", "client": found[1]})

    def _save(self, entry: dict[str, Any]) -> dict[str, Any]:
        strength, client = entry["kind"] == "strength", entry.get("client", "")
        before = self.best(entry["exercise"]) if strength and not client else None
        if client:
            try:
                self.plan.add(entry["exercise"], float(entry["weight_lb"] or 0), entry.get("reps_list") or [int(entry["reps"])] * int(entry["sets"] or 1))
            except ValueError as exc:
                return {"logged": False, "say": f"Not logged: {exc}."}
            result: dict[str, Any] = {"logged": True}
        else:
            result = self.workouts.save(entry, entry.get("raw", ""), "voice")
        if not result.get("logged"):
            return result
        record = self._record(before, entry) if strength and not client else None
        rest = self._rest(entry) if strength else 0
        say = f"Saved for {client}: {spoken(entry)}." if client else f"Saved: {spoken(entry)}."
        if record and record["new"]:
            say += " " + record["text"]
        if rest:
            say += f" Rest timer: {_span(rest)}."
        if strength and self.plan is not None and (after := self.plan.after(entry["exercise"], client)):
            say += " " + after
        self.last = {"text": self._text(entry), "record": record, "rest_s": rest, "at": self.clock.now().timestamp()}
        self._tell("gym.set")
        return {**result, "say": say, "record": record, "rest_s": rest}

    @staticmethod
    def _record(before: dict[str, float] | None, entry: dict[str, Any]) -> dict[str, Any] | None:
        weight, reps = float(entry.get("weight_lb") or 0), int(entry["reps"])
        if weight <= 0:
            return None  # bodyweight sets have no weight to beat
        est = e1rm(weight, reps)
        if before is None:  # the first one sets the mark; there was nothing to beat
            return {"new": [], "first": True, "weight": weight, "e1rm": est, "text": ""}
        new = [key for key, value in (("weight", weight), ("e1rm", est)) if value > before[key]]
        text = {("weight", "e1rm"): f"New best: {_g(weight)} pounds, estimated max {round(est)}.",
                ("weight",): f"New best weight: {_g(weight)} pounds.",
                ("e1rm",): f"New best estimated max: {round(est)} pounds."}.get(tuple(new), "")
        return {"new": new, "first": False, "weight": weight, "e1rm": est, "text": text}

    def _rest(self, entry: dict[str, Any]) -> int:
        """Start the rest timer (one at a time: the earlier one is replaced). 0 when no timer service is there."""
        if self.reminders is None:
            return 0
        seconds = REST_HEAVY_S if entry.get("weight_lb") and int(entry["reps"]) <= 6 else REST_S
        if self.plan is not None:
            seconds = self.plan.rest(entry["exercise"]) or seconds
        if self._rest_id is not None:
            self.reminders.cancel(self._rest_id)
        row = self.reminders.add(REST_LABEL, self.clock.now() + timedelta(seconds=seconds), kind="timer")
        self._rest_id = int(row["id"])
        return seconds

    # ------------------------------------------------------------------ voice and typed, without the model
    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        if not person or not self.on():
            return None
        q = " ".join(str(t).split()).strip(" ,.!?")
        fresh = self._fresh()
        if fresh and _YES.fullmatch(q):
            return self.confirm(fresh["id"])["say"], "workout_log"
        if fresh and _NO.fullmatch(q):
            self.discard(fresh["id"])
            return "Dropped. Nothing was saved.", "workout_log"
        if _UNDO.fullmatch(q):
            return self.workouts.undo_last()["say"], "undo_workout"
        entry = self._read(q)
        if entry is None or not (_sure(q, entry) or entry.get("client") or (
                entry["kind"] == "strength" and self.plan is not None and self.plan.lift(entry["exercise"]))):
            return None
        return self.hold(entry, entry["raw"][:160])["say"], "workout_log"

    def page(self) -> dict[str, Any]:
        if not self.on():
            return {"on": False}
        return {"on": True, "drafts": [{"id": d["id"], "text": d["text"], **{k: d["entry"].get(k) for k in (
            "kind", "exercise", "sets", "reps", "weight_lb")}} for d in reversed(self.items)],
            "last": self.last, "records": self.records()}


def install(app: web.Application, basil: Any) -> None:
    """The Gym page's routes. Always there; each one answers "off" until the switch is on."""
    drafts: WorkoutDrafts = basil.workout_drafts
    if drafts.plan is not None:
        from ..cos.trainplan import install as install_plan

        install_plan(app, drafts.plan, drafts)

    def _json(data: Any, status: int = 200) -> web.Response:
        return web.json_response(data, status=status)

    async def _data(request: web.Request) -> dict[str, Any]:
        try:
            data = await request.json()
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    async def page(request: web.Request) -> web.Response:
        return _json(drafts.page())

    async def propose(request: web.Request) -> web.Response:
        if not drafts.on():
            return _json({"error": OFF}, 404)
        result = drafts.propose(str((await _data(request)).get("text") or ""))
        if "draft" not in result:
            return _json({"error": result["say"]}, 422)
        return _json({**result, **drafts.page()}, 201)

    async def confirm(request: web.Request) -> web.Response:
        if not drafts.on():
            return _json({"error": OFF}, 404)
        try:
            result = drafts.confirm(int(request.match_info["id"]), await _data(request))
        except LookupError as exc:
            return _json({"error": str(exc)}, 404)
        if not result.get("logged"):
            return _json({"error": result["say"]}, 422)
        return _json({**result, **drafts.page()})

    async def discard(request: web.Request) -> web.Response:
        try:
            drafts.discard(int(request.match_info["id"]))
        except LookupError as exc:
            return _json({"error": str(exc)}, 404)
        return _json(drafts.page())

    r = app.router
    r.add_get("/api/gym/log", page)
    r.add_post("/api/gym/log", propose)
    r.add_post("/api/gym/log/{id:\\d+}/confirm", confirm)
    r.add_delete("/api/gym/log/{id:\\d+}", discard)
