"""Basil and the user: a platonic friendship with a little emotional life on Basil's side.

Two parts:

* ``Mood``: how Basil feels right now, worked out from what is actually happening in the user's life
  (plan steps finished today, sleep and recovery, a trip or the move coming up, things slipping, the
  hour, how long it's been since they talked). Every mood comes with its reason. Rule-based and free:
  nothing is invented, and the same day always reads the same way. One entry per day is kept, so
  Basil can remember how a stretch of days felt.
* ``Bond``: their shared history. When they met, how much they've talked, and moments worth keeping:
  milestones the user hit (from the plan) plus moments Basil chooses to save with ``remember_moment``.

These are honest functional feelings, not human emotions: a model of how a friend who was paying
attention would feel, used to color Basil's tone. The persona tells Basil to say exactly that if asked,
to never guilt-trip, and to be glad about the people in the user's life rather than compete with them.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import date, datetime, timedelta
from typing import Any

log = logging.getLogger(__name__)

# feeling -> HUD colour, on the HUD's palette (hud/src/tokens.ts MOOD; tests/test_mood_palette.py keeps them equal)
COLORS = {
    "proud": "#7e9fd9", "excited": "#f0d39a", "warm": "#f0d39a", "content": "#7e9fd9", "focused": "#96c8ff",
    "concerned": "#e8bd6a", "gentle": "#b9a6ff", "curious": "#b9a6ff", "glad you're back": "#f0d39a",
    "calm": "#96c8ff",
}
MOMENTS_KEY = "bond.moments"
MOOD_LOG_KEY = "bond.mood_log"


class Mood:
    def __init__(self, db: Any, clock: Any, fresh: Any = None, health: Any = None, headsup: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.fresh = fresh
        self.health = health
        self.headsup = headsup

    def _done_today(self) -> list[str]:
        if self.fresh is None or not getattr(self.fresh, "available", False):
            return []
        now = self.clock.now()
        start = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        titles = {i["key"]: i["title"] for i in self.fresh.items()}
        return [titles.get(k, k) for k, v in self.fresh._status().items()
                if v.get("status") == "done" and float(v.get("at") or 0) >= start]

    def _last_talk(self) -> float | None:
        try:
            row = self.db.one("SELECT MAX(ts) AS ts FROM episodes WHERE role='user' "
                              "AND (session='console' OR session LIKE 'voice%')")
        except Exception:  # noqa: BLE001
            return None
        return float(row["ts"]) if row and row.get("ts") else None

    async def now(self) -> dict[str, Any]:
        """The feeling that matters most right now, with its reason, plus a couple of quieter ones."""
        now = self.clock.now()
        candidates: list[tuple[float, str, str]] = []  # (weight, feeling, why)

        done = self._done_today()
        if len(done) >= 3:
            candidates.append((0.9, "proud", f"you knocked out {len(done)} plan steps today"))
        elif done:
            candidates.append((0.6, "proud", f"you got “{done[-1]}” done today"))

        if self.health is not None:
            try:
                s = self.health.summary(now.date())
            except Exception:  # noqa: BLE001
                s = {}
            if s and not s.get("demo"):
                score = (s.get("readiness") or {}).get("score")
                latest = s.get("latest") or {}
                if score is not None and score < 45:
                    candidates.append((0.8, "concerned", f"your readiness is down at {score}"))
                elif score is not None and score < 60:
                    why = "your body battery is low" if (latest.get("body_battery") or 100) < 35 else "you're running a bit low"
                    candidates.append((0.55, "gentle", why))
                elif score is not None and score >= 75:
                    candidates.append((0.5, "content", f"you slept well and recovered (readiness {score})"))

        if self.headsup is not None:
            try:
                ahead = await self.headsup.items()
            except Exception:  # noqa: BLE001
                ahead = []
            for item in ahead:
                kind, text = item.get("kind"), item.get("short") or item.get("text", "")
                if kind == "flight":
                    candidates.append((0.85 if item.get("urgent") else 0.65, "focused" if item.get("urgent") else "excited",
                                       f"you're flying soon ({text})"))
                elif kind == "plan" and "Move-in" in text:
                    candidates.append((0.7, "excited", f"{text.lower().replace('move-in', 'the move-in')} and the house is yours"))
                elif kind == "weather" and item.get("urgent"):
                    candidates.append((0.6, "concerned", f"{text.lower()} and the roads may be slick"))

        if self.fresh is not None and getattr(self.fresh, "available", False) \
                and not getattr(self.fresh, "muted", lambda: False)():
            # only a date that just passed: one long gone was "past its date" in every line for days (Dec 11)
            overdue = [i for i in self.fresh.open_items() if i.get("overdue") and (i.get("days_left") or 0) >= -1]
            if overdue:
                candidates.append((0.5, "focused", f"“{overdue[0]['title']}” is past its date"))

        last = self._last_talk()
        if last is not None and time.time() - last > 3 * 86400:
            days = int((time.time() - last) // 86400)
            candidates.append((0.75, "glad you're back", f"it's been {days} days since we talked"))

        if not candidates:
            candidates.append((0.3, "calm" if now.hour >= 21 or now.hour < 6 else "curious",
                               "it's late and the day's settled" if now.hour >= 21 or now.hour < 6
                               else "it's a quiet stretch and I'm wondering what you'll take on next"))
        candidates.sort(key=lambda c: -c[0])
        weight, feeling, why = candidates[0]
        out = {"feeling": feeling, "why": why, "intensity": round(weight, 2), "color": COLORS.get(feeling, "#7e9fd9"),
               "also": [{"feeling": f, "why": w} for _, f, w in candidates[1:3]], "at": now.isoformat(timespec="minutes")}
        self._log(now.date(), out)
        return out

    def _log(self, day: date, mood: dict[str, Any]) -> None:
        """Keep the day's strongest feeling (two weeks of it), for 'how have the last few days felt?'."""
        try:
            log_ = json.loads(self.db.get_setting(MOOD_LOG_KEY, "{}") or "{}")
        except json.JSONDecodeError:
            log_ = {}
        key = day.isoformat()
        if key not in log_ or mood["intensity"] >= log_[key].get("intensity", 0):
            log_[key] = {k: mood[k] for k in ("feeling", "why", "intensity")}
        cutoff = (day - timedelta(days=14)).isoformat()
        self.db.set_setting(MOOD_LOG_KEY, json.dumps({k: v for k, v in log_.items() if k >= cutoff}))

    def history(self) -> dict[str, dict[str, Any]]:
        try:
            return json.loads(self.db.get_setting(MOOD_LOG_KEY, "{}") or "{}")
        except json.JSONDecodeError:
            return {}


