"""Strength targets (BACKLOG §23): a concrete lift goal with a date, and a pace line from the lift log.

The user sets a target ("bench 225 by March 1"): a one-rep max to reach by a date, for one exercise. Basil reads the
lift log in plain code: each session's best set as an estimated one-rep max (Epley and Brzycki averaged, the same
estimate the one_rep_max skill uses), the trend over the last eight weeks as pounds per week, and from that where
he'll land on the date and what pace he'd need. Too few sessions says so instead of guessing.

The program follows readiness too (adjust_for_readiness): on a low Garmin readiness day (under 60) the next-set
suggestion drops a step (a planned weight jump waits, an extra rep waits); on a high one (80+) a lift one rep short
of the top of its range is allowed the weight jump now. Only real readiness counts: no score, no change.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from typing import Any

from .lifts import _fmt_w, _in, name_variants, norm_exercise, rep_range, top_set

KEY = "strength.targets"
LOW_READY = 60   # the training module's "take it easier" line
HIGH_READY = 80
WINDOW_DAYS = 56
MIN_SESSIONS = 3
_ASK = re.compile(r"^(?:basil[, ]+)?(?:how'?s|how is|how are) (?:my )?(?P<ex>[a-z][a-z \-']*?)? ?(?:target|goal)s?"
                  r"(?: going| coming along)?\??$|^(?:basil[, ]+)?(?:strength|lift(?:ing)?) (?:targets?|goals?)\??$")


def e1rm(weight: float, reps: int) -> float:
    w, r = float(weight or 0), min(int(reps or 0), 12)  # past 12 reps the formulas invent a max
    if w <= 0 or r <= 0:
        return 0.0
    if r == 1:
        return w
    epley = w * (1 + r / 30)
    brzycki = w * 36 / (37 - min(r, 36))
    return round((epley + brzycki) / 2, 1)


def slope(points: list[tuple[float, float]]) -> float | None:
    """Least-squares pounds per day through (day offset, e1RM) points."""
    n = len(points)
    if n < 2:
        return None
    mx = sum(x for x, _ in points) / n
    my = sum(y for _, y in points) / n
    den = sum((x - mx) ** 2 for x, _ in points)
    if den == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in points) / den


def adjust_for_readiness(exercise: str, nxt: dict[str, Any], session: list[dict[str, Any]],
                         score: float | None) -> dict[str, Any]:
    """The next-set suggestion bent to today's readiness. Low: hold the step (no weight jump, no extra rep).
    High: a weighted lift one rep short of the top of its range gets the jump now. Anything else is unchanged."""
    if score is None or not nxt or not session:
        return nxt
    top = top_set(session)
    if top is None:
        return nxt
    lo, hi, inc = rep_range(exercise)
    w = float(top["weight"] or 0)
    reps = [s["reps"] for s in session if s["weight"] == top["weight"]]
    n, low_reps = len(reps), min(reps)
    s = round(float(score))
    if score < LOW_READY:
        if nxt.get("variation"):
            hold = {"sets": n, "reps": low_reps, "variation": None, "text": f"{n}×{low_reps}"}
        elif w and float(nxt.get("weight") or 0) > w:
            hold = {"sets": n, "reps": low_reps, "weight": w, "text": f"{n}×{low_reps} at {_fmt_w(w)}"}
        elif int(nxt.get("reps") or 0) > low_reps and float(nxt.get("weight") or 0) == w:
            hold = {"sets": n, "reps": low_reps, "text": f"{n}×{low_reps} at {_fmt_w(w)}" if w else f"{n}×{low_reps}"}
        else:
            return {**nxt, "readiness": s}  # already a back-off or a hold: nothing lighter to take
        return {**nxt, **hold, "planned": nxt.get("text"), "readiness": s,
                "why": f"readiness {s} today: repeat last session and take the step ({nxt.get('text')}) next time"}
    if score >= HIGH_READY and w and float(nxt.get("weight") or 0) == w and int(nxt.get("reps") or 0) >= hi \
            and low_reps == hi - 1:
        nw = w + inc
        return {**nxt, "sets": n, "reps": lo, "weight": nw, "text": f"{n}×{lo} at {_fmt_w(nw)}",
                "planned": nxt.get("text"), "readiness": s,
                "why": f"readiness {s} and every set was one rep from {hi}: take the {_fmt_w(inc)} lb jump today"}
    return {**nxt, "readiness": s}


class StrengthTargets:
    def __init__(self, db: Any, clock: Any) -> None:
        self.db, self.clock = db, clock

    def _all(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(KEY, "{}") or "{}")
        except (ValueError, TypeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _today(self) -> date:
        return self.clock.now().date()

    def set_target(self, exercise: str, weight: float, by: str) -> dict[str, Any]:
        ex = norm_exercise(exercise)
        if len(ex) < 2:
            raise ValueError("which lift?")
        w = round(float(weight), 1)
        if not 5 <= w <= 2000:
            raise ValueError("the target is a one-rep max in pounds, 5 to 2000")
        try:
            when = date.fromisoformat(str(by)[:10])
        except ValueError as exc:
            raise ValueError("the date is YYYY-MM-DD") from exc
        if when <= self._today():
            raise ValueError("the target date has to be in the future")
        targets = self._all()
        targets[ex] = {"weight": w, "by": when.isoformat(), "set_on": self._today().isoformat()}
        self.db.set_setting(KEY, json.dumps(targets))
        return self.status(ex)

    def clear(self, exercise: str) -> bool:
        targets = self._all()
        gone = targets.pop(norm_exercise(exercise), None) is not None
        self.db.set_setting(KEY, json.dumps(targets))
        return gone

    def sessions(self, exercise: str) -> list[dict[str, Any]]:
        """Each day's best estimated one-rep max for this lift over the last eight weeks, oldest first."""
        names = name_variants(exercise)
        since = (self._today() - timedelta(days=WINDOW_DAYS)).isoformat()
        rows = self.db.query(f"SELECT day, weight, reps FROM lift_sets WHERE exercise IN ({_in(names)}) AND day>=? "
                             "AND weight>0", (*names, since))
        best: dict[str, float] = {}
        for r in rows:
            best[r["day"]] = max(best.get(r["day"], 0.0), e1rm(r["weight"], r["reps"]))
        return [{"day": d, "e1rm": best[d]} for d in sorted(best)]

    def status(self, exercise: str) -> dict[str, Any]:
        ex = norm_exercise(exercise)
        t = self._all().get(ex)
        if not t:
            raise ValueError(f"no target for {ex}")
        today, by = self._today(), date.fromisoformat(t["by"])
        days_left = (by - today).days
        sess = self.sessions(ex)
        now = sess[-1]["e1rm"] if sess else None
        out: dict[str, Any] = {"exercise": ex, "target": t["weight"], "by": t["by"], "days_left": days_left,
                               "current": now, "sessions": len(sess), "per_week": None, "need_per_week": None,
                               "projected": None, "status": "unknown"}
        if now is not None and days_left > 0:
            out["need_per_week"] = round(max(0.0, t["weight"] - now) / days_left * 7, 1)
        if now is not None and now >= t["weight"]:
            out["status"] = "done"
        elif len(sess) >= MIN_SESSIONS:
            pts = [((date.fromisoformat(s["day"]) - today).days, s["e1rm"]) for s in sess]
            per_day = slope(pts)
            if per_day is not None:
                out["per_week"] = round(per_day * 7, 1)
                out["projected"] = round(now + per_day * days_left, 1)  # type: ignore[operator]
                out["status"] = "on_track" if out["projected"] >= t["weight"] else "behind"
        out["say"] = self.line(out)
        return out

    @staticmethod
    def line(s: dict[str, Any]) -> str:
        by = date.fromisoformat(s["by"])
        head = f"{s['exercise'].capitalize()}: {s['target']:g} by {by:%b} {by.day}"
        if s["current"] is None:
            return f"{head}. No sets with weight logged in the last eight weeks, so there's no pace yet."
        cur = f"estimated max now {s['current']:g}"
        if s["status"] == "done":
            return f"{head}. Reached: {cur}."
        if s["days_left"] <= 0 and s["need_per_week"] is None:
            return f"{head}; {cur}. The date has passed."
        if s["per_week"] is None:
            return (f"{head}; {cur}, {s['days_left']} days left, needing {s['need_per_week']:g} lb a week. "
                    f"{s['sessions']} session{'s' if s['sessions'] != 1 else ''} logged; a pace needs {MIN_SESSIONS}.")
        verdict = "on pace" if s["status"] == "on_track" else "behind pace"
        return (f"{head}; {cur}, gaining {s['per_week']:g} lb a week against {s['need_per_week']:g} needed: {verdict}, "
                f"landing near {s['projected']:g}.")

    def board(self) -> dict[str, Any]:
        rows = []
        for ex in self._all():
            try:
                rows.append(self.status(ex))
            except ValueError:
                continue
        say = " ".join(r["say"] for r in rows) if rows else "No strength targets set yet."
        return {"targets": rows, "say": say}

    def card(self) -> list[dict[str, Any]]:
        """Each target in a few words for the Strength mission card: "bench press 205 → 225 by Mar 1 · on pace"."""
        out = []
        for s in self.board()["targets"]:
            by = date.fromisoformat(s["by"])
            now = f"{s['current']:g}" if s["current"] is not None else "—"
            state = {"on_track": "on pace", "behind": "behind pace", "done": "reached"}.get(
                s["status"], "no pace yet")
            pace = f", +{s['per_week']:g}/wk of {s['need_per_week']:g}" if s["per_week"] is not None and \
                s["status"] != "done" else ""
            out.append({"exercise": s["exercise"], "current": s["current"], "target": s["target"], "by": s["by"],
                        "status": s["status"], "per_week": s["per_week"], "need_per_week": s["need_per_week"],
                        "projected": s["projected"],
                        "text": f"{s['exercise']} {now} → {s['target']:g} by {by:%b} {by.day} · {state}{pace}",
                        "short": f"{s['exercise']} {now}→{s['target']:g}, {state}"})
        return out

    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        m = _ASK.match(re.sub(r"\s+", " ", str(t or "").strip().lower()).rstrip("!."))
        if not m:
            return None
        ex = norm_exercise(m.group("ex") or "") if m.group("ex") else ""
        if ex and ex not in ("strength", "lift", "lifting", "lifts", "gym"):
            if ex in self._all():
                return self.status(ex)["say"], "strengthtargets"
            return None  # "how's my reading goal?" isn't a lift: leave it
        if (not ex and m.group(0).split()[-1].rstrip("?").startswith(("target", "goal"))
                and not re.match(r"^(?:basil[, ]+)?(?:strength|lift(?:ing)?) ", m.group(0))):
            return None  # "how are my goals?" is the missions' question
        if not self._all():
            return None
        return self.board()["say"], "strengthtargets"


def register_strength_target_tools(registry: Any, targets: StrengthTargets) -> None:
    from ..skills.registry import Tool, obj_schema

    async def strength_targets(a: dict[str, Any], c: Any) -> Any:
        try:
            if a.get("weight") is not None:
                return targets.set_target(str(a.get("exercise") or ""), float(a["weight"]), str(a.get("by") or ""))
            if a.get("clear"):
                return {"cleared": targets.clear(str(a.get("exercise") or ""))}
            if a.get("exercise"):
                return targets.status(str(a["exercise"]))
        except (ValueError, TypeError) as exc:
            return {"error": str(exc)}
        return targets.board()

    registry.register(Tool(
        "strength_targets", "the user's strength targets: a one-rep max to reach by a date per lift, with the pace from his "
                            "lift log (estimated max per session over 8 weeks, lb a week gained vs. needed, where he "
                            "lands on the date). exercise + weight + by (YYYY-MM-DD): set one. exercise: its status. "
                            "exercise + clear: remove it. Nothing: every target.",
        obj_schema({"exercise": {"type": "string"}, "weight": {"type": "number"}, "by": {"type": "string"},
                    "clear": {"type": "boolean"}}),
        strength_targets, category="info", timeout_s=10))
