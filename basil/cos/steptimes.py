"""Time estimates that learn: how long the user's plan steps really take, against what was estimated.

The user taps Start on a step and Done when it's finished; only that records anything (a step never started, cancelled or
left running past four hours records nothing, not zero). New estimates then lean on those records: a step timed
three times uses its own usual time, otherwise the usual ratio of actual to estimate is applied once it's clear.
Records keep the original estimate, so an adjusted number never feeds back into the ratio.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from statistics import median
from typing import Any

RUNNING = "steptimes.running"
LOG = "steptimes.log"
KEEP = 200
RECENT = 20  # the ratio follows how the user works lately
ENOUGH = 3  # fewer samples than this and the estimate stays as it was
CLEAR = 0.2  # a ratio within 20% of 1 changes nothing
FORGOTTEN_MIN = 240  # a timer older than this was left running, so it isn't a measurement
_ASK = re.compile(r"^(?:how (?:good|accurate|close|off) are (?:my |the )?(?:time )?estimates|"
                  r"how are (?:my |the )?(?:time )?estimates(?: doing| looking)?|"
                  r"how long do (?:my )?steps (?:really |actually )?take(?: me)?)$", re.I)


def _same(text: str) -> str:
    return " ".join(str(text or "").lower().split()).rstrip(".")


class StepTimes:
    def __init__(self, db: Any, clock: Any) -> None:
        self.db = db
        self.clock = clock

    def _get(self, key: str, empty: Any) -> Any:
        try:
            data = json.loads(self.db.get_setting(key, "") or "null")
        except ValueError:
            return empty
        return data if isinstance(data, type(empty)) else empty

    def history(self) -> list[dict[str, Any]]:
        return self._get(LOG, [])

    def _elapsed(self, run: dict[str, Any]) -> float:
        return (self.clock.now() - datetime.fromisoformat(run["start"])).total_seconds() / 60

    def running(self) -> dict[str, Any] | None:
        run = self._get(RUNNING, {})
        if not run or self._elapsed(run) > FORGOTTEN_MIN:
            return None
        return {**run, "elapsed": int(self._elapsed(run))}

    def start(self, step: str, estimate: int) -> dict[str, Any]:
        step = " ".join(str(step or "").split())[:140]
        if not step:
            raise ValueError("say which step")
        estimate = max(1, min(FORGOTTEN_MIN, int(estimate or 0)))
        run = {"step": step, "estimate": estimate, "start": self.clock.now().isoformat()}
        self.db.set_setting(RUNNING, json.dumps(run))  # starting another step drops the first, unrecorded
        return {**run, "elapsed": 0}

    def cancel(self) -> None:
        self.db.set_setting(RUNNING, "")

    def done(self) -> dict[str, Any] | None:
        """Record the running step's real minutes; None when nothing (or only a forgotten timer) was running."""
        run = self.running()
        self.cancel()
        if run is None:
            return None
        now = self.clock.now()
        row = {"step": run["step"], "estimate": run["estimate"],
               "actual": max(1, round(self._elapsed(run))), "at": now.isoformat(timespec="minutes")}
        self.db.set_setting(LOG, json.dumps((self.history() + [row])[-KEEP:]))
        return row

    def ratio(self, rows: list[dict[str, Any]] | None = None) -> tuple[float, int]:
        """(usual actual ÷ estimate over the recent steps, how many); 1.0 until there are enough."""
        recent = (self.history() if rows is None else rows)[-RECENT:]
        if len(recent) < ENOUGH:
            return 1.0, len(recent)
        return median(r["actual"] / r["estimate"] for r in recent), len(recent)

    def adjust(self, steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Each step with its learned minutes; a changed one keeps ``base`` and says ``why`` in one line."""
        rows = self.history()
        usual, n = self.ratio(rows)
        out = []
        for s in steps:
            base = int(s["minutes"])
            mine = [r["actual"] for r in rows if _same(r["step"]) == _same(s["text"])][-RECENT:]
            minutes, why = base, ""
            if len(mine) >= ENOUGH:
                minutes = round(median(mine))
                why = f"usually {minutes} min ({len(mine)} times)"
            elif abs(usual - 1) > CLEAR:
                minutes = max(1, min(FORGOTTEN_MIN, round(base * usual)))
                why = f"your last {n} steps ran {usual:.1f}× the estimate"
            out.append({**s, "minutes": minutes, "base": base, "why": why} if minutes != base else dict(s))
        return out

    def summary(self) -> str:
        rows = self.history()
        if not rows:
            return "No timed steps yet. Tap Start on a step under Make it smaller, then Done."
        usual, n = self.ratio(rows)
        last = rows[-1]
        tail = f"Last: {last['step']}, estimated {last['estimate']} min, took {last['actual']}."
        if n < ENOUGH:
            return f"{n} timed so far; I change estimates from {ENOUGH}. {tail}"
        used = " New estimates include that." if abs(usual - 1) > CLEAR else " That's close, so estimates stay."
        return f"Over your last {n} timed steps you took {usual:.1f}× the estimate.{used} {tail}"

    def answer(self, text: str) -> str | None:
        t = re.sub(r"^\s*(?:hey |ok |okay )?basil[, ]+", "", text.strip(), flags=re.I).rstrip("?.! ")
        return self.summary() if _ASK.match(t) else None
