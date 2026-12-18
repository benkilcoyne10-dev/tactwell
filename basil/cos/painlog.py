"""Pain journal: a quick neck/shoulder rating, and what it tends to follow.

The user says "neck's a 4 today, sauna last night" and Basil keeps the day's rating (0 to 10, per area; the latest
rating that day wins) plus any tags he mentions (sauna, cold, ruck). Once there are enough rated days, Basil
compares the rating with the day before: sleep (Garmin), training minutes (Garmin workouts), a ruck (a Garmin
workout called a ruck/hike, or the user's tag), sauna and cold. A pattern is only reported when each side has at
least three days and the averages differ by a point or more, always with the counts, and always as a pattern,
not a cause. Simulator data never counts. Nothing here is medical advice.

Injury watch puts the two together: an area's ratings up a point or more this week against the three weeks
before, while workout minutes run at 1.3 times those weeks or higher. Both have to move before Basil says
anything unasked, once per area per week, on screen only.
"""
from __future__ import annotations

import re
import statistics
import time
from datetime import date, timedelta
from typing import Any

from .bedtime import REAL

SCHEMA = """
CREATE TABLE IF NOT EXISTS pain_log(
    day TEXT NOT NULL,
    area TEXT NOT NULL,
    rating INTEGER NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    PRIMARY KEY(day, area)
);
CREATE TABLE IF NOT EXISTS pain_tags(
    day TEXT NOT NULL,
    tag TEXT NOT NULL,
    PRIMARY KEY(day, tag)
);
"""
AREAS = ("neck", "shoulder", "back")
TAGS = ("sauna", "cold", "ruck")
MIN_DAYS = 8
MIN_SIDE = 3
MIN_DIFF = 1.0
_RUCK = re.compile(r"ruck|hik", re.I)
# the sauna and cold plunge log: one tap or one sentence, then the nights that followed
RECOVERY = {"sauna": "sauna", "cold": "cold plunge"}
_LOG = re.compile(r"^(?:log(?: a| my)?|i (?:just )?(?:did|took|had)(?: a| the| my)?) (?P<tag>sauna|cold plunge)"
                  r"(?: session)?(?: (?P<when>today|yesterday|last night))?$", re.I)
_EFFECT = re.compile(r"^(?:what does|how does) (?:the |my |a )?(?P<tag>sauna|cold plunge) "
                     r"(?:do (?:for|to)|affect) my (?:sleep|hrv|recovery)$", re.I)
# injury watch: this week against the three weeks before it
LOAD_UP = 1.3        # workout minutes at this multiple of his usual week, or higher
MIN_EXTRA = 60       # ... and at least this many minutes more, so a near-empty month never trips it
PAIN_UP = 1.0        # average rating up by a point or more
PAIN_FLOOR = 3.0     # ... and averaging at least this much now
MIN_RATINGS = 2      # on each side
_ASK = re.compile(r"^(?:basil[, ]+)?(?:(?:show me )?(?:the |my )?injury watch|am i overdoing it|"
                  r"am i about to get hurt)$")


def norm_area(area: str) -> str:
    a = (area or "neck").strip().lower()
    for word in re.findall(r"[a-z]+", a):  # "lower back" and "my neck" are the back and the neck
        for known in AREAS:
            if word.startswith(known[:4]):
                return known
    return "neck" if "trap" in a else a[:20] or "neck"


