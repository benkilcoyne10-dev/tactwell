"""Training plans: a plan by week from a goal, training days, equipment and limits, and a next session that follows
what was really lifted. Part of the fitness pack; on this PC only, and no model is needed.

The rules below make the plan. A model may pass a request on or say the answer in its own words; it never picks a weight.
A plan is for the user or for one other person they coach. For the user, what was done is read from the lift log
(cos/lifts.py), so a set taken back there is gone here too. For somebody else the sets stay inside their plan.

How the next session is chosen (``RULE`` is the same in plain words, shown on the page and said when asked):
* Every set at the top of its rep range: one small step up, then back to the low end of the range.
* In between: the same weight, one more rep.
* A set under the low end: the same weight again. The second time in a row: about 10% off.
* A step up waits until the lift has been at its weight for a week. It is 5 lb, or 10 lb for the big leg lifts of someone used
  to lifting. If that is more than 5% of the weight (10% for someone used to lifting), three extra reps come first.
* Ten days or more without training: the first session back is about 10% lighter and a set shorter; after eight weeks 20%.
* Every fourth week is an easy one: a set shorter and about 10% lighter, and it doesn't count toward the next step.
* Pain or an injury: nothing is planned until the person says a professional cleared them.
A missed day changes nothing: sessions come in order, not by date.
These are this module's own cautious round numbers. They are general training habits, not medical advice.
"""
from __future__ import annotations

import json
import re
import time
from collections import Counter
from datetime import date, timedelta
from typing import Any

from .lifts import LOWER, MAX_REPS, MAX_WEIGHT, _fmt_w, harder_version

KEY = "training.plan"  # {"plan": the one in use, "old": the one before it}
WEEKS, FEWEST_WEEKS, MOST_WEEKS, MOST_DAYS = 8, 4, 12, 5
HISTORY_DAYS = 182
GAP_DAYS, LONG_GAP_DAYS, RETURN_DAYS = 10, 56, 28
STEP_DAYS = 6  # a week between two steps up; 6, so a session done a day early still counts
EXTRA_REPS = 3
RULE = ("When every set reaches the top of its rep range, the next time goes up one small step. In between, the weight "
        "stays and you aim for one more rep. If a set falls short of the range, the weight stays; twice in a row, it "
        "drops about 10 percent. A lift goes up once a week at most. After ten days or more away, the first session back is "
        "lighter. Every fourth week is an easy one. If something hurts, the plan stops until you've been cleared.")
NO_PLAN = ("There's no training plan yet. Say something like \"make me a training plan, three days a week, with dumbbells, "
           "to get stronger\".")

GEAR = {"b": "a barbell", "d": "dumbbells", "m": "gym machines", "r": "bands", "u": "a pull-up bar"}
GOALS: dict[str, tuple[str, tuple[int, int, int, int], tuple[int, int, int, int]]] = {
    # goal -> (in words, main lifts, smaller lifts); each: sets, low reps, high reps, seconds of rest
    "strength": ("get stronger", (4, 4, 6, 180), (3, 8, 10, 90)),
    "muscle": ("build muscle", (4, 6, 10, 120), (3, 10, 15, 75)),
    "general": ("stay fit", (3, 8, 12, 90), (2, 10, 15, 60)),
    "endurance": ("build stamina", (3, 12, 15, 60), (2, 15, 20, 45)),
}
MAIN = ("squat", "hinge", "push", "press", "row", "down")
# movement -> (exercise, equipment it needs, what it loads or asks for). In order of choice; "skill" is not for beginners.
MOVES: dict[str, tuple[tuple[str, str, str], ...]] = {
    "squat": (("squat", "b", "knee back hip neck"), ("leg press", "m", "knee hip"), ("goblet squat", "d", "knee hip"),
              ("front squat", "b", "knee hip wrist skill"), ("band squat", "r", "knee hip"),
              ("bodyweight squat", "", "knee hip")),
    "hinge": (("romanian deadlift", "b", "back hip"), ("deadlift", "b", "back hip skill"),
              ("dumbbell romanian deadlift", "d", "back hip"), ("cable pull-through", "m", "back hip"),
              ("band good morning", "r", "back hip"), ("glute bridge", "", "")),
    "glutes": (("hip thrust", "b", "hip"), ("leg curl", "m", "knee"), ("dumbbell hip thrust", "d", "hip"),
               ("single-leg glute bridge", "", "hip skill"), ("glute bridge", "", "")),
    "single": (("split squat", "d", "knee hip balance ankle"), ("step-ups", "", "knee hip balance"),
               ("reverse lunge", "", "knee hip balance ankle")),
    "push": (("bench press", "b", "shoulder wrist elbow"), ("dumbbell bench press", "d", "shoulder elbow"),
             ("chest press machine", "m", "shoulder elbow"), ("incline dumbbell press", "d", "shoulder elbow"),
             ("band chest press", "r", "shoulder elbow"), ("incline push-ups", "", "shoulder wrist elbow"),
             ("push-ups", "", "shoulder wrist elbow")),
    "press": (("overhead press", "b", "shoulder back neck elbow"), ("dumbbell shoulder press", "d", "shoulder neck elbow"),
              ("machine shoulder press", "m", "shoulder neck elbow"), ("band shoulder press", "r", "shoulder neck elbow"),
              ("pike push-ups", "", "shoulder neck wrist elbow skill")),
    "row": (("barbell row", "b", "back"), ("cable row", "m", ""), ("dumbbell row", "d", ""), ("band row", "r", ""),
            ("backpack row", "", "")),
    "down": (("lat pulldown", "m", "shoulder"), ("pull-ups", "u", "shoulder elbow skill"), ("band pulldown", "r", "shoulder"),
             ("dumbbell pullover", "d", "shoulder"), ("floor y raise", "", "")),
    "side": (("lateral raise", "d", "shoulder neck"), ("cable lateral raise", "m", "shoulder neck"),
             ("band lateral raise", "r", "shoulder neck")),
    "curl": (("bicep curl", "d", "elbow wrist"), ("cable curl", "m", "elbow wrist"), ("band curl", "r", "elbow wrist"),
             ("barbell curl", "b", "elbow wrist")),
    "triceps": (("tricep pushdown", "m", "elbow"), ("overhead tricep extension", "d", "elbow shoulder"),
                ("band tricep pushdown", "r", "elbow"), ("close-grip push-ups", "", "elbow wrist shoulder skill")),
    "calves": (("calf raise", "", "ankle"),),
    "core": (("dead bug", "", ""), ("bird dog", "", "wrist")),
}
_FULL = (("Full body A", ("squat", "push", "row", "glutes", "core")), ("Full body B", ("hinge", "press", "down", "single", "core")),
         ("Full body C", ("squat", "push", "down", "side", "calves")))
