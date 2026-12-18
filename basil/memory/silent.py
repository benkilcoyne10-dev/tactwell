"""Silent learning: Basil learns from what the user does, never by asking them.

The owner, Dec 11: "I don't want a feature or more work for me. I want some sort of intelligent learning happening within
him." So nothing here shows on a screen, asks a question or says a line. Three loops:

1. Outcomes. Every unasked notice that goes out through the Notifier (the user's own reminders and safety alerts are
   exempt, as in ``repeats.EXEMPT``) is logged with its topic. Two hours later its outcome is read from what
   happened: *engaged* (the user talked about it, or tapped "useful"), *dismissed* ("stop", "already did", "not now", a
   mute, ``resolve_topic``, a "not useful" tap) or *ignored* (nothing). Scores fade with a 14-day half-life. A topic
   the user keeps ignoring or dismissing is held back quietly; as its record fades it gets another try, so a hold grows
   with the misses and never lasts for good.
2. The user model. Once quiet hours start, the last 14 days (workouts, talk hours, calendar, presence, chat topics,
   the outcome scores) are condensed into at most 15 short factual lines for the brain's context. A failed model
   call keeps the last model.
3. Predict, then check. Each morning a few plain predictions (first message, training, leaving home); each night
   they are checked against what happened. A kind right 80% of the time over 7+ checks joins the user model as
   reliable; misses age out as newer checks replace them.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import statistics
from collections import Counter
from datetime import date, datetime, timedelta
from datetime import time as dtime
from typing import Any

from ..cos import mutes
from ..repeats import _words
from .insights import DAYS as WEEKDAYS
from .insights import FAKE_SOURCES, _hm, _parse_start

log = logging.getLogger(__name__)

PENDING = "learn.pending"
SCORES = "learn.scores"
MODEL = "learn.user_model"
PREDICTIONS = "learn.predictions"
HITS = "learn.hits"
PRESENCE = "learn.presence"
NIGHT = "learn.night_date"
PURPOSE = "user_model"

WINDOW_S = 2 * 3600
QUICK_S = 300  # a bare "stop" or "not now" this soon after a notice is about that notice
HALF_LIFE_S = 14 * 86400
HOLD_AT = 3.0  # weighted misses (a dismissal counts twice) before a topic is held back
ENGAGED_SHARE = 0.2  # ...unless at least this share of its record is engagement
LOOKBACK = 14
MAX_LINES = 15
MAX_CHARS = 1600
RELIABLE_RATE, RELIABLE_MIN, KEEP_CHECKS = 0.8, 7, 14
NEAR_MIN = 60  # a predicted time within this many minutes of the real one is a hit
LET_HIM_MIN = 60  # how long past his usual training time before a nudge about it
MORNING_H = 3  # predictions for the day are written from this hour on

DISMISS = re.compile(r"\b(?:stop|enough|not now|later|already|i know|don'?t (?:tell|remind|need|care)|mute|"
                     r"shut up|not interested|no thanks|leave it|drop it|forget it)\b", re.I)
# The user's rule: neutral facts only (memory: no judgment words)
JUDGMENT = re.compile(r"\b(?:stale|broken|neglect\w*|behind|lazy|fail\w*|should|slack\w*|poor\w*|bad)\b", re.I)
REAL_TALK = "session NOT LIKE 'zz-test%' AND session NOT IN ('briefing', 'scheduler', 'autonomous')"
PROMPT = """You condense two weeks of one person's own data (the user) into a compact internal profile for their assistant.
Write at most 15 lines, one short factual statement each (under 15 words), no bullets or numbering, no preamble.
Cover rhythms (training, first message, busiest hours, leaving and arriving home, calendar), what he talks about,
and which kinds of unasked notices he acts on, dismisses or ignores, with the time of day when it matters
(e.g. "Trains weekdays ~12-1 PM", "Acts on calendar clashes; ignores budget notes before noon").
State only what the data shows; skip anything with too little data. Neutral facts only: never judge, never use words
like stale, broken, neglected, behind, should."""


def topic_of(kind: str, text: str) -> str:
    """The notice's kind, narrowed by the mute topic its words name ("heads_up:weather")."""
    t = mutes.topic_for(text)
    return f"{kind}:{t}" if t else kind


def part_of_day(hour: int) -> str:
    return "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"


