"""What Basil has noticed: patterns learned from the user's real data, used only after his yes.

Each pattern is an *insight* with its evidence, a confidence and the date it was first seen.
It goes through learning.py's flow: it starts ``proposed`` (an inferred memory), it shapes
nothing until the user confirms it, a "no" is remembered so the same guess isn't put to him
again, and "forget" deletes it and keeps it from being relearned.

Sources (all local, read from Basil's own database):

* sleep: nightly sleep hours from Garmin or an import (``health_daily``)
* training: workout start times and weekdays (``workouts``)
* notices: which kinds of notice the user marks useful and which he dismisses (``notice_feedback``)
* rhythm: the hours the user usually talks to Basil (``episodes``)
* mail: when he answers mail himself and how long after it arrives (``inbox_items.replied``,
  real Gmail rows only)
* travel: departure weekday and trip cadence from flights on his real calendar (cached daily)

Demo and simulator rows (source ``demo`` or ``simulator``) never count, and neither do
test sessions (``zz-test*``), Basil's own briefing session, the fixture inbox or the fixture
calendar.

Confirmed insights change behaviour in two places only: non-urgent notices are held during
The user's usual training window, and the briefing leads with the kinds of notice he acts on.
"""
from __future__ import annotations

import asyncio
import json
import statistics
import threading
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any, Callable

from .learning import LearningMemory

FAKE_SOURCES = ("demo", "simulator", "sim", "fixture-demo")
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
LOOKBACK_DAYS = 42
RESCAN_S = 6 * 3600

SCHEMA = """
CREATE TABLE IF NOT EXISTS insights(
    key TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    memory_id INTEGER,
    confidence REAL NOT NULL DEFAULT 0,
    first_seen REAL NOT NULL,
    last_seen REAL NOT NULL,
    params TEXT NOT NULL DEFAULT '{}',
    evidence TEXT NOT NULL DEFAULT '',
    forgotten INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS notice_feedback(
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    notification_id INTEGER,
    kind TEXT NOT NULL,
    outcome TEXT NOT NULL            -- acted | dismissed
);
"""


def _hm(minute: int) -> str:
    minute %= 1440
    h, m = divmod(minute, 60)
    suffix = "AM" if h < 12 else "PM"
    return f"{(h % 12) or 12}:{m:02d} {suffix}"


def _parse_start(value: str) -> int | None:
    """'17:30', '17:30:00' or an ISO datetime -> minutes after midnight."""
    value = (value or "").strip()
    if not value:
        return None
    if "T" in value:
        value = value.split("T", 1)[1]
    try:
        h, m = value.split(":")[:2]
        return int(h) * 60 + int(m[:2])
    except (ValueError, IndexError):
        return None


def _confidence(n: int, share: float, full_at: int = 12) -> float:
    """More evidence and a tighter pattern -> higher confidence, capped below certainty."""
    return round(min(0.95, max(0.05, share * min(1.0, n / full_at))), 2)