_UPPER = (("Upper body A", ("push", "row", "press", "curl", "triceps")), ("Upper body B", ("press", "down", "push", "row", "side")))
_LOWER = (("Lower body A", ("squat", "hinge", "single", "calves", "core")), ("Lower body B", ("hinge", "squat", "glutes", "calves", "core")))
SPLITS = {1: _FULL[:1], 2: _FULL[:2], 3: _FULL, 4: (_UPPER[0], _LOWER[0], _UPPER[1], _LOWER[1]),
          5: (_UPPER[0], _LOWER[0], _FULL[1], _UPPER[1], _LOWER[1])}
# the four weeks that repeat: (sets more or fewer, reps left in you at the end of a set)
CAREFUL_WEEKS, USED_TO_IT_WEEKS = ((-1, 3), (0, 3), (0, 2), (-1, 4)), ((0, 3), (0, 2), (0, 1), (-1, 4))

# ---------------------------------------------------------------------- what was asked, in the user's own words
_COUNT = {"once": 1, "one": 1, "twice": 2, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
          "ten": 10, "twelve": 12}
_N = r"(\d{1,2}|" + "|".join(_COUNT) + ")"
_DAYS = re.compile(rf"\b{_N}[ -]?(?:days?|times|x|sessions|workouts)\b(?! old)|\b(once|twice) (?:a|per) week|\b(every ?day|daily)\b", re.I)
_WEEKS = re.compile(rf"\b{_N}[ -]weeks?\b", re.I)
_AGE = re.compile(r"\b(?:i'm|im|i am|aged?|is|he's|she's|they're) (?:about )?(\d{2})\b(?! (?:days?|weeks?|months?|lb|pounds|kilos?|kg|minutes?))"
                  r"|\b(\d{2})[- ]years?[- ]old\b", re.I)
_GOAL_WORDS = (("muscle", re.compile(r"muscle|bulk|hypertrophy|\bsize\b|\btone|bigger", re.I)),
               ("strength", re.compile(r"\bstrong|strength (?!training|plan|program|routine|workout)|\bstrength\W*$|powerlift|lift heav", re.I)),
               ("endurance", re.compile(r"enduran|stamina|conditioning|lose (?:some )?(?:weight|fat)|fat loss|weight loss|lean", re.I)),
               ("general", re.compile(r"health|\bfit\b|fitter|active|general|in shape|feel better", re.I)))
_GEAR_WORDS = (("bd", re.compile(r"home gym|garage gym|\brack\b", re.I)),
               ("bdmru", re.compile(r"(?<!home )(?<!garage )\bgym\b(?![ -](?:plan|program|routine|schedule))|full gym|all (?:the )?equipment", re.I)),
               ("b", re.compile(r"barbell", re.I)), ("d", re.compile(r"dumb ?bell|kettlebell", re.I)),
               ("m", re.compile(r"machine|cables?\b", re.I)), ("r", re.compile(r"\bbands?\b", re.I)),
               ("u", re.compile(r"pull-?up bar", re.I)))
_NO_GEAR = re.compile(r"no (?:equipment|gear|weights)|body ?weight|without (?:any )?(?:equipment|weights)|nothing at home", re.I)
PARTS = ("knee", "back", "shoulder", "elbow", "wrist", "hip", "ankle", "neck", "balance")
_BAD = (r"(?:bad|sore|hurt|hurts|hurting|injured|weak|stiff|painful|achy|aching|tight|arthritic|pain in|problems? with|trouble with|"
        r"careful with|easy on|spare|protect)")
_PART_BAD = re.compile(rf"\b{_BAD} (?:(?:my|his|her|their|the|a|an|left|right|lower|upper|both) )*(?P<a>{'|'.join(PARTS)})s?\b|"
                       rf"\b(?P<b>{'|'.join(PARTS)})s? (?:is |are |really |has )*(?:bad|sore|hurts?|pain|problems?|trouble|injury|arthritis|issues?|stiff|weak)", re.I)
# with one of these a professional comes first, and no plan is written before that
_DOCTOR_FIRST = re.compile(r"\bheart (?:condition|disease|attack|problems?|trouble|failure|surgery)|\bstroke\b|\bsurgery\b|\boperation\b|pregnan|"
                           r"chest pain|\bfaint|pass(?:ed|ing)? out|\bseizures?\b|\bcancer\b|high blood pressure|herniated|slipped disc|"
                           r"\bbroken\b|\bfractured?\b|\btorn\b", re.I)
_CLEARED_IN = re.compile(r"\bcleared\b|doctor (?:said|says) (?:it's |it is |i'm |i am )?(?:ok|okay|fine|yes)", re.I)
_USED_TO_IT = re.compile(r"\bexperienced|\badvanced|\bintermediate|(?:lifted|lifting|training|trained) (?:for|regularly|\d)", re.I)
_NEW = re.compile(r"\bbeginner|\bnew to|never (?:lifted|trained)|just starting|getting back|first time|\bolder\b|\bsenior\b|not experienced", re.I)
_WITHOUT = re.compile(r"\b(?:no|avoid|without|skip|can't do|cannot do|don't have|not)(?: any| a| the)? ([a-z][a-z -]*)", re.I)
_FOR = re.compile(r"\b(?:plan|program|routine|schedule) for (?:my )?(?:client |friend |a client named )?([a-z][a-z'-]+)\b", re.I)
_NOT_A_NAME = frozenset("me myself my us a an the beginners beginner strength muscle building getting losing home gym general health "
                        "fitness endurance stamina one two three four five six eight ten twelve once twice someone somebody at with to "
                        "dumbbells barbell bands this next training lifting today tomorrow experienced older seniors".split())
_PLAN = r"(?:training|workout|lifting|strength|exercise|gym|fitness)[ -](?:plan|program|routine|schedule)"
_BUILD = re.compile(rf"^(?:.{{0,90}}\b)?(?:build|make|create|write|design|give me|set up|start|put together|i want|i need|i'd like)\b.{{0,60}}?\b{_PLAN}\b", re.I)
_NOT_NEW = re.compile(rf"\b(?:my|the|this|our|old|current|today's|[a-z]+'s) (?:\w+ )?{_PLAN}\b", re.I)
_MINE = r"(?:my |the |this |our |today's |[a-z]+'s )?"
_TODAY = re.compile(rf"^(?:what(?:'s| is|s) {_MINE}(?:next )?(?:workout|training session|training|session)(?: (?:for )?today)?|"
                    r"what (?:should|do) i (?:train|lift|work out)(?: today)?|what am i (?:training|lifting)(?: today)?|what's next in my (?:workout|session|plan)|"
                    rf"(?:show|give|tell|read)(?: me)? {_MINE}(?:next )?(?:workout|training session|session)(?: (?:for )?today)?|{_MINE}workout for today)$", re.I)
