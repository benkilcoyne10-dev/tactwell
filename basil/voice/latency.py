"""Where a voice turn's time goes, stage by stage, so "Basil feels slow" becomes a number with a name.

Each phone turn is split into three stages:

* hearing: the clip arriving until the words are known (speech to text; ~0 when the tablet hears for itself)
* thinking: words known until the first spoken clip is ready (the brain plus rendering the first sentence)
* talking: first clip until the whole reply has been sent

The last 30 turns are kept in Basil's settings table (no audio, no words: only stage times, the path and
who answered), and ``summary()`` gives the median of each stage and names the slowest, which Basil →
Systems shows and "why are you slow?" answers. Test sessions never record.
"""
from __future__ import annotations

import json
import math
import re
import statistics
import time
from typing import Any

_ASKS = re.compile(r"^(?:why are you (?:so |being )?slow|why (?:is|are) (?:basil|you) (?:so )?slow|"
                   r"how (?:fast|quick) are you(?: answering| responding)?|what(?:'s| is) slowing you down|"
                   r"where does the time go)$")


def asks_about_speed(text: str) -> bool:
    """'Basil, why are you so slow?' and close variants (whole sentence only, so it never steals a real question)."""
    t = re.sub(r"\s+", " ", re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", text.strip().lower())).rstrip("?.! ")
    return bool(_ASKS.match(t))

KEY = "voice.latency"
KEEP = 30
STAGES = ("hearing", "thinking", "talking")
NAMES = {"hearing": "hearing you (speech to text)", "thinking": "thinking of the answer",
         "talking": "saying the rest"}


class TurnTimer:
    """Marks for one turn. ``clock`` is injectable for tests."""

    def __init__(self, clock: Any = time.perf_counter) -> None:
        self.clock = clock
        self.t0 = clock()
        self.heard_at: float | None = None
        self.first_clip_at: float | None = None
        self.done_at: float | None = None

    def heard(self) -> None:
        self.heard_at = self.clock()

    def clip(self) -> None:
        if self.first_clip_at is None:
            self.first_clip_at = self.clock()

    def done(self) -> None:
        self.done_at = self.clock()

    def stages(self) -> dict[str, float]:
        """Milliseconds per stage; a stage that never happened is left out."""
        out: dict[str, float] = {}
        if self.heard_at is not None:
            out["hearing"] = round((self.heard_at - self.t0) * 1000)
            if self.first_clip_at is not None:
                out["thinking"] = round((self.first_clip_at - self.heard_at) * 1000)
                if self.done_at is not None:
                    out["talking"] = round((self.done_at - self.first_clip_at) * 1000)
        if self.done_at is not None:
            out["total"] = round((self.done_at - self.t0) * 1000)
        return out


class LatencyLog:
    def __init__(self, db: Any, now: Any = time.time) -> None:
        self.db = db
        self.now = now

    def turns(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(KEY, "[]") or "[]")
        except ValueError:
            return []
        return [t for t in data if isinstance(t, dict)] if isinstance(data, list) else []

    def record(self, timer: TurnTimer, path: str = "phone", handled_by: str = "", session: str = "") -> dict[str, Any]:
        if session.startswith("zz-test"):
            return {}
        row = {"at": round(self.now()), "path": path, "handled_by": handled_by, **timer.stages()}
        if "total" not in row:
            return {}
        self.db.set_setting(KEY, json.dumps((self.turns() + [row])[-KEEP:]))
        return row

    def summary(self) -> dict[str, Any]:
        turns = self.turns()
        med: dict[str, float] = {}
        p95: dict[str, float] = {}
        for stage in (*STAGES, "total"):
            vals = sorted(float(t[stage]) for t in turns if isinstance(t.get(stage), (int, float)))
            if vals:
                med[stage] = round(statistics.median(vals))
            if len(vals) >= 10:  # nearest rank: the time 95 turns in 100 stay within
                p95[stage] = round(vals[math.ceil(len(vals) * 0.95) - 1])
        staged = {s: med[s] for s in STAGES if s in med}
        slowest = max(staged, key=lambda s: staged[s]) if staged else ""
        return {"turns": len(turns), "median_ms": med, "p95_ms": p95, "slowest": slowest,
                "line": self.line(med, slowest, len(turns)), "recent": turns[-5:][::-1]}

    @staticmethod
    def line(med: dict[str, float], slowest: str, n: int) -> str:
        if not n or not slowest:
            return "No timed voice turns yet: talk to me from the phone and I'll time each step."
        secs = lambda ms: f"{ms / 1000:.1f} s"  # noqa: E731
        parts = ", ".join(f"{s} {secs(med[s])}" for s in STAGES if s in med)
        return (f"Over my last {n} voice turns, the slowest step is {NAMES[slowest]} at {secs(med[slowest])} "
                f"(median). Steps: {parts}; first words after {secs(med.get('hearing', 0) + med.get('thinking', 0))}.")