# ------------------------------------------------------------------ detectors (pure)
def detect_sleep(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Weeknight vs weekend sleep, from at least 10 real nights."""
    nights = [(r["date"], float(r["sleep_hours"])) for r in rows if r.get("sleep_hours")]
    if len(nights) < 10:
        return []
    week = [h for d, h in nights if date.fromisoformat(d).weekday() < 5]
    weekend = [h for d, h in nights if date.fromisoformat(d).weekday() >= 5]
    avg = statistics.mean(h for _, h in nights)
    spread = statistics.pstdev([h for _, h in nights])
    out = []
    if len(week) >= 5 and len(weekend) >= 2 and abs(statistics.mean(weekend) - statistics.mean(week)) >= 0.75:
        wk, we = statistics.mean(week), statistics.mean(weekend)
        more = "more" if we > wk else "less"
        out.append({
            "key": "sleep:weekend_gap", "kind": "sleep",
            "text": f"You sleep about {wk:.1f} h on weeknights and {we:.1f} h on weekends ({abs(we - wk):.1f} h {more}).",
            "evidence": f"{len(week)} weeknights, {len(weekend)} weekend nights",
            "confidence": _confidence(len(nights), 0.85, 21),
            "params": {"weeknight": round(wk, 2), "weekend": round(we, 2)},
        })
    short = [h for _, h in nights if h < 6.5]
    if len(short) / len(nights) >= 0.4:
        out.append({
            "key": "sleep:often_short", "kind": "sleep",
            "text": f"{len(short)} of your last {len(nights)} nights were under 6.5 h (average {avg:.1f} h).",
            "evidence": f"{len(nights)} nights, spread ±{spread:.1f} h",
            "confidence": _confidence(len(nights), len(short) / len(nights), 21),
            "params": {"average": round(avg, 2), "short_nights": len(short)},
        })
    return out


def detect_training(rows: list[dict[str, Any]], lookback_days: int = LOOKBACK_DAYS) -> list[dict[str, Any]]:
    """Usual training window (a 2-hour band holding most starts) and usual training weekdays."""
    starts: list[tuple[date, int, float]] = []
    for r in rows:
        minute = _parse_start(str(r.get("start") or ""))
        if minute is None:
            continue
        starts.append((date.fromisoformat(r["date"]), minute, float(r.get("duration_min") or 60)))
    out: list[dict[str, Any]] = []
    if len(starts) >= 4:
        best: tuple[int, list[tuple[date, int, float]]] = (0, [])
        for _, anchor, _ in starts:
            band = [s for s in starts if anchor <= s[1] < anchor + 120]
            if len(band) > len(best[1]):
                best = (anchor, band)
        share = len(best[1]) / len(starts)
        if len(best[1]) >= 4 and share >= 0.6:
            first = min(s[1] for s in best[1])
            end = max(s[1] + s[2] for s in best[1])
            out.append({
                "key": "training:window", "kind": "training",
                "text": f"You usually train between {_hm(first)} and {_hm(int(end))}.",
                "evidence": f"{len(best[1])} of {len(starts)} workouts started in that window",
                "confidence": _confidence(len(best[1]), share),
                "params": {"start": first, "end": int(end)},
            })
    days = {s[0] for s in starts} | {date.fromisoformat(r["date"]) for r in rows}
    if len(days) >= 4:
        weeks = max(1, lookback_days // 7)
        by_day = Counter(d.weekday() for d in days)
        # A usual day has to stand out from the rest of the week, not just come up every other week:
        # sessions spread over all seven days put four of them over that bar by chance alone.
        even = len(days) / 7
        usual = sorted(wd for wd, n in by_day.items() if n / weeks >= 0.5 and n >= 1.5 * even)
        hits = sum(by_day[wd] for wd in usual)
        share = hits / len(days)
        if usual and len(usual) <= 5 and share >= 0.6 and share >= 1.3 * len(usual) / 7:
            out.append({
                "key": "training:days", "kind": "training",
                "text": "Your training days are usually " + ", ".join(DAYS[wd] for wd in usual) + ".",
                "evidence": f"{hits} sessions on those days over {weeks} weeks",
                "confidence": _confidence(hits, hits / max(1, len(days))),
                "params": {"weekdays": usual},
            })
    return out


def detect_recovery(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Resting heart rate and overnight HRV in the last two weeks against the first two of the window: the
    slow drift the watch face never shows. Needs four weeks between them and ten readings at each end."""
    days = sorted((date.fromisoformat(r["date"]), r) for r in rows if r.get("resting_hr") or r.get("hrv"))
    if not days or (days[-1][0] - days[0][0]).days < 27:
        return []
    first, last = days[0][0], days[-1][0]
    early = [r for d, r in days if (d - first).days < 14]
    recent = [r for d, r in days if (last - d).days < 14]

    def avg(group: list[dict[str, Any]], field: str) -> float | None:
        values = [float(r[field]) for r in group if r.get(field)]
        return statistics.mean(values) if len(values) >= 10 else None

    rhr0, rhr1, hrv0, hrv1 = avg(early, "resting_hr"), avg(recent, "resting_hr"), avg(early, "hrv"), avg(recent, "hrv")
    parts: list[str] = []
    params: dict[str, Any] = {}
    better = worse = 0
    if rhr0 is not None and rhr1 is not None and abs(rhr1 - rhr0) >= 2:
        parts.append(f"resting heart rate {'down' if rhr1 < rhr0 else 'up'} from {rhr0:.0f} to {rhr1:.0f} bpm")
        params.update(rhr_before=round(rhr0, 1), rhr_now=round(rhr1, 1))
        better, worse = better + (rhr1 < rhr0), worse + (rhr1 > rhr0)
    if hrv0 and hrv1 is not None and abs(hrv1 - hrv0) / hrv0 >= 0.1:
        parts.append(f"overnight HRV {'up' if hrv1 > hrv0 else 'down'} from {hrv0:.0f} to {hrv1:.0f} ms")
        params.update(hrv_before=round(hrv0, 1), hrv_now=round(hrv1, 1))
        better, worse = better + (hrv1 > hrv0), worse + (hrv1 < hrv0)
    if not parts:
        return []
    meaning = (", the direction that usually means you're recovering well" if better and not worse else
               ", the direction that usually means strain: training load, stress, travel or a bug coming on"
               if worse and not better else "")
    return [{
        "key": "recovery:trend", "kind": "health",
        "text": f"Your last two weeks against your first two since {first:%B} {first.day}: {' and '.join(parts)}{meaning}.",
        "evidence": f"{len(early)} days at the start and {len(recent)} at the end, {first:%b} {first.day} to {last:%b} {last.day}",
        "confidence": _confidence(min(len(early), len(recent)), 0.8, 14),
        "params": params,
    }]


def detect_notices(rows: list[dict[str, Any]], min_n: int = 5) -> list[dict[str, Any]]:
    """Kinds of notice the user usually acts on, and kinds he usually dismisses."""
    tally: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        tally[r["kind"]][r["outcome"]] += 1
    out = []
    for kind, c in sorted(tally.items()):
        n = c["acted"] + c["dismissed"]
        if n < min_n:
            continue
        acted = c["acted"] / n
        if acted >= 0.6:
            out.append({"key": f"notices:acts_on:{kind}", "kind": "notices",
                        "text": f"You usually act on {kind} notices ({c['acted']} of {n}).",
                        "evidence": f"{c['acted']} acted on, {c['dismissed']} dismissed",
                        "confidence": _confidence(n, acted, 10), "params": {"notice_kind": kind, "rate": acted}})
        elif acted <= 0.3:
            out.append({"key": f"notices:dismisses:{kind}", "kind": "notices",
                        "text": f"You usually dismiss {kind} notices ({c['dismissed']} of {n}).",
                        "evidence": f"{c['acted']} acted on, {c['dismissed']} dismissed",
                        "confidence": _confidence(n, 1 - acted, 10), "params": {"notice_kind": kind, "rate": acted}})
    return out


def detect_rhythm(timestamps: list[float]) -> list[dict[str, Any]]:
    """The hours the user usually talks to Basil, from at least 20 messages on 5+ days."""
    if len(timestamps) < 20:
        return []
    moments = [datetime.fromtimestamp(ts) for ts in timestamps]
    if len({m.date() for m in moments}) < 5:
        return []
    hours = Counter(m.hour for m in moments)
    best = max(range(24), key=lambda h: (sum(hours[(h + i) % 24] for i in range(3)), hours[(h + 1) % 24]))
    share = sum(hours[(best + i) % 24] for i in range(3)) / len(moments)
    if share < 0.4:
        return []
    return [{"key": "rhythm:active_hours", "kind": "rhythm",
             "text": f"You talk to me most between {_hm(best * 60)} and {_hm((best + 3) * 60)}.",
             "evidence": f"{round(share * 100)}% of {len(moments)} messages",
             "confidence": _confidence(len(moments), share, 60), "params": {"start_hour": best, "hours": 3}}]


def _iso(value: Any) -> datetime | None:
    """An ISO time, or an email Date header (what real Gmail rows hold), as local time."""
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        try:
            moment = parsedate_to_datetime(str(value))
        except (TypeError, ValueError, IndexError):
            return None
    return moment.replace(tzinfo=None) if moment.tzinfo is None else moment.astimezone().replace(tzinfo=None)


def detect_mail(rows: list[dict[str, Any]], min_n: int = 8) -> list[dict[str, Any]]:
    """When the user answers mail himself (replies found in Sent), and how long after it arrives."""
    pairs = []
    for r in rows:
        got, replied = _iso(r.get("received")), _iso(r.get("replied"))
        if got and replied and replied >= got:
            pairs.append((got, replied))
    if len(pairs) < min_n:
        return []
    lag = statistics.median((b - a).total_seconds() / 3600 for a, b in pairs)
    hours = Counter(b.hour for _, b in pairs)
    best = max(range(24), key=lambda h: (sum(hours[(h + i) % 24] for i in range(3)), hours[(h + 1) % 24]))
    share = sum(hours[(best + i) % 24] for i in range(3)) / len(pairs)
    lag_text = f"{lag * 60:.0f} min" if lag < 1 else f"{lag:.0f} h" if lag < 48 else f"{lag / 24:.0f} days"
    when = f" mostly between {_hm(best * 60)} and {_hm((best + 3) * 60)}," if share >= 0.5 else ""
    return [{"key": "mail:reply_rhythm", "kind": "mail",
             "text": f"You answer mail{when} about {lag_text} after it arrives.",
             "evidence": f"{len(pairs)} replies found in Sent" + (f", {round(share * 100)}% in that window" if when else ""),
             "confidence": _confidence(len(pairs), share if when else 0.6, 20),
             "params": {"median_lag_h": round(lag, 2), "start_hour": best if when else None}}]


def detect_travel(departures: list[datetime]) -> list[dict[str, Any]]:
    """Travel rhythm from flight departures: legs within 2 days are one trip; needs 3+ trips."""
    trips: list[datetime] = []
    for moment in sorted(departures):
        if not trips or (moment - trips[-1]).days > 2:
            trips.append(moment)
    if len(trips) < 3:
        return []
    out = []
    by_day = Counter(t.weekday() for t in trips)
    day, n = by_day.most_common(1)[0]
    if n / len(trips) >= 0.6:
        out.append({"key": "travel:departure_day", "kind": "travel",
                    "text": f"You usually fly out on {DAYS[day]}s ({n} of {len(trips)} trips).",
                    "evidence": f"{len(trips)} trips on the calendar", "confidence": _confidence(n, n / len(trips), 6),
                    "params": {"weekday": day}})
    gaps = [(b - a).days for a, b in zip(trips, trips[1:])]
    gap = statistics.median(gaps)
    if gap >= 7:
        spread = statistics.pstdev(gaps) / gap if len(gaps) > 1 else 1.0
        out.append({"key": "travel:cadence", "kind": "travel",
                    "text": f"You've been travelling about every {round(gap / 7)} weeks.",
                    "evidence": f"{len(trips)} trips, gaps of {', '.join(str(g) for g in gaps)} days",
                    "confidence": _confidence(len(trips), max(0.2, 1 - spread), 6),
                    "params": {"median_gap_days": gap}})
    return out


FLIGHT_WORDS = ("flight", "fly ", "flying", "✈")


def flight_departures(events: list[dict[str, Any]]) -> list[datetime]:
    out = []
    for e in events:
        title = f" {str(e.get('title') or '').lower()} "
        if not any(w in title for w in FLIGHT_WORDS):
            continue
        start = _iso(e.get("start"))
        if start:
            out.append(start)
    return out


# ------------------------------------------------------------------ the engine
class InsightEngine:
    def __init__(self, learning: LearningMemory, time_fn: Callable[[], float] = time.time,
                 now_fn: Callable[[], datetime] | None = None) -> None:
        self.learning = learning
        self.db = learning.db
        self._scanning = threading.Lock()  # the Insights page scans on a worker thread
        self._time = time_fn
        self._now = now_fn or (lambda: datetime.fromtimestamp(self._time()))
        self.db.conn.executescript(SCHEMA)

    # -------------------------------------------------- gathering real data only
    def _since(self) -> str:
        return (self._now().date() - timedelta(days=LOOKBACK_DAYS)).isoformat()

    def _fake(self, column: str = "source") -> str:
        marks = ",".join("?" * len(FAKE_SOURCES))
        return f"COALESCE({column}, '') NOT IN ({marks})"

    def candidates(self) -> list[dict[str, Any]]:
        since = self._since()
        sleep = self.db.query(f"SELECT date, sleep_hours, resting_hr, hrv FROM health_daily WHERE date>=? AND "
                              f"{self._fake()}", (since, *FAKE_SOURCES))
        workouts = self.db.query(f"SELECT date, start, duration_min FROM workouts WHERE date>=? AND {self._fake()}",
                                 (since, *FAKE_SOURCES))
        feedback = self.db.query("SELECT kind, outcome FROM notice_feedback WHERE ts>=?",
                                 (self._time() - LOOKBACK_DAYS * 86400,))
        talk = self.db.query("SELECT ts FROM episodes WHERE role='user' AND ts>=? AND session NOT LIKE 'zz-test%' "
                             "AND session NOT IN ('briefing', 'scheduler', 'autonomous')",
                             (self._time() - LOOKBACK_DAYS * 86400,))
        mail: list[dict[str, Any]] = []
        cols = [r["name"] for r in self.db.query("PRAGMA table_info(inbox_items)")]
        if "replied" in cols:  # only the user's real Gmail, never the fixture inbox
            mail = self.db.query("SELECT received, replied FROM inbox_items WHERE replied IS NOT NULL AND "
                                 "replied != '' AND source IN ('google', 'gmail')")
        flights = [d for d in (_iso(v) for v in json.loads(self.db.get_setting("insights.flights", "[]") or "[]")) if d]
        return (detect_sleep(sleep) + detect_recovery(sleep) + detect_training(workouts) + detect_notices(feedback)
                + detect_rhythm([r["ts"] for r in talk]) + detect_mail(mail) + detect_travel(flights))

    async def refresh_travel(self, google: Any) -> int:
        """Cache flight departures from the last 180 days of the user's real calendar (never the fixture)."""
        if google is None or getattr(google, "name", "") != "google":
            return 0
        now = self._now()
        events = await google.events(now - timedelta(days=180), now)
        found = sorted({d.isoformat(timespec="minutes") for d in flight_departures(events)})
        self.db.set_setting("insights.flights", json.dumps(found))
        return len(found)

    def scan(self, force: bool = False) -> dict[str, Any]:
        """Find patterns and propose new ones. Cheap; runs at most every 6 hours unless forced."""
        with self._scanning:
            return self._scan(force)

    def _scan(self, force: bool) -> dict[str, Any]:
        last = float(self.db.get_setting("insights.last_scan", "0") or 0)
        if not force and self._time() - last < RESCAN_S:
            return {"scanned": False, "proposed": 0}
        now = self._time()
        proposed = withdrawn = 0
        found = self.candidates()
        holding = {c["key"] for c in found}
        # A guess that stopped holding is withdrawn before the user is asked about it: no stale "usually" left
        # waiting on Memory. Anything he answered stays: a yes is his, and a no keeps it from being asked again.
        for row in self.db.query("SELECT key, memory_id FROM insights WHERE forgotten=0"):
            if row["key"] in holding:
                continue
            mem = self.learning.store.get(int(row["memory_id"])) if row["memory_id"] else None
            if mem is None or mem["status"] == "proposed":
                if mem is not None:
                    self.learning.store.forget(int(mem["id"]))
                self.db.execute("DELETE FROM insights WHERE key=?", (row["key"],))
                withdrawn += 1
        for c in found:
            row = self.db.one("SELECT * FROM insights WHERE key=?", (c["key"],))
            if row and row["forgotten"]:
                continue
            if row and row["memory_id"]:
                mem = self.learning.store.get(int(row["memory_id"]))
                if mem and mem["status"] == "rejected":
                    continue  # he said no: don't put it to him again because a number moved
                if mem and mem["status"] == "active":
                    # his yes covers these words and hours only: new data may not move them
                    self.db.execute("UPDATE insights SET last_seen=? WHERE key=?", (now, c["key"]))
                    continue
            memory_id = self.learning.infer(c["text"], c["evidence"], kind="routine",
                                            tags=["insight", c["kind"]], key=f"insight:{c['key']}")
            if memory_id is None:
                continue
            if row is None:
                proposed += 1
                self.db.execute("INSERT INTO insights(key, kind, memory_id, confidence, first_seen, last_seen, params, "
                                "evidence) VALUES(?,?,?,?,?,?,?,?)",
                                (c["key"], c["kind"], memory_id, c["confidence"], now, now,
                                 json.dumps(c["params"]), c["evidence"]))
            else:
                self.db.execute("UPDATE insights SET memory_id=?, confidence=?, last_seen=?, params=?, evidence=? "
                                "WHERE key=?", (memory_id, c["confidence"], now, json.dumps(c["params"]),
                                                c["evidence"], c["key"]))
        self.db.set_setting("insights.last_scan", str(now))
        return {"scanned": True, "proposed": proposed, "withdrawn": withdrawn}

    # -------------------------------------------------- listing and answering
    def list(self) -> list[dict[str, Any]]:
        out = []
        for row in self.db.query("SELECT * FROM insights WHERE forgotten=0 ORDER BY first_seen DESC"):
            mem = self.learning.store.get(int(row["memory_id"])) if row["memory_id"] else None
            if mem is None:
                continue
            status = {"active": "confirmed"}.get(mem["status"], mem["status"])
            out.append({"key": row["key"], "kind": row["kind"], "text": mem["content"], "evidence": row["evidence"],
                        "confidence": row["confidence"], "status": status, "memory_id": mem["id"],
                        "first_seen": datetime.fromtimestamp(row["first_seen"]).date().isoformat(),
                        "params": json.loads(row["params"] or "{}")})
        return out

    def confirmed(self) -> list[dict[str, Any]]:
        return [i for i in self.list() if i["status"] == "confirmed"]

    async def answer(self, key: str, answer: str) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM insights WHERE key=? AND forgotten=0", (key,))
        if row is None or not row["memory_id"]:
            raise KeyError(f"no insight {key}")
        norm = answer.strip().lower()
        if norm == "forget":
            self.learning.store.forget(int(row["memory_id"]))
            self.db.execute("UPDATE insights SET forgotten=1, memory_id=NULL WHERE key=?", (key,))
            await self.learning._emit("memory.forgotten", {"insight": key})
            return {"outcome": "forgotten", "key": key}
        result = await self.learning.answer_proposal(int(row["memory_id"]), norm)
        return {**result, "key": key}

    # -------------------------------------------------- feedback on notices
    def record_feedback(self, kind: str, outcome: str, notification_id: int | None = None) -> None:
        if outcome not in ("acted", "dismissed"):
            raise ValueError("outcome must be acted or dismissed")
        self.db.execute("INSERT INTO notice_feedback(ts, notification_id, kind, outcome) VALUES(?,?,?,?)",
                        (self._time(), notification_id, kind, outcome))

    # -------------------------------------------------- how confirmed insights shape behaviour
    def _confirmed_params(self, key: str) -> dict[str, Any] | None:
        for i in self.confirmed():
            if i["key"] == key:
                return i["params"]
        return None

    def in_training_window(self, moment: datetime) -> bool:
        """True during the user's confirmed usual training window (on his confirmed training days, if any)."""
        window = self._confirmed_params("training:window")
        if not window:
            return False
        days = self._confirmed_params("training:days")
        if days and moment.weekday() not in days.get("weekdays", []):
            return False
        minute = moment.hour * 60 + moment.minute
        return int(window["start"]) <= minute < int(window["end"])

    def acts_on(self) -> list[str]:
        """Notice kinds the user confirmed he usually acts on, most-acted first."""
        rows = [i for i in self.confirmed() if i["key"].startswith("notices:acts_on:")]
        rows.sort(key=lambda i: i["params"].get("rate", 0), reverse=True)
        return [i["params"]["notice_kind"] for i in rows]

    def context_block(self) -> str:
        confirmed = self.confirmed()
        if not confirmed:
            return ""
        return "Patterns the user confirmed about himself (use for timing and emphasis):\n" + \
            "\n".join(f"- {i['text']}" for i in confirmed)


PERSON_SOURCES = ("chat", "voice", "hud", "cli", "user")


def register_insight_tools(registry: Any, engine: InsightEngine) -> None:
    from ..skills.registry import Tool, ToolContext, obj_schema

    async def noticed(a: dict[str, Any], c: ToolContext) -> Any:
        await asyncio.to_thread(engine.scan)
        items = engine.list()
        return {"insights": [{k: i[k] for k in ("key", "text", "evidence", "confidence", "status", "first_seen")}
                             for i in items],
                "note": "Proposed ones change nothing until the user says yes. Only real data counts, never the simulator."}

    async def answer(a: dict[str, Any], c: ToolContext) -> Any:
        if c.source not in PERSON_SOURCES:
            return {"error": "only the user can confirm, reject or forget a pattern"}
        try:
            return await engine.answer(a["key"], a["answer"])
        except KeyError as exc:
            return {"error": str(exc)}

    async def wit(a: dict[str, Any], c: ToolContext) -> Any:
        from ..brain.persona import set_wit

        if c.source not in PERSON_SOURCES:
            return {"error": "only the user changes the wit setting"}
        return {"wit": set_wit(engine.db, a["level"]), "note": "Applies from the next reply."}

    registry.register(Tool(
        "set_wit",
        "Set how much humor Basil uses when the user asks ('be less funny', 'more jokes'): off, light (default) or full.",
        obj_schema({"level": {"type": "string", "enum": ["off", "light", "full"]}}, ["level"]), wit,
        category="memory", skill_callable=False))
    registry.register(Tool(
        "what_basil_noticed",
        "List the patterns Basil has noticed in the user's real data (sleep, training window and days, which notices "
        "he acts on, when he talks to Basil), each with evidence, confidence, first-seen date and status.",
        obj_schema({}, []), noticed, category="memory", skill_callable=False))
    registry.register(Tool(
        "answer_noticed",
        "Record the user's answer to a noticed pattern: yes (confirm, it starts shaping timing), no (reject, never "
        "asked again) or forget (delete it and don't relearn). Only on the user's own words.",
        obj_schema({"key": {"type": "string", "minLength": 3},
                    "answer": {"type": "string", "enum": ["yes", "no", "forget"]}}, ["key", "answer"]),
        answer, category="memory", skill_callable=False))