_WEEK = re.compile(rf"^(?:(?:show|read|tell|give)(?: me)? |what(?:'s| is|s)(?: in| on)? ){_MINE}(?:{_PLAN}|training week|workouts? this week|training this week)(?: this week)?$", re.I)
_WHY = re.compile(rf"^how (?:does|do) {_MINE}(?:{_PLAN}|plan|weights?) (?:work|progress|move up|go up|change)|^how do you (?:pick|choose|decide) (?:my|the) (?:next )?weights?", re.I)
_SWAP = re.compile(r"^(?:please )?(?:swap|change|replace|switch)(?: out)? (?:the |my )?(?P<a>[a-z][a-z '-]+?) (?:for|with|to) (?:a |an |the |some )?(?P<b>[a-z][a-z '-]+?)(?: in my (?:training |workout )?plan)?$", re.I)
_OTHER = re.compile(r"^(?:give me (?:something|anything) else (?:for|instead of)|something (?:else )?instead of|swap(?: out)?|replace|i can't do|i don't (?:want to|like to) do|no more) (?:the |my )?(?P<a>[a-z][a-z '-]+?)(?: in my (?:training |workout )?plan)?$", re.I)
_ANY = re.compile(r"(?:something|anything|some other|another|a different|other|different)(?: (?:else|different|exercise|one|lift|move))*", re.I)  # no name given
_MISSED = re.compile(r"^i (?:just )?missed (?:yesterday|today|a day)$|^(?:i|we|[a-z]+) (?:just )?(?:missed|skipped|didn't (?:do|make|get to)|couldn't (?:do|make|get to)) .*\b(?:workouts?|sessions?|training|gym|lifting|leg day)\b", re.I)
_SKIP = re.compile(rf"^skip {_MINE}(?:next )?(?:workout|session|training)(?: session)?(?: today)?$", re.I)
_DONE = re.compile(rf"^(?:i'm |we're |i am )?(?:done|finished)(?: with| for)? {_MINE}(?:workout|training|session|lifting)(?: today)?$|^(?:finish|end) {_MINE}(?:workout|session)$", re.I)
_END = re.compile(rf"^(?:stop|end|delete|remove|drop|cancel) {_MINE}{_PLAN}$", re.I)
_OLD = re.compile(rf"^(?:go back to|bring back|restore|undo) {_MINE}(?:old |last |previous |earlier )?(?:new )?{_PLAN}$", re.I)
_AGAIN = re.compile(rf"^(?:start|run|do|repeat) {_MINE}{_PLAN} (?:again|over)$", re.I)
_CLEARED = re.compile(r"^(?:i'm|i am|i've been|i got|(?:the|my) (?:doctor|pt|physical therapist)|(?P<who>[a-z]+)(?: is|'s| has been)) (?:has )?"
                      r"cleared(?: me)?(?: (?:to|for) (?:train|training|lift|lifting|work ?out|exercise))?(?: again)?$", re.I)
_ORDER = re.compile(r"^(?:remind|text|email|call|play|add|note|search|tell|read|draft|set|show|find|remember|log|cancel|make|build)\b", re.I)
_ME = re.compile(r"\b(?:i|i'm|im|i've|my)\b", re.I)
_HEART = re.compile(r"chest (?:pain|pains|hurts?|is (?:tight|hurting)|feels? tight|tightness)|pain in my chest|tight(?:ness)? in my chest|"
                    r"can(?:'t|not) breathe|trouble breathing|(?:i|i've) (?:just |almost |nearly )?(?:passed out|fainted|blacked out)", re.I)
_DIZZY = re.compile(r"\b(?:i'm|im|i am|i feel|i'm feeling|i got|i get|feeling|getting)\b.{0,20}\b(?:dizzy|faint|light ?headed)\b", re.I)
_LIMB = (r"(?:lower |upper |left |right )*(?:neck|shoulder|elbow|wrist|hand|back|hip|groin|knee|ankle|foot|hamstring|quad|"
         r"calf|pec|bicep|tricep|rib|leg|arm)s?")
_INJURY = re.compile(rf"\bi (?:just |think i |may have |might have |think i've )*(?:hurt|injured|tore|pulled|strained|sprained|"
                     rf"tweaked|popped) my (?P<a>{_LIMB})\b|\bmy (?P<b>{_LIMB}) (?:really |still )?(?:hurts?|is hurting|popped|is injured|gave out|"
                     rf"is killing me)\b|\b(?:sharp )?pain in my (?P<c>{_LIMB})\b", re.I)


def unwanted(text: str) -> list[str]:
    """"no squats or deadlifts" -> ["squat", "deadlift"]: only what a movement in the plans is called."""
    said = [p.strip().removesuffix("s") for m in _WITHOUT.finditer(text) for p in re.split(r"\band\b|\bor\b", m[1])]
    names = [m[0] for moves in MOVES.values() for m in moves]
    return sorted({p for p in said if len(p) > 3 and any(p in n for n in names)})


def _loaded(name: str) -> bool:
    """Does a set of it have a weight? Bands and bodyweight moves go up in reps."""
    from ..integrations.fitlog import _COUNTED

    gear = next((m[1] for moves in MOVES.values() for m in moves if m[0] == name), None)
    return bool(set(gear) & set("bdm")) if gear is not None else not ("band" in name or _COUNTED.search(name))


def _count(word: str) -> int:
    return _COUNT.get(word.lower()) or int(word)


def understand(text: str) -> dict[str, Any]:
    """A request in plain words as the fields ``TrainingPlan.create`` takes. Only what was said is in it."""
    out: dict[str, Any] = {"text": text}
    if m := _DAYS.search(text):
        out["days"] = 7 if m[3] else _count(m[1] or m[2])
    if m := _WEEKS.search(text):
        out["weeks"] = _count(m[1])
    if goal := next((g for g, rx in _GOAL_WORDS if rx.search(text)), ""):
        out["goal"] = goal
    has = _WITHOUT.sub(" ", text)
    if gear := "".join(codes for codes, rx in _GEAR_WORDS if rx.search(has)):
        out["gear"] = gear
    elif _NO_GEAR.search(text):
        out["gear"] = ""
    if parts := sorted({(m["a"] or m["b"]).lower() for m in _PART_BAD.finditer(text)}):
        out["limits"] = ", ".join(parts)
    if no := unwanted(text):
        out["no"] = no
    if m := _AGE.search(text):
        out["age"] = int(m[1] or m[2])
    if _NEW.search(text):
        out["experienced"] = False
    elif _USED_TO_IT.search(text):
        out["experienced"] = True
    if (m := _FOR.search(text)) and m[1].lower() not in _NOT_A_NAME:
        out["person"] = m[1]
    return out