class PainLog:
    offer_buttons = True  # one-tap sauna and cold plunge buttons; a new install is not offered them

    def __init__(self, db: Any, clock: Any) -> None:
        self.undo: Any = None  # set by the app
        self.db = db
        self.clock = clock
        self.db.conn.executescript(SCHEMA)

    def log(self, rating: int, area: str = "neck", note: str = "", day: str = "",
            tags: list[str] | None = None) -> dict[str, Any]:
        rating = int(rating)
        if not 0 <= rating <= 10:
            raise ValueError("rate it 0 to 10")
        when = date.fromisoformat(day) if day else self.clock.now().date()
        if when > self.clock.now().date():
            raise ValueError("that day hasn't happened yet")
        area = norm_area(area)
        self.db.execute("INSERT INTO pain_log(day, area, rating, note, created_at) VALUES(?,?,?,?,?) "
                        "ON CONFLICT(day, area) DO UPDATE SET rating=excluded.rating, "
                        "note=CASE WHEN excluded.note='' THEN pain_log.note ELSE excluded.note END, "
                        "created_at=excluded.created_at",
                        (when.isoformat(), area, rating, " ".join((note or "").split())[:200], time.time()))
        for tag in tags or []:
            self.tag(tag, when.isoformat())
        return {"day": when.isoformat(), "area": area, "rating": rating}

    def tag(self, tag: str, day: str = "") -> str:
        t = (tag or "").strip().lower()
        t = next((k for k in TAGS if t.startswith(k[:4]) or (k == "cold" and "plunge" in t)), "")
        if not t:
            raise ValueError(f"tags are {', '.join(TAGS)}")
        when = day or self.clock.now().date().isoformat()
        self.db.execute("INSERT OR IGNORE INTO pain_tags(day, tag) VALUES(?,?)", (when, t))
        return t

    # ---------------------------------------------------------------- sauna and cold plunge
    def untag(self, tag: str, day: str = "") -> None:
        self.db.execute("DELETE FROM pain_tags WHERE day=? AND tag=?",
                        (day or self.clock.now().date().isoformat(), tag))

    def after(self, tag: str, days: int = 120) -> str | None:
        """HRV and sleep on the nights after a logged day against the other nights; None until each side has
        MIN_SIDE real nights. Nights before the first log don't count as "without"."""
        since = (self.clock.now().date() - timedelta(days=days)).isoformat()
        logged = {r["day"] for r in self.db.query("SELECT day FROM pain_tags WHERE tag=? AND day>=?", (tag, since))}
        if not logged:
            return None
        rows = self.db.query(f"SELECT date, hrv, sleep_hours FROM health_daily WHERE date>? AND {REAL}", (min(logged),))
        parts = []
        for field, show in (("hrv", "HRV {:.0f} ms vs {:.0f}"), ("sleep_hours", "sleep {:.1f} h vs {:.1f}")):
            yes: list[float] = []
            no: list[float] = []
            for r in rows:  # a night is filed under the morning it ended, so it follows the day before
                if r[field] is not None:
                    prev = (date.fromisoformat(r["date"]) - timedelta(days=1)).isoformat()
                    (yes if prev in logged else no).append(float(r[field]))
            if len(yes) >= MIN_SIDE and len(no) >= MIN_SIDE:
                parts.append(show.format(statistics.mean(yes), statistics.mean(no)) + f" ({len(yes)} vs {len(no)} nights)")
        if not parts:
            return None
        return f"The night after a {RECOVERY[tag]}, against other nights: {'; '.join(parts)}."

    def effect(self, tag: str) -> str:
        said = self.after(tag)
        if said:
            return said + " A pattern in your logs, not a cause."
        n = (self.db.one("SELECT COUNT(*) AS n FROM pain_tags WHERE tag=?", (tag,)) or {}).get("n", 0)
        return (f"Not enough yet: {n} {RECOVERY[tag]} day{'' if n == 1 else 's'} logged. I compare once Garmin has "
                f"{MIN_SIDE} nights after one and {MIN_SIDE} other nights.")

    def recovery_log(self) -> dict[str, Any] | None:
        if not self.offer_buttons:
            return None
        today = self.clock.now().date().isoformat()
        done = {r["tag"] for r in self.db.query("SELECT tag FROM pain_tags WHERE day=?", (today,))}
        return {"buttons": [[t, name.capitalize(), t in done] for t, name in RECOVERY.items()],
                "note": " ".join(line for line in (self.after(t) for t in RECOVERY) if line)}

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        if not person:
            return None
        t = text.strip(" .?!")
        m = _EFFECT.match(t)
        if m:
            return self.effect("sauna" if m["tag"].lower() == "sauna" else "cold"), "recovery_effect"
        m = _LOG.match(t)
        if not m:
            return None
        back = (m["when"] or "").lower() in ("yesterday", "last night")
        day = (self.clock.now().date() - timedelta(days=int(back))).isoformat()
        had = {r["tag"] for r in self.db.query("SELECT tag FROM pain_tags WHERE day=?", (day,))}
        tag = self.tag(m["tag"], day)
        if self.undo is not None and tag not in had:
            await self.undo.record("row", f"{RECOVERY[tag]} log", {"table": "pain_tags", "where": {"day": day, "tag": tag}},
                                   source="voice")
        return f"Logged: {RECOVERY[tag]}, {'yesterday' if back else 'today'}.", "recovery_log"

    def recent(self, days: int = 14) -> list[dict[str, Any]]:
        since = (self.clock.now().date() - timedelta(days=days)).isoformat()
        return self.db.query("SELECT day, area, rating, note FROM pain_log WHERE day>=? ORDER BY day DESC, area",
                             (since,))

    # ---------------------------------------------------------------- what it tends to follow
    def _factors(self, day: date) -> dict[str, Any]:
        prev = (day - timedelta(days=1)).isoformat()
        h = self.db.one("SELECT sleep_hours FROM health_daily WHERE date=? AND source != 'demo'", (day.isoformat(),))
        w = self.db.query("SELECT kind, duration_min FROM workouts WHERE date=? AND source != 'demo'", (prev,))
        tags = {r["tag"] for r in self.db.query("SELECT tag FROM pain_tags WHERE day=?", (prev,))}
        return {"sleep": (h or {}).get("sleep_hours"),
                "training": sum(float(r.get("duration_min") or 0) for r in w) if w else None,
                "ruck": "ruck" in tags or any(_RUCK.search(str(r.get("kind") or "")) for r in w),
                "sauna": "sauna" in tags, "cold": "cold" in tags}

    def patterns(self, area: str = "neck", days: int = 90) -> dict[str, Any]:
        area = norm_area(area)
        since = (self.clock.now().date() - timedelta(days=days)).isoformat()
        rows = self.db.query("SELECT day, rating FROM pain_log WHERE area=? AND day>=? ORDER BY day", (area, since))
        out: dict[str, Any] = {"area": area, "days": len(rows), "found": [],
                               "note": "Patterns in the user's own logs, not causes and not medical advice."}
        if len(rows) < MIN_DAYS:
            out["need"] = MIN_DAYS - len(rows)
            return out
        data = [(int(r["rating"]), self._factors(date.fromisoformat(r["day"]))) for r in rows]
        found = []

        def compare(name: str, hi_label: str, lo_label: str, split: list[tuple[int, bool]]) -> None:
            yes = [r for r, flag in split if flag]
            no = [r for r, flag in split if not flag]
            if len(yes) < MIN_SIDE or len(no) < MIN_SIDE:
                return
            a, b = statistics.mean(yes), statistics.mean(no)
            if abs(a - b) >= MIN_DIFF:
                found.append({"factor": name, "with": round(a, 1), "without": round(b, 1), "n_with": len(yes),
                              "n_without": len(no), "diff": round(a - b, 1),
                              "text": f"{area.title()} pain averages {a:.1f} {hi_label} vs {b:.1f} {lo_label} "
                                      f"({len(yes)} vs {len(no)} days)"})

        for name, cut_label in (("sleep", "hours of sleep"), ("training", "training minutes the day before")):
            vals = [(r, f[name]) for r, f in data if f[name] is not None]
            if len(vals) >= 2 * MIN_SIDE:
                mid = statistics.median(v for _, v in vals)
                if name == "sleep":
                    compare("short sleep", f"after under {mid:g} h of sleep", "otherwise",
                            [(r, v < mid) for r, v in vals])
                else:
                    compare("heavy training", f"after {mid:g}+ training minutes the day before", "otherwise",
                            [(r, v >= mid and v > 0) for r, v in vals])
        for tag, label in (("ruck", "the day after a ruck"), ("sauna", "the day after sauna"),
                           ("cold", "the day after a cold plunge")):
            compare(tag, label, "otherwise", [(r, bool(f[tag])) for r, f in data])
        out["found"] = sorted(found, key=lambda f: -abs(f["diff"]))
        return out

    # ---------------------------------------------------------------- injury watch
    def _load(self) -> dict[str, Any] | None:
        """Workout minutes this week and in a usual week before it; None until two of those three weeks have any."""
        today = self.clock.now().date()
        rows = self.db.query(f"SELECT date, duration_min FROM workouts WHERE date>? AND date<=? AND {REAL}",
                             ((today - timedelta(days=28)).isoformat(), today.isoformat()))
        weeks = [0.0, 0.0, 0.0, 0.0]  # 0 is the last seven days
        for r in rows:
            weeks[(today - date.fromisoformat(r["date"])).days // 7] += float(r["duration_min"] or 0)
        if sum(1 for w in weeks[1:] if w > 0) < 2:
            return None
        now, usual = weeks[0], sum(weeks[1:]) / 3
        return {"week_min": round(now), "usual_min": round(usual),
                "up": now >= LOAD_UP * usual and now - usual >= MIN_EXTRA}

    def watch(self) -> dict[str, Any]:
        """Each area rated in the last four weeks: is it rising, and is training load rising with it?"""
        today = self.clock.now().date()
        rows = self.db.query("SELECT day, area, rating FROM pain_log WHERE day>? AND day<=? ORDER BY day",
                             ((today - timedelta(days=28)).isoformat(), today.isoformat()))
        week_start = (today - timedelta(days=6)).isoformat()
        load = self._load()
        areas = []
        for area in sorted({r["area"] for r in rows}):
            now = [r["rating"] for r in rows if r["area"] == area and r["day"] >= week_start]
            before = [r["rating"] for r in rows if r["area"] == area and r["day"] < week_start]
            item: dict[str, Any] = {"area": area, "need_week": max(0, MIN_RATINGS - len(now)),
                                    "need_before": max(0, MIN_RATINGS - len(before))}
            if item["need_week"] or item["need_before"]:
                item["state"] = "need"
            else:
                a, b = statistics.mean(now), statistics.mean(before)
                item.update(week=round(a, 1), before=round(b, 1))
                rising = a - b >= PAIN_UP and a >= PAIN_FLOOR
                item["state"] = "quiet" if not rising else "flag" if load and load["up"] else "pain_up"
            item["text"] = self._say(item, load)
            areas.append(item)
        areas.sort(key=lambda i: ("flag", "pain_up", "quiet", "need").index(i["state"]))
        say = " ".join(i["text"] for i in areas) or \
            "Injury watch has no pain ratings from the last four weeks to go on."
        return {"areas": areas, "load": load, "say": say,
                "note": "A pattern in the user's own logs, not a diagnosis and not medical advice."}

    @staticmethod
    def _say(item: dict[str, Any], load: dict[str, Any] | None) -> str:
        area = item["area"]
        if item["state"] == "need":
            parts = [f"{n} more from {when}" for n, when in
                     ((item["need_week"], "this week"), (item["need_before"], "the three weeks before")) if n]
            return f"{area.title()}: injury watch needs {' and '.join(parts)} to compare."
        pain = f"{area} averaged {item['week']:g} this week against {item['before']:g} in the three weeks before"
        mins = f"{load['week_min']} training minutes against a usual {load['usual_min']}" if load else ""
        if item["state"] == "flag":
            return (f"Injury watch: your {pain}, with {mins}. Both are up together. "
                    "That's a pattern in your logs, not a diagnosis.")
        if item["state"] == "pain_up":
            tail = f"Training hasn't jumped: {mins}." if load else "There isn't enough training history to compare."
            return f"Your {pain}. {tail}"
        return f"Your {pain}: no rise to flag."

    async def alert(self, notifier: Any) -> list[str]:
        """Tell the user, once per area per week, when pain and load are up together. On screen, never aloud."""
        sent = []
        today = self.clock.now().date()
        for item in self.watch()["areas"]:
            if item["state"] != "flag":
                continue
            key = f"pain.watch.{item['area']}"
            last = self.db.get_setting(key, "")
            if last and (today - date.fromisoformat(last)).days < 7:
                continue
            self.db.set_setting(key, today.isoformat())  # first, so a failed send never repeats
            await notifier.notify("injury_watch", item["text"], speak=False)
            sent.append(item["area"])
        return sent

    def answer(self, text: str) -> str | None:
        t = re.sub(r"\s+", " ", str(text or "").strip().lower().rstrip("!.?"))
        return self.watch()["say"] if _ASK.match(t) else None


def register_pain_tools(registry: Any, pain: PainLog) -> None:
    from ..skills.registry import Tool, obj_schema

    async def logging_(a: dict[str, Any], c: Any) -> Any:
        saved = pain.log(int(a["rating"]), str(a.get("area") or "neck"), str(a.get("note") or ""),
                         str(a.get("day") or ""), [str(t) for t in a.get("tags") or []])
        for t in a.get("yesterday_tags") or []:
            pain.tag(str(t), (date.fromisoformat(saved["day"]) - timedelta(days=1)).isoformat())
        return {"saved": saved, "patterns": pain.patterns(saved["area"]), "injury_watch": pain.watch()}

    async def patterns(a: dict[str, Any], c: Any) -> Any:
        return {**pain.patterns(str(a.get("area") or "neck")), "recent": pain.recent(), "injury_watch": pain.watch()}

    registry.register(Tool("pain_log", "Log the user's neck/shoulder pain rating (0-10) for today or a given day, with "
                                       "sauna/cold/ruck tags for that day or the day before when he mentions them.",
                           obj_schema({"rating": {"type": "integer", "minimum": 0, "maximum": 10},
                                       "area": {"type": "string", "description": "neck, shoulder or back"},
                                       "note": {"type": "string"}, "day": {"type": "string"},
                                       "tags": {"type": "array", "items": {"type": "string"}},
                                       "yesterday_tags": {"type": "array", "items": {"type": "string"}}},
                                      ["rating"]), logging_, category="health"))
    registry.register(Tool("pain_patterns", "What the user's pain ratings tend to follow (sleep, training load, rucks, "
                                            "sauna, cold) from his own logs and Garmin, with day counts, plus the "
                                            "injury watch (pain and training load up together). Patterns, not causes; "
                                            "never medical advice.",
                           obj_schema({"area": {"type": "string"}}), patterns, category="health"))