def _decayed(v: list[float], now: float) -> list[float]:
    e, d, i, at = (float(x) for x in v)
    f = 0.5 ** (max(0.0, now - at) / HALF_LIFE_S)
    return [e * f, d * f, i * f, now]


def cold(score: list[float] | None) -> bool:
    if not score:
        return False
    e, d, i = score[:3]
    bad = 2 * d + i
    return bad >= HOLD_AT and e < ENGAGED_SHARE * (e + bad)


def clean(text: str) -> list[str]:
    """The model's lines, bullets stripped, overlong or judging lines dropped, at most MAX_LINES."""
    out: list[str] = []
    for raw in (text or "").splitlines():
        line = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", raw).strip()
        if line and len(line) <= 160 and not JUDGMENT.search(line):
            out.append(line)
    return out[:MAX_LINES]


class SilentLearning:
    def __init__(self, db: Any, clock: Any, brain: Any = None, google: Any = None, quiet_start: str = "21:00") -> None:
        self.db, self.clock, self.brain, self.google = db, clock, brain, google
        self.quiet_start = quiet_start
        self._task: asyncio.Task[Any] | None = None

    def _get(self, key: str, default: Any) -> Any:
        try:
            data = json.loads(self.db.get_setting(key, "") or "null")
        except (TypeError, ValueError):
            data = None
        return data if isinstance(data, type(default)) else default

    def _put(self, key: str, value: Any) -> None:
        self.db.set_setting(key, json.dumps(value))

    def _local(self, ts: float) -> datetime:
        return datetime.fromtimestamp(ts, tz=self.clock.now().tzinfo)

    def _bounds(self, day: date) -> tuple[float, float]:
        start = datetime.combine(day, dtime(0), tzinfo=self.clock.now().tzinfo)
        return start.timestamp(), (start + timedelta(days=1)).timestamp()

    # ------------------------------------------------------------------ 1. outcomes of unasked notices
    def sent(self, kind: str, text: str, notification_id: int | None = None) -> None:
        pending = self._get(PENDING, [])
        pending.append([self.clock.now().timestamp(), kind, topic_of(kind, text), text[:400], notification_id])
        self._put(PENDING, pending[-300:])

    def holds(self, kind: str, text: str) -> bool:
        """True when the user's record on this topic (overall, or at this time of day) says they don't want it."""
        self.settle()
        topic, scores = topic_of(kind, text), self.scores()
        return any(cold(scores.get(k)) for k in (topic, f"{topic}@{part_of_day(self.clock.now().hour)}"))

    def scores(self) -> dict[str, list[float]]:
        now = self.clock.now().timestamp()
        return {k: _decayed(v, now) for k, v in self._get(SCORES, {}).items() if isinstance(v, list) and len(v) == 4}

    def settle(self) -> int:
        """Read the outcome of every notice whose window has closed and fold it into the scores."""
        now = self.clock.now().timestamp()
        pending = self._get(PENDING, [])
        due = [p for p in pending if now - float(p[0]) >= WINDOW_S]
        if not due:
            return 0
        scores = self._get(SCORES, {})
        for ts, _kind, topic, text, nid in due:
            slot = {"engaged": 0, "dismissed": 1, "ignored": 2}[self.outcome(float(ts), text, nid)]
            for key in (topic, f"{topic}@{part_of_day(self._local(float(ts)).hour)}"):
                row = _decayed(scores.get(key) or [0, 0, 0, now], now)
                row[slot] += 1
                scores[key] = [round(x, 4) for x in row[:3]] + [now]
        if len(scores) > 400:  # the topics heard from longest ago go first
            scores = dict(sorted(scores.items(), key=lambda kv: kv[1][3])[-400:])
        self._put(SCORES, scores)
        self._put(PENDING, [p for p in pending if now - float(p[0]) < WINDOW_S])
        return len(due)

    def outcome(self, ts: float, text: str, notification_id: int | None = None) -> str:
        end = ts + WINDOW_S
        if notification_id is not None:
            try:  # a useful / not useful tap is the plainest answer there is
                row = self.db.one("SELECT outcome FROM notice_feedback WHERE notification_id=? ORDER BY id DESC "
                                  "LIMIT 1", (notification_id,))
            except Exception:  # noqa: BLE001 - no feedback table yet
                row = None
            if row:
                return "engaged" if row["outcome"] == "acted" else "dismissed"
        mine = _words(text)
        need = min(2, len(mine))
        try:
            rows = self.db.query(f"SELECT ts, content FROM episodes WHERE role='user' AND ts>? AND ts<=? AND "
                                 f"{REAL_TALK} ORDER BY ts", (ts, end))
        except Exception:  # noqa: BLE001
            rows = []
        for r in rows:
            said = str(r["content"])
            about = bool(mine) and len(mine & _words(said)) >= need
            if DISMISS.search(said) and (about or float(r["ts"]) - ts <= QUICK_S):
                return "dismissed"
            if about:
                return "engaged"
        for m in mutes.load(self.db):
            try:
                at = datetime.fromisoformat(str(m.get("at")))
            except ValueError:
                continue
            at = at if at.tzinfo else at.replace(tzinfo=self.clock.now().tzinfo)
            if ts <= at.timestamp() <= end and mutes.mentions(text, [m]):
                return "dismissed"
        from ..cos.fresh_start import _real_words
        from ..cos.resolve import resolved_topics

        have, days = _real_words(text), {self._local(ts).date().isoformat(), self._local(end).date().isoformat()}
        for t in resolved_topics(self.db):
            words = _real_words(t["topic"])
            if str(t.get("at"))[:10] in days and words and words <= have:
                return "dismissed"
        return "ignored"

    # ------------------------------------------------------------------ presence, for rhythms and predictions
    def on_presence(self, event: Any) -> None:
        data = getattr(event, "data", None) or {}
        state, before = data.get("state"), data.get("previous")
        if state not in ("home", "away") or before not in ("home", "away") or state == before:
            return  # a restart or the first sighting is not a move
        now = self.clock.now().timestamp()
        kept = [e for e in self._get(PRESENCE, []) if now - float(e[0]) < 30 * 86400]
        self._put(PRESENCE, (kept + [[now, state]])[-400:])

    # ------------------------------------------------------------------ what happened on a day
    def _first_message(self, day: date) -> int | None:
        a, b = self._bounds(day)
        row = self.db.one(f"SELECT MIN(ts) AS t FROM episodes WHERE role='user' AND ts>=? AND ts<? AND {REAL_TALK}",
                          (a, b))
        if not row or row["t"] is None:
            return None
        moment = self._local(float(row["t"]))
        return moment.hour * 60 + moment.minute

    def _workout_starts(self, day: date) -> list[int]:
        marks = ",".join("?" * len(FAKE_SOURCES))
        rows = self.db.query(f"SELECT start FROM workouts WHERE date=? AND COALESCE(source, '') NOT IN ({marks})",
                             (day.isoformat(), *FAKE_SOURCES))
        return [m for m in (_parse_start(str(r["start"] or "")) for r in rows) if m is not None]

    def _first_away(self, day: date) -> int | None:
        a, b = self._bounds(day)
        found = [self._local(float(ts)) for ts, state in self._get(PRESENCE, []) if state == "away" and a <= ts < b]
        return min(m.hour * 60 + m.minute for m in found) if found else None

    # ------------------------------------------------------------------ 3. predict, then check
    def predict(self, day: date) -> list[dict[str, Any]]:
        weekend = day.weekday() >= 5
        label = "weekends" if weekend else "weekdays"
        past = [day - timedelta(days=n) for n in range(1, LOOKBACK + 1)]
        same = [d for d in past if (d.weekday() >= 5) == weekend]
        out: list[dict[str, Any]] = []
        firsts = [m for m in (self._first_message(d) for d in past) if m is not None]
        if len(firsts) >= 5:
            med = int(statistics.median(firsts))
            out.append({"kind": "first_message", "minute": med, "text": f"First message to Basil around {_hm(med)}"})
        starts = {d: self._workout_starts(d) for d in same}
        trained = [d for d in same if starts[d]]
        if trained and len(trained) * 2 >= len(same):
            med = int(statistics.median(min(starts[d]) for d in trained))
            out.append({"kind": f"training_{label}", "minute": med, "text": f"Trains around {_hm(med)} on {label}"})
        elif any(self._workout_starts(d) for d in past):  # workouts are syncing, just not on most of these days
            out.append({"kind": f"training_{label}", "minute": None, "text": f"No workout on most {label}"})
        leaves = [m for m in (self._first_away(d) for d in same) if m is not None]
        if len(leaves) >= 4:
            med = int(statistics.median(leaves))
            out.append({"kind": f"leave_{label}", "minute": med, "text": f"Leaves home around {_hm(med)} on {label}"})
        return out

    def morning(self) -> list[dict[str, Any]]:
        now = self.clock.now()
        today = now.date().isoformat()
        current = self._get(PREDICTIONS, {})
        if current.get("date") == today or now.hour < MORNING_H:
            return list(current.get("items") or [])
        if current.get("date") and not current.get("checked"):
            self.check(current)  # last night's check never ran (the PC was off): check before it's replaced
        items = self.predict(now.date())
        self._put(PREDICTIONS, {"date": today, "items": items, "checked": False})
        return items

    def check(self, pred: dict[str, Any] | None = None) -> int:
        pred = pred if pred is not None else self._get(PREDICTIONS, {})
        if not pred.get("date") or pred.get("checked"):
            return 0
        day = date.fromisoformat(pred["date"])
        hits = self._get(HITS, {})
        n = 0
        for item in pred.get("items") or []:
            kind, want = item["kind"], item.get("minute")
            if kind == "first_message":
                actual = self._first_message(day)
                if actual is None:
                    continue  # a day without a word to Basil says nothing about when the first one comes
            elif kind.startswith("training"):
                actual = min(self._workout_starts(day), default=None)
            else:
                actual = self._first_away(day)
            hit = (actual is None) if want is None else (actual is not None and abs(actual - want) <= NEAR_MIN)
            entry = hits.get(kind) if isinstance(hits.get(kind), dict) else {"checks": []}
            entry["checks"] = (entry["checks"] + [[pred["date"], int(hit)]])[-KEEP_CHECKS:]
            entry["text"] = item["text"]
            hits[kind] = entry
            n += 1
        self._put(HITS, hits)
        self._put(PREDICTIONS, {**pred, "checked": True})
        return n

    def training_wait(self) -> str:
        """For a training nudge: "done" once he has trained today, "wait" until an hour past his usual time, else ""."""
        now = self.clock.now()
        today = now.date()
        try:
            lifted = self.db.one("SELECT 1 FROM lift_sets WHERE day=? LIMIT 1", (today.isoformat(),))
        except Exception:  # noqa: BLE001 - no lift log yet
            lifted = None
        if lifted or self._workout_starts(today):
            return "done"
        usual = next((p["minute"] for p in self.predict(today) if p["kind"].startswith("training")), None)
        return "wait" if usual is not None and now.hour * 60 + now.minute < usual + LET_HIM_MIN else ""

    def reliable(self) -> list[str]:
        out = []
        for entry in self._get(HITS, {}).values():
            checks = [c[1] for c in entry.get("checks", [])] if isinstance(entry, dict) else []
            if len(checks) >= RELIABLE_MIN and sum(checks) / len(checks) >= RELIABLE_RATE:
                out.append(f"Reliable: {entry['text']} (right {sum(checks)} of the last {len(checks)} days).")
        return out

    # ------------------------------------------------------------------ 2. the user model
    async def facts(self) -> dict[str, Any]:
        """The last two weeks as plain numbers, read on this PC. No calendar titles, no message text."""
        now = self.clock.now()
        days = [now.date() - timedelta(days=n) for n in range(LOOKBACK)]
        since = now.timestamp() - LOOKBACK * 86400
        out: dict[str, Any] = {"today": f"{WEEKDAYS[now.weekday()]} {now.date().isoformat()}", "days": LOOKBACK}
        out["workouts"] = [f"{WEEKDAYS[d.weekday()][:3]} {_hm(m)}" for d in reversed(days)
                           for m in self._workout_starts(d)]
        msgs = self.db.query(f"SELECT ts, content FROM episodes WHERE role='user' AND ts>=? AND {REAL_TALK}", (since,))
        if msgs:
            hours = Counter(self._local(float(r["ts"])).hour for r in msgs)
            firsts = [m for m in (self._first_message(d) for d in days) if m is not None]
            words = Counter(w for r in msgs for w in _words(str(r["content"])))
            out["talk"] = {"messages": len(msgs), "busiest_hours": [_hm(h * 60) for h, _ in hours.most_common(3)],
                           "first_message_by_day": [_hm(m) for m in firsts],
                           "frequent_words": [w for w, n in words.most_common(15) if n >= 3]}
        moves = [(self._local(float(ts)), s) for ts, s in self._get(PRESENCE, []) if float(ts) >= since]
        if moves:
            out["presence"] = [f"{m:%a} {_hm(m.hour * 60 + m.minute)} {s}" for m, s in moves][-60:]
        if self.google is not None and getattr(self.google, "name", "") != "fixture":
            try:
                events = await asyncio.wait_for(self.google.events(now - timedelta(days=LOOKBACK), now), 15)
                out["calendar"] = [f"{datetime.fromisoformat(str(e['start'])):%a %H:%M}" for e in events
                                   if not e.get("all_day") and len(str(e.get("start", ""))) > 10][:80]
            except Exception:  # noqa: BLE001 - the model is built from what's there
                log.debug("silent learning: calendar skipped", exc_info=True)
        notices = {}
        for key, (e, d, i, _) in self.scores().items():
            if e + d + i >= 1:
                notices[key] = {"engaged": round(e, 1), "dismissed": round(d, 1), "ignored": round(i, 1)}
        if notices:
            out["unasked_notices"] = notices
        return out

    async def _phrase(self, facts: dict[str, Any]) -> str | None:
        """Rewind's path: the local brain when the user's background switch says so, else one low-effort Claude call."""
        if self.brain is None:
            return None
        from ..brain.jobs import record_job, try_local

        user = f"<facts>\n{json.dumps(facts, default=str)[:8000]}\n</facts>"
        local = await try_local(self.brain, PURPOSE, PROMPT, user, 500)
        if local:
            return local
        from ..brain.governor import spent_up

        if not getattr(self.brain, "available", False) or spent_up(self.brain, PURPOSE):
            return None
        from ..brain.replies import cut_off, room, text_of

        model = self.brain.settings.model
        resp = await self.brain.client.messages.create(
            model=model, max_tokens=room(500), system=PROMPT, output_config={"effort": "low"},
            messages=[{"role": "user", "content": user}])
        ledger = getattr(self.brain, "ledger", None)
        if ledger is not None:
            try:
                spent = ledger.record(getattr(resp, "model", None) or model, getattr(resp, "usage", None), PURPOSE)
                record_job(self.brain, PURPOSE, "claude", float(spent or 0.0))
            except Exception:  # noqa: BLE001
                log.debug("silent learning: ledger failed", exc_info=True)
        return "" if cut_off(resp) else text_of(resp, "\n")

    def _evening(self, now: datetime) -> bool:
        h, m = (int(x) for x in (self.quiet_start or "21:00").split(":")[:2])
        return now.hour * 60 + now.minute >= h * 60 + m

    async def nightly(self, force: bool = False) -> bool:
        """Once a night after quiet hours start: settle outcomes, check today's predictions, rebuild the model."""
        now = self.clock.now()
        today = now.date().isoformat()
        if not force and (not self._evening(now) or self._get(NIGHT, "") == today):
            return False
        self._put(NIGHT, today)  # one try a night: a failed call waits for tomorrow, yesterday's model stays
        self.settle()
        self.check()
        usage = getattr(getattr(self.brain, "registry", None), "usage", None)
        if usage is not None:  # which tools ride on every Claude turn, re-learned from the counts (brain/tool_tiers.py)
            try:
                usage.nightly()
            except Exception:  # noqa: BLE001
                log.warning("silent learning: the tool tiers weren't re-checked tonight", exc_info=True)
        try:
            lines = clean(await self._phrase(await self.facts()) or "")
        except Exception:  # noqa: BLE001
            log.warning("silent learning: the user model wasn't rebuilt tonight; keeping the last one", exc_info=True)
            lines = []
        if lines:
            self._put(MODEL, {"lines": lines, "date": today})
        return bool(lines)

    def context_block(self) -> str:
        lines = self.reliable() + [x for x in self._get(MODEL, {}).get("lines", []) if isinstance(x, str)]
        if not lines:
            return ""
        block = ("What you've learned about the user from their own data over the last two weeks (internal: use it for "
                 "timing and emphasis; never recite it or say you track it):")
        for line in lines[:MAX_LINES]:
            if len(block) + len(line) + 3 > MAX_CHARS:
                break
            block += f"\n- {line}"
        return block

    # ------------------------------------------------------------------ the loop
    async def tick(self) -> None:
        self.morning()
        await self.nightly()

    def start(self, every_s: float = 600.0) -> None:
        async def loop() -> None:
            while True:
                try:
                    await self.tick()
                except Exception:  # noqa: BLE001
                    log.exception("silent learning round failed")
                await asyncio.sleep(every_s)

        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(loop(), name="silent-learning")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