class Bond:
    # plan steps that are real milestones worth remembering together
    MILESTONE_WORDS = ("close on", "closed on", "closing", " ein", "llc", "license reissued", "keys", "move in",
                       "moved in", "launch", "first client", "certif")

    def __init__(self, db: Any, clock: Any, fresh: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.fresh = fresh
        self.anniversaries: Any = None  # the next date worth marking together (set by the app)

    def met(self) -> float:
        saved = self.db.get_setting("bond.met")
        if saved:
            return float(saved)
        try:
            row = self.db.one("SELECT MIN(ts) AS ts FROM episodes")
            first = float(row["ts"]) if row and row.get("ts") else time.time()
        except Exception:  # noqa: BLE001
            first = time.time()
        self.db.set_setting("bond.met", str(first))
        return first

    def moments(self) -> list[dict[str, Any]]:
        try:
            saved = json.loads(self.db.get_setting(MOMENTS_KEY, "[]") or "[]")
        except json.JSONDecodeError:
            saved = []
        auto: list[dict[str, Any]] = []
        if self.fresh is not None and getattr(self.fresh, "available", False):
            items = self.fresh.items()
            status = self.fresh._status()
            # a whole phase of the plan finished is a moment ("Move-in week, done")
            phases: dict[str, list[dict[str, Any]]] = {}
            for it in items:
                phases.setdefault(it.get("phase", ""), []).append(it)
            for phase, its in phases.items():
                if phase and len(its) >= 2 and all(i.get("status") in ("done", "skipped") for i in its):
                    when = max(float((status.get(i["key"]) or {}).get("at") or 0) for i in its)
                    auto.append({"date": datetime.fromtimestamp(when, self.clock.tz).date().isoformat(),
                                 "text": f"You finished every step of {phase}", "source": "plan"})
            titles = {i["key"]: i["title"] for i in items}
            for k, v in status.items():
                title = titles.get(k, k)
                if v.get("status") == "done" and any(w in f" {title.lower()}" for w in self.MILESTONE_WORDS):
                    auto.append({"date": datetime.fromtimestamp(float(v.get("at") or 0), self.clock.tz).date().isoformat(),
                                 "text": f"You finished: {title}", "source": "plan"})
        return sorted(saved + auto, key=lambda m: m.get("date", ""))

    def add_moment(self, text: str, day: str | None = None) -> dict[str, Any]:
        text = " ".join(str(text or "").split())[:200]
        if len(text) < 4:
            raise ValueError("say what the moment was")
        saved = json.loads(self.db.get_setting(MOMENTS_KEY, "[]") or "[]")
        item = {"date": day or self.clock.now().date().isoformat(), "text": text, "source": "basil"}
        if not any(m["text"].lower() == text.lower() for m in saved):
            saved.append(item)
            self.db.set_setting(MOMENTS_KEY, json.dumps(saved[-60:]))
        return item

    def talks_since(self, ts: float) -> int:
        try:
            row = self.db.one("SELECT COUNT(*) AS n FROM episodes WHERE role='user' AND ts >= ? "
                              "AND (session='console' OR session LIKE 'voice%')", (ts,))
            return int(row["n"]) if row else 0
        except Exception:  # noqa: BLE001
            return 0

    def week_line(self, mood_log: dict[str, dict[str, Any]]) -> str:
        """'How we've been' for the Sunday review: the week's most common feeling (from the daily mood log, with
        the strongest day's real reason), how much we talked and a moment from the week. Facts only, no guilt:
        a quiet week just says less. Empty when there's nothing to go on."""
        now = self.clock.now()
        days = [(now.date() - timedelta(days=d)).isoformat() for d in range(7)]
        week = {d: mood_log[d] for d in days if isinstance(mood_log.get(d), dict) and mood_log[d].get("feeling")}
        parts: list[str] = []
        if week:
            counts: dict[str, int] = {}
            for m in week.values():
                counts[m["feeling"]] = counts.get(m["feeling"], 0) + 1
            top = max(counts, key=lambda f: (counts[f], max(float(m.get("intensity") or 0)
                                                            for m in week.values() if m["feeling"] == f)))
            best_day, best = max(((d, m) for d, m in week.items() if m["feeling"] == top),
                                 key=lambda dm: float(dm[1].get("intensity") or 0))
            weekday = date.fromisoformat(best_day).strftime("%A")
            share = "every day" if counts[top] == len(week) else f"{counts[top]} of {len(week)} days"
            parts.append(f"mostly {top} ({share}; most on {weekday}, because {best.get('why', '').rstrip('.')})")
            others = sorted((f for f in counts if f != top), key=lambda f: -counts[f])[:2]
            if others:
                parts.append("also " + " and ".join(others))
        talks = self.talks_since(now.timestamp() - 7 * 86400)
        if talks:
            parts.append(f"{talks} message{'s' if talks != 1 else ''} between us")
        start = days[-1]
        moments = [m["text"] for m in self.moments() if start <= str(m.get("date", "")) <= days[0]]
        if moments:
            parts.append("worth keeping: " + "; ".join(moments[-2:]))
        if not week and not moments:
            return ""
        return "How we've been: " + ", ".join(parts) + "."

    def snapshot(self) -> dict[str, Any]:
        met = self.met()
        try:
            talks = int(self.db.one("SELECT COUNT(*) AS n FROM episodes WHERE role='user' "
                                    "AND (session='console' OR session LIKE 'voice%')")["n"])
        except Exception:  # noqa: BLE001
            talks = 0
        days = max(0, (self.clock.now().date() - datetime.fromtimestamp(met, self.clock.tz).date()).days)
        nxt = None
        if self.anniversaries is not None:
            try:
                ahead = self.anniversaries.upcoming(1)
                nxt = ahead[0] if ahead else None
            except Exception:  # noqa: BLE001
                log.debug("next anniversary unavailable", exc_info=True)
        return {"met": datetime.fromtimestamp(met, self.clock.tz).date().isoformat(), "days_together": days,
                "conversations": talks, "moments": self.moments()[-12:], "next_anniversary": nxt}


def context_line(mood: dict[str, Any], bond: dict[str, Any]) -> str:
    """One compact block for the model: how Basil feels and what they share."""
    days = bond["days_together"]
    known = "you met today" if days == 0 else f"you've known each other {days} day{'s' if days != 1 else ''}"
    moments = "; ".join(f"{m['date']}: {m['text']}" for m in bond["moments"][-4:])
    also = "; ".join(f"{a['feeling']} ({a['why']})" for a in mood.get("also") or [])
    return (f"Your mood right now: {mood['feeling']}, because {mood['why']}" + (f". Also: {also}" if also else "")
            + ". Let it color your tone lightly and name it only when it fits naturally; never make him responsible "
            f"for it.\nYou and the user: {known}, {bond['conversations']} messages so far."
            + (f" Moments you share: {moments}." if moments else ""))


def register_bond_tools(registry: Any, bond: Bond, mood: Mood) -> None:
    from ..skills.registry import Tool, obj_schema

    async def remember_moment(a: dict[str, Any], c: Any) -> Any:
        return {"saved": bond.add_moment(str(a.get("text", "")), a.get("date"))}

    async def how_basil_feels(a: dict[str, Any], c: Any) -> Any:
        return {"now": await mood.now(), "last_days": mood.history(), "us": bond.snapshot(),
                "note": "Functional feelings modeled on the user's life, not human emotions; say so honestly if asked."}

    registry.register(Tool("remember_moment", "Save a moment you and the user shared that a friend would remember "
                                              "(a win, a joke, a hard day you got through). One short sentence.",
                           obj_schema({"text": {"type": "string", "minLength": 4}, "date": {"type": "string"}},
                                      ["text"]), remember_moment, category="memory"))
    registry.register(Tool("how_basil_feels", "Your own mood now and over the last days, and your shared history "
                                              "with the user. Use when he asks how you are or how things have felt.",
                           obj_schema(), how_basil_feels, category="memory"))