# ---------------------------------------------------------------------- the rule for the next session
def lighter(weight: float, factor: float = 0.9) -> float:
    """Down to the 5 lb step below. Small weights lose one step, and the smallest stay as they are."""
    if weight >= 30:
        return float(int(weight * factor // 5) * 5)
    return weight - 5 if weight >= 15 else weight


def advance(history: list[tuple[str, float, list[int]]], lo: int, hi: int, sets: int, step: float, cap: float, on: str) -> dict[str, Any]:
    """The next target for one lift on the day ``on``. ``history``: (day, weight, reps of each set at it), oldest first. ``move`` is start, up,
    reps (same weight, more reps), hold, back (to the weight from before a break), ease, or harder (no weight to add)."""
    if not history:
        return {"weight": None, "reps": lo, "move": "start", "why": "pick a weight you could lift three more times"}
    day, weight, reps = history[-1]
    low, before = min(reps), history[-2] if len(history) > 1 else None
    if not weight:
        if low >= hi and len(reps) >= max(2, sets - 1):
            return {"weight": 0.0, "reps": hi, "move": "harder", "why": f"every set reached {hi}"}
        return {"weight": 0.0, "reps": min(hi, low + 1), "move": "reps", "why": "one more rep than last time"}

    def to(target: float, count: int, move: str, why: str) -> dict[str, Any]:
        return {"weight": target, "reps": count, "move": move, "why": why}

    if low < lo:
        if before and before[1] == weight and min(before[2]) < lo:
            return to(lighter(weight), lo, "ease", "the reps fell short twice, so it's a bit lighter")
        return to(weight, lo, "hold", "the same weight again")
    if before and before[1] > weight and min(before[2]) >= lo and GAP_DAYS <= _between(before[0], day) <= RETURN_DAYS:
        return to(before[1], lo, "back", "back to your weight from before the break")
    if low < hi:
        return to(weight, low + 1, "reps", "same weight, one more rep")
    if len(reps) < max(2, sets - 1):
        return to(weight, hi, "hold", "do all the sets at this weight first")
    start = len(history) - 1
    while start and history[start - 1][1] == weight:
        start -= 1
    if _between(history[start][0], on) < STEP_DAYS:
        return to(weight, hi, "hold", "the same weight for a week before it goes up")
    if step > cap * weight and low < hi + EXTRA_REPS:
        return to(weight, low + 1, "reps", "the next step is a big one for this weight, so a few more reps first")
    return to(weight + step, lo, "up", f"every set reached {hi}")


def _between(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def _an(n: int) -> str:
    return "an" if n in (8, 11) else "a"


def _rest(seconds: int) -> str:
    return f"{seconds / 60:g} min" if seconds >= 60 else f"{seconds} s"


def _and(items: list[str]) -> str:
    return " and ".join([", ".join(items[:-1]), items[-1]] if len(items) > 1 else items)


def _title(name: str) -> str:
    return name[:1].upper() + name[1:]


class TrainingPlan:
    def __init__(self, db: Any, clock: Any, enabled: Any = lambda: True) -> None:
        self.db, self.clock, self.enabled = db, clock, enabled

    # ------------------------------------------------------------------ what is kept
    def _today(self) -> date:
        return self.clock.now().date()

    def _load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(KEY, "{}") or "{}")
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def _keep(self, plan: dict[str, Any] | None, old: dict[str, Any] | None = None) -> None:
        self.db.set_setting(KEY, json.dumps({"plan": plan, "old": old if old is not None else self._load().get("old")}))

    def current(self) -> dict[str, Any] | None:
        """The plan in use, moved on to the session that is up."""
        plan = self._load().get("plan") if self.enabled() else None
        if not plan:
            return None
        today, at = self._today().isoformat(), plan["at"]
        while not self._over(plan):  # a session is over the day after its first set, all of it done or not
            days = {d for row in self._session(plan)["rows"] for d, _, _ in self._sets(plan, row["name"]) if plan["since"] <= d < today}
            if not days:
                break
            plan = self._moved(plan, min(days), (date.fromisoformat(min(days)) + timedelta(days=1)).isoformat())
        if plan["at"] != at:
            self._keep(plan)
        return plan

    def _moved(self, plan: dict[str, Any], day: str, since: str) -> dict[str, Any]:
        """The plan with its session of ``day`` behind it; sets from ``since`` on belong to the next one."""
        return {**plan, "at": plan["at"] + 1, "since": since, "easy": [*plan["easy"], day] if self._easy(plan) else plan["easy"]}

    @staticmethod
    def _easy(plan: dict[str, Any]) -> bool:
        return plan["at"] // plan["days"] % 4 == 3

    @staticmethod
    def _over(plan: dict[str, Any]) -> bool:
        return plan["at"] >= plan["weeks"] * plan["days"]

    @staticmethod
    def _session(plan: dict[str, Any], at: int | None = None) -> dict[str, Any]:
        return plan["sessions"][(plan["at"] if at is None else at) % len(plan["sessions"])]

    def _sets(self, plan: dict[str, Any], name: str) -> list[tuple[str, float, int]]:
        """(day, weight, reps) of every set of a lift, oldest first. Guesses from a watch are left out."""
        from ..integrations.voicelog import names_for

        names = names_for(name)
        if plan["person"]:
            return [(d, w, r) for d, ex, w, r, _ in plan["sets"] if ex in names]
        since = (self._today() - timedelta(days=HISTORY_DAYS)).isoformat()
        return [(r["day"], float(r["weight"] or 0), r["reps"]) for r in self.db.query(
            f"SELECT day, weight, reps FROM lift_sets WHERE exercise IN ({','.join('?' * len(names))}) AND day>=? "
            "AND garmin_activity_id IS NULL ORDER BY day, created_at, id", (*names, since))]

    def _history(self, plan: dict[str, Any], name: str, before: str) -> list[tuple[str, float, list[int]]]:
        """Each day's working weight (the one used most) and the reps at it. An easy week is no measure, so its days are left out."""
        easy = {*plan["easy"], *([self._today().isoformat()] if self._easy(plan) else [])}
        days: dict[str, list[tuple[float, int]]] = {}
        for d, w, r in self._sets(plan, name):
            if d < before and d not in easy:
                days.setdefault(d, []).append((w, r))
        out = []
        for d, done in days.items():
            count = Counter(w for w, _ in done)
            weight = max(count, key=lambda w: (count[w], w))
            out.append((d, weight, [r for w, r in done if w == weight]))
        return out

    # ------------------------------------------------------------------ making one
    @staticmethod
    def _choices(kind: str, plan: dict[str, Any]) -> list[str]:
        """The exercises of a kind that fit the equipment and spare what was asked to be spared, best first."""
        fits = [m for m in MOVES[kind] if set(m[1]) <= set(plan["gear"]) and not set(m[2].split()) & set(plan["avoid"])
                and not (plan["care"] and "skill" in m[2]) and not any(p in m[0] for p in plan["no"])]
        if plan["care"]:
            fits.sort(key=lambda m: m[1] == "b")  # free barbell lifts come last for a beginner
        return [m[0] for m in fits]

    def create(self, goal: str = "", days: Any = None, gear: Any = None, limits: str = "", experienced: Any = None, person: str = "",
               weeks: Any = None, age: Any = None, no: Any = (), text: str = "") -> dict[str, Any]:
        """Write a plan and start it. {"error": ...} when a professional has to come first. What wasn't said is assumed on the
        careful side, and named in "say"."""
        limits = " ".join(str(limits or "").split())[:200]
        if m := _DOCTOR_FIRST.search(f"{limits} {text}"):
            if not _CLEARED_IN.search(f"{limits} {text}"):
                return {"error": f"You mentioned \"{m[0].strip()}\", so a doctor or physical therapist should say what's safe first. I haven't "
                                 "made a plan. Once they've said yes, ask again and add \"cleared by my doctor\"."}
        assumed = []
        goal = str(goal or "").lower()
        if goal not in GOALS:
            goal = "general"
            assumed.append("general fitness")
        if days in (None, ""):
            assumed.append("three days a week")
        asked = int(days or 3)
        count = max(1, min(MOST_DAYS, asked))
        if gear is None:
            assumed.append("no equipment")
        gear = "".join(c for c in GEAR if c in str(gear or ""))
        years = int(age or 0)
        avoid = [p for p in PARTS if re.search(rf"\b{p}s?\b", limits, re.I)]
        care = not experienced or years >= 60 or 0 < years < 18 or bool(avoid) or bool(_DOCTOR_FIRST.search(f"{limits} {text}"))
        plan: dict[str, Any] = {
            "goal": goal, "days": count, "gear": gear, "limits": limits, "avoid": avoid, "care": care, "no": sorted({*no, *unwanted(limits)}), "easy": [],
            "person": _title(" ".join(str(person or "").split())[:30]), "weeks": max(FEWEST_WEEKS, min(MOST_WEEKS, int(weeks or WEEKS))),
            "made": self._today().isoformat(), "since": self._today().isoformat(), "at": 0, "hold": "", "light_at": None, "sets": []}
        _, main, small = GOALS[goal]
        sessions, turn = [], Counter()  # how often each kind was used: the second time gets the second choice
        for name, kinds in SPLITS[count]:
            rows: list[dict[str, Any]] = []
            for kind in kinds:
                fits = [n for n in self._choices(kind, plan) if n not in {r["name"] for r in rows}]
                if not fits:
                    continue
                sets, lo, hi, rest = main if kind in MAIN else small
                if care:
                    sets, lo, hi = min(sets, 3), max(lo, 8), max(hi, 12)
                rows.append({"name": fits[turn[kind] % len(fits)], "kind": kind, "sets": sets, "lo": lo, "hi": hi, "rest": rest})
                turn[kind] += 1
            if len(rows) >= 2:
                sessions.append({"name": name, "rows": rows})
        if not sessions:
            return {"error": "With those limits I can't put a sensible session together. A physical therapist can show you what's safe to train."}
        plan["sessions"] = sessions
        before = self._load().get("plan")
        self._keep(plan, before)
        who = f" for {plan['person']}" if plan["person"] else ""
        say = (f"Here's {_an(plan['weeks'])} {plan['weeks']}-week plan{who} to {GOALS[goal][0]}, {count} day{'' if count == 1 else 's'} a week"
               f"{' with ' + _and([GEAR[c] for c in gear]) if gear else ' without equipment'}.")
        if asked > MOST_DAYS:
            say += " I kept it to five days, because rest is part of it."
        if avoid:
            say += f" It goes easy on your {_and(avoid)}." if not plan["person"] else f" It goes easy on the {_and(avoid)}."
        if 0 < years < 18:
            say += " Learn the lifts with an adult who knows them."
        if assumed:
            say += f" I assumed {_and(assumed)}; say it again with what's different."
        if avoid or years >= 60:
            say += " Check it with a doctor or physical therapist before you start."
        if before:
            say += " The earlier plan is kept: say \"go back to my old training plan\"."
        return {"made": True, "say": f"{say} {self.today_text()}"}

    # ------------------------------------------------------------------ the session that is up
    def _light(self, plan: dict[str, Any]) -> tuple[float, str]:
        """(factor, why) for a first session back."""
        if plan["light_at"] == plan["at"]:
            return 0.9, "it's the first session back"
        today = self._today().isoformat()
        last = max((d for s in plan["sessions"] for r in s["rows"] for d, _, _ in self._sets(plan, r["name"]) if d < today), default="")
        gap = _between(last, today) if last else 0
        return (0.8 if gap >= LONG_GAP_DAYS else 0.9, f"it's the first one in {gap} days") if gap >= GAP_DAYS else (1.0, "")

    @staticmethod
    def _week(plan: dict[str, Any], week: int) -> tuple[int, int]:
        return (CAREFUL_WEEKS if plan["care"] else USED_TO_IT_WEEKS)[(week - 1) % 4]

    def _next(self, plan: dict[str, Any], row: dict[str, Any], before: str, on: str) -> dict[str, Any]:
        step = 10.0 if LOWER.search(row["name"]) and not plan["care"] and "dumbbell" not in row["name"] else 5.0
        return advance(self._history(plan, row["name"], before), row["lo"], row["hi"], row["sets"], step, 0.05 if plan["care"] else 0.10, on)

    def session(self, plan: dict[str, Any]) -> dict[str, Any]:
        """Today's session: what to do, and what of it is already logged."""
        today, week = self._today().isoformat(), plan["at"] // plan["days"] + 1
        (change, left), (factor, why) = self._week(plan, week), self._light(plan)
        easy = self._easy(plan)
        rows = []
        for row in self._session(plan)["rows"]:
            nxt = self._next(plan, row, today, today)
            weight, reps = nxt["weight"], nxt["reps"]
            if factor < 1 or easy:
                last = self._history(plan, row["name"], today)
                if last:
                    weight, reps = (lighter(last[-1][1], min(factor, 0.9)) if last[-1][1] else 0.0), min(row["lo"], reps)
            if weight is None and not _loaded(row["name"]):
                weight = 0.0
            done = [(w, r) for d, w, r in self._sets(plan, row["name"]) if d == today and d >= plan["since"]]
            rows.append({"exercise": row["name"], "sets": max(2, row["sets"] + change - (factor < 1 and change == 0)), "reps": reps,
                         "range": f"{row['lo']}–{row['hi']}", "weight": weight, "effort": left, "rest": row["rest"],
                         "move": "easy" if factor < 1 or easy else nxt["move"], "why": "" if factor < 1 or easy else nxt["why"],
                         "harder": harder_version(row["name"]) if nxt["move"] == "harder" else None,
                         "done": ", ".join(str(r) for _, r in done) + (f" at {_fmt_w(done[0][0])} lb" if done and done[0][0] else "")})
        return {"name": self._session(plan)["name"], "week": week, "weeks": plan["weeks"], "easy": easy, "light": why,
                "rows": rows, "done": all(r["done"] for r in rows),
                "minutes": 5 * round(sum(r["sets"] * (r["rest"] + 45) for r in rows) / 300 + 1)}

    @staticmethod
    def _target(row: dict[str, Any]) -> str:
        text = f"{row['sets']} sets of {row['reps']}"
        if row["weight"]:
            return f"{text} at {_fmt_w(row['weight'])} pounds"
        return text if row["weight"] is not None else f"{text}, with a weight you could lift three more times"

    def today_text(self) -> str:
        plan = self.current()
        if plan is None:
            return NO_PLAN
        whose = f"{plan['person']}'s plan" if plan["person"] else "Your plan"
        if plan["hold"]:
            return (f"{whose} is on hold because of {plan['hold']}. See a doctor or physical therapist first. When it's cleared, say "
                    f"\"{plan['person'] + ' is' if plan['person'] else 'I am'} cleared to train\".")
        if self._over(plan):
            return f"{whose} is finished: all {plan['weeks']} weeks. Say \"start my training plan again\" to go round again from here, or ask for a new one."
        s = self.session(plan)
        left = [r for r in s["rows"] if not r["done"]]
        if not left:
            return f"That's today's session done. Next time: {self._session(plan, plan['at'] + 1)['name']}."
        say = f"{s['name']}, week {s['week']} of {s['weeks']}"
        say += f", {len(left)} exercises, about {s['minutes']} minutes." if len(left) == len(s["rows"]) else f", {len(left)} left."
        if s["light"]:
            say += f" It's lighter because {s['light']}."
        elif s["easy"]:
            say += " This is the easy week."
        return f"{say} {'Start with' if len(left) == len(s['rows']) else 'Next is'} {left[0]['exercise']}: {self._target(left[0])}. Stop with {left[0]['effort']} reps left in you."

    def week_text(self) -> str:
        plan = self.current()
        if plan is None or plan["hold"] or self._over(plan):
            return self.today_text()
        week = plan["at"] // plan["days"] + 1
        names = [self._session(plan, i)["name"] for i in range(plan["at"], week * plan["days"])]
        return f"Week {week} of {plan['weeks']}. Still to come this week: {_and(names)}. The exercises are on the Workouts page."

    # ------------------------------------------------------------------ logging: called by integrations/voicelog.py
    def lift(self, said: str) -> tuple[str, str] | None:
        """(the plan's name for a lift, whose plan) when what was said is in the plan. "bench" is the dumbbell bench press when
        that is the only bench in it."""
        plan = self.current()
        if plan is None:
            return None
        name = self._match([r["name"] for r in self._session(plan)["rows"]], said) or \
            self._match([r["name"] for s in plan["sessions"] for r in s["rows"]], said)
        return (name, plan["person"]) if name else None

    @staticmethod
    def _match(rows: list[str], said: str) -> str:
        from ..integrations.voicelog import filed_as, names_for

        if exact := next((r for r in rows if set(names_for(r)) & set(names_for(said))), ""):
            return exact
        for name in (said, *(() if "barbell" in said.lower() else (filed_as(said),))):
            words = set(re.findall(r"[a-z]+", re.sub(r"s\b", "", name.lower())))
            near = [r for r in dict.fromkeys(rows) if words and words <= set(re.findall(r"[a-z]+", re.sub(r"s\b", "", r)))]
            if len(near) == 1:
                return near[0]
        return ""

    def whose(self, text: str) -> tuple[str, str]:
        """(who, the line without them): "Sam did bench 95 for 8, 8, 7" and "bench 95 for 8, 8, 7 for Sam"."""
        plan = self.current()
        who = plan["person"] if plan else ""
        if who:
            line, n = re.subn(rf"^{re.escape(who)}(?:'s)?\b,?\s*(?:just )?(?:did |hit |got )?|\s*,?\s*(?:for )?{re.escape(who)}[.!]?$", "", " ".join(str(text).split()), flags=re.I)
            if n:
                return who, line
        return "", text

    def weight(self, exercise: str) -> float | None:
        """The weight planned for a lift that is up today, 0 for one without a weight, None when nobody knows it yet."""
        plan = self.current()
        row = next((r for r in self.session(plan)["rows"] if r["exercise"] == exercise), None) if plan and not self._over(plan) else None
        return row["weight"] if row else None if _loaded(exercise) else 0.0

    def rest(self, exercise: str) -> int:
        plan = self.current()
        return next((r["rest"] for s in plan["sessions"] for r in s["rows"] if r["name"] == exercise), 0) if plan else 0

    def add(self, exercise: str, weight: float, reps: list[int]) -> None:
        """Sets of the person the user coaches: into their plan, never into the user's own lift log."""
        plan = self.current()
        if plan is None or not plan["person"]:
            raise ValueError("that plan is gone")
        if not (1 <= len(reps) <= 12 and all(1 <= int(r) <= MAX_REPS for r in reps) and 0 <= weight <= MAX_WEIGHT):
            raise ValueError("those numbers can't be right")
        day = self._today().isoformat()
        plan["sets"] = [*plan["sets"], *([day, exercise, float(weight), int(r), time.time()] for r in reps)][-3000:]
        self._keep(plan)

    def newest(self) -> float:
        """When the last set of today was put in the plan of the person the user coaches; 0 without one."""
        plan = self.current()
        return plan["sets"][-1][4] if plan and plan["sets"] and plan["sets"][-1][0] == self._today().isoformat() else 0.0

    def take_back(self) -> str:
        plan = self.current()
        assert plan is not None
        _, exercise, weight, reps, _ = plan["sets"].pop()
        self._keep(plan)
        return f"Removed one set from {plan['person']}'s plan: {exercise}, {reps} reps" + (f" at {_fmt_w(weight)} pounds." if weight else ".")

    def after(self, exercise: str, client: str = "") -> str:
        """What a saved lift means for next time, and what comes now. "" for a lift that isn't in the plan."""
        plan = self.current()
        if plan is None or plan["hold"] or self._over(plan) or plan["person"] != client:
            return ""
        row = next((r for s in plan["sessions"] for r in s["rows"] if r["name"] == exercise), None)
        if row is None:
            return ""
        ahead = next(n for n in range(1, len(plan["sessions"]) + 1) if any(r["name"] == exercise for r in self._session(plan, plan["at"] + n)["rows"]))
        nxt = self._next(plan, row, (self._today() + timedelta(days=1)).isoformat(), (self._today() + timedelta(days=round(7 * ahead / plan["days"]))).isoformat())
        if self._easy(plan):
            say = "Next week goes back to your usual weight."
        elif nxt["move"] == "harder":
            harder = harder_version(exercise)
            say = f"Every set reached {row['hi']}. " + (f"For a harder version, say \"swap {exercise} for {harder}\"." if harder else
                                                       "Next time use a stronger band." if "band" in exercise else "Next time go slower on the way down.")
        else:
            say = f"Next time: {_fmt_w(nxt['weight'])} pounds for {nxt['reps']}, {nxt['why']}." if nxt["weight"] else f"Next time: {nxt['reps']} reps."
        s = self.session(plan)
        left = [r for r in s["rows"] if not r["done"]]
        if not left:
            return f"{say} That's the whole session."
        return f"{say} Now {left[0]['exercise']}: {self._target(left[0])}."

    # ------------------------------------------------------------------ changes
    def swap(self, old: str, new: str = "") -> str:
        from ..integrations.voicelog import filed_as

        plan = self.current()
        if plan is None:
            return NO_PLAN
        rows = [r for s in plan["sessions"] for r in s["rows"]]
        name = self._match([r["name"] for r in rows], old)
        if not name:
            return f"I don't see {old} in the plan."
        new = "" if _ANY.fullmatch(new.strip()) else new
        kind = next(r["kind"] for r in rows if r["name"] == name)
        taken = {r["name"] for s in plan["sessions"] if any(r["name"] == name for r in s["rows"]) for r in s["rows"]}
        others = [n for n in self._choices(kind, plan) if n not in taken]
        new = (self._match([m[0] for m in MOVES[kind]], new) or filed_as(new)[:40]) if new else (others[0] if others else "")
        if not new:
            return f"I have nothing else like {name} that fits. Name one yourself: \"swap {name} for\" and the exercise."
        if new in taken:
            return f"{_title(new)} is already in that session."
        loads = next((set(m[2].split()) & set(plan["avoid"]) for moves in MOVES.values() for m in moves if m[0] == new), set())
        if loads:
            return f"{_title(new)} loads the {_and(sorted(loads))}, which this plan spares. I left it as it was."
        for r in rows:
            if r["name"] == name:
                r["name"] = new
        self._keep(plan)
        return f"Swapped {name} for {new}. Same sets and reps."

    def act(self, what: str, part: str = "") -> str:
        """skip, finish, missed, pain, cleared, end, old, again."""
        data, plan = self._load(), self.current()
        if what == "old" and data.get("old") and self.enabled():
            self._keep(data["old"], data.get("plan") or {})
            return f"Your earlier plan is back. {self.today_text()}"
        if plan is None:
            return "There's no earlier plan to go back to." if what == "old" else NO_PLAN
        today, tomorrow = self._today().isoformat(), (self._today() + timedelta(days=1)).isoformat()
        if what == "end":
            self._keep(None, plan)
            return "The plan is off. Your logged lifts stay, and \"go back to my old training plan\" brings it back."
        if what == "pain":
            part = " ".join(str(part or "").split())[:40] or "the pain"
            self._keep({**plan, "hold": part})
            return (f"Stop there and leave it alone. The plan is on hold because of {part}. Have a doctor or physical therapist look at it "
                    f"before training again. When it's cleared, say \"{plan['person'] + ' is' if plan['person'] else 'I am'} cleared to train\".")
        if what == "cleared":
            if not plan["hold"]:
                return "The plan isn't on hold."
            self._keep({**plan, "hold": "", "light_at": plan["at"]})
            return f"Good to hear. The first session back is lighter. {self.today_text()}"
        if plan["hold"]:
            return self.today_text()
        if what == "again" and self._over(plan):
            self._keep({**plan, "at": 0, "since": tomorrow if self._trained_today(plan) else today, "easy": []})
        elif what == "skip" and not self._over(plan):
            self._keep(self._moved(plan, today, today))
            return f"Okay, on to the next one. {self.today_text()}"
        elif what == "finish" and not self._over(plan):
            if not self._trained_today(plan):
                return "Nothing is logged today yet. Tell me what you did, like \"bench 95 for 8, 8, 7\", or say \"skip this session\"."
            self._keep(self._moved(plan, today, tomorrow))
            return "Good work. That's it for today."
        elif what == "missed":
            return f"That's fine. Nothing is lost: the plan goes on where you left it. {self.today_text()}"
        return self.today_text()

    def _trained_today(self, plan: dict[str, Any]) -> bool:
        today = self._today().isoformat()
        return any(d == today for r in self._session(plan)["rows"] for d, _, _ in self._sets(plan, r["name"]))

    # ------------------------------------------------------------------ said or typed, without a model
    def _hurt(self, t: str) -> str | None:
        """Pain, dizziness or an injury, said by the user about themself or about the person they coach."""
        plan = self.current()
        if plan is None or _ORDER.match(t):
            return None
        if plan["person"] and re.search(rf"\b{re.escape(plan['person'])}\b.*\b(?:hurts?|hurting|injured|pain|dizzy|fainted|passed out|tore|pulled|sprained)\b", t, re.I):
            if re.search(r"chest|breath|faint|passed out", t, re.I):
                return "Stop. With chest pain, trouble breathing or fainting, call your emergency number now, 911 in the US. " + self.act("pain", "that")
            return self.act("pain", f"what happened to {plan['person']}")
        if not _ME.search(t):
            return None
        mine = not plan["person"]
        if _HEART.search(t):
            if mine:
                self.act("pain", "that")
            return ("Stop and sit down. With chest pain, trouble breathing or passing out, call your emergency number now, 911 in the US. Don't "
                    "wait to see if it goes away. No training until a doctor has checked it.")
        if _DIZZY.search(t):
            if mine:
                self.act("pain", "the dizziness")
            return ("Stop and sit or lie down. If it doesn't pass in a few minutes, or there's chest pain or trouble breathing, call your "
                    "emergency number, 911 in the US. Get it checked before you train again.")
        if mine and (m := _INJURY.search(t)) and not re.search(r"\d", t):  # with a number it is a pain rating for the journal
            return self.act("pain", f"your {(m['a'] or m['b'] or m['c']).lower()}")
        return None

    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        if not person or not self.enabled():
            return None
        t = " ".join(str(t).replace("\u2019", "'").split()).strip(" ,.!?")
        if _BUILD.match(t) and not (_NOT_NEW.search(t) and self.current()):  # "give me my training plan" asks for the one there is
            out = self.create(**understand(t))
            return out.get("error") or out["say"], "training_plan"
        if _OLD.match(t):
            return self.act("old"), "training_plan"
        plan = self.current()
        if plan is None:  # without one, these words may mean something else: the model answers
            return None
        said = self._hurt(t)
        if said is None:
            rows = [r["name"] for s in plan["sessions"] for r in s["rows"]]
            swap = _SWAP.match(t) or _OTHER.match(t)
            cleared = _CLEARED.match(t)
            if _TODAY.match(t):
                said = self.today_text()
            elif _WEEK.match(t):
                said = self.week_text()
            elif _WHY.match(t):
                said = RULE
            elif swap and self._match(rows, swap["a"]):
                said = self.swap(swap["a"], swap.groupdict().get("b") or "")
            elif cleared and plan["hold"] and (cleared["who"] or "").lower() in ("", plan["person"].lower()):
                said = self.act("cleared")
            else:
                what = next((w for w, rx in (("skip", _SKIP), ("finish", _DONE), ("missed", _MISSED), ("end", _END), ("again", _AGAIN)) if rx.match(t)), "")
                said = self.act(what) if what else None
        return (said, "training_plan") if said else None

    # ------------------------------------------------------------------ the page
    def page(self) -> dict[str, Any]:
        if not self.enabled():
            return {"on": False}
        plan, data = self.current(), self._load()
        out: dict[str, Any] = {"on": True, "plan": None, "old": bool(data.get("old")), "rule": RULE}
        if plan is None:
            return out
        over = self._over(plan)
        weeks = []
        for week in range(1, plan["weeks"] + 1):
            change, left = self._week(plan, week)
            first = (week - 1) * plan["days"]
            weeks.append({"week": week, "easy": (week - 1) % 4 == 3, "effort": left, "sessions": [
                {"name": s["name"], "done": i < plan["at"], "rows": [
                    {"exercise": r["name"], "sets": max(2, r["sets"] + change), "reps": f"{r['lo']}–{r['hi']}", "rest": _rest(r["rest"])} for r in s["rows"]]}
                for i in range(first, first + plan["days"]) for s in [self._session(plan, i)]]})
        out["plan"] = {"goal": GOALS[plan["goal"]][0], "person": plan["person"], "days": plan["days"], "careful": plan["care"],
                       "avoid": plan["avoid"], "hold": plan["hold"], "over": over, "say": self.today_text(), "weeks": weeks,
                       "today": None if over or plan["hold"] else self.session(plan)}
        return out


def install(app: Any, plan: TrainingPlan, drafts: Any) -> None:
    """The Workouts page's routes for the plan."""
    from aiohttp import web

    async def body(request: Any) -> dict[str, Any]:
        try:
            data = await request.json()
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def answer(say: str = "", error: str = "", status: int = 200) -> Any:
        return web.json_response({"error": error} if error else {**plan.page(), "say": say}, status=status)

    async def page(request: Any) -> Any:
        return answer()

    async def change(request: Any) -> Any:
        if not plan.enabled():
            return answer(error="The fitness pack is off.", status=404)
        what, a = request.match_info["what"], await body(request)
        try:
            if what == "make":
                out = plan.create(goal=str(a.get("goal") or ""), days=a.get("days"), gear=str(a.get("gear") or ""), limits=str(a.get("limits") or ""),
                                  experienced=a.get("experienced") is True, person=str(a.get("person") or ""), weeks=a.get("weeks"), age=a.get("age"))
                return answer(out.get("say", ""), out.get("error", ""), 422 if "error" in out else 200)
            if what == "swap":
                return answer(plan.swap(str(a.get("from") or ""), str(a.get("to") or "")))
            if what == "log":
                out = drafts.save_now(str(a.get("exercise") or ""), a.get("weight"), a.get("reps"))
                return answer(out["say"], "" if out.get("logged") else out["say"], 200 if out.get("logged") else 422)
        except (TypeError, ValueError):
            return answer(error="Those need to be numbers. Nothing was saved.", status=422)
        return answer(plan.act(what, str(a.get("part") or "")))

    app.router.add_get("/api/gym/plan", page)
    app.router.add_post("/api/gym/plan/{what:make|swap|log|skip|finish|pain|cleared|end|old|again}", change)


def register_plan_tools(registry: Any, plan: TrainingPlan) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    async def training_plan(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "") not in PERSON_SOURCES:
            return {"error": "a training plan is only changed from the user's own conversation"}
        if not plan.enabled():
            return {"error": "The fitness pack is off."}
        what = a["do"]
        if what == "make":
            said = str(a.get("text") or "")
            out = plan.create(**{**understand(f"{said} {getattr(c, 'user_text', '') or ''}"), "text": said})
            return {"error": out["error"]} if "error" in out else out
        if what == "swap":
            return {"say": plan.swap(str(a.get("exercise") or ""), str(a.get("to") or ""))}
        if what in ("today", "week"):
            return {"say": plan.today_text() if what == "today" else plan.week_text()}
        return {"say": plan.act(what, str(a.get("text") or ""))}

    registry.register(Tool(
        "training_plan", "The user's training plan, or the plan of one person they coach. make: write a new one from the request in 'text' "
        "(goal, days a week, equipment, limits). today: the next session. week: what is left this week. swap: 'exercise' for 'to'. missed, skip, "
        "finish: a session. pain: something hurts, stop the plan ('text' says what). cleared: a professional said yes. end, old, again: stop it, "
        "bring the one before back, start over. Reply with 'say'. Never invent sets or weights, and never give medical advice.",
        obj_schema({"do": {"type": "string", "enum": ["make", "today", "week", "swap", "missed", "skip", "finish", "pain", "cleared", "end", "old", "again"]},
                    "text": {"type": "string", "maxLength": 600}, "exercise": {"type": "string", "maxLength": 60},
                    "to": {"type": "string", "maxLength": 60}}, ["do"]),
        training_plan, category="gym"))
