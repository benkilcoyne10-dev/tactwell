"""Daily aside: once a day, one dry observation from real data on the Us page.

("I kept 47 emails out of your way this week. Cash App sent 6 of them on its own.") Only when the user's wit setting
is light or full, never while something's wrong (an open alert, or Basil's mood is concerned or gentle), and
never the same kind of aside twice in a week or the same words twice ever. The day's aside stays the same all
day. Every number comes from Basil's own records; with too little to say, there's no aside.
"""
from __future__ import annotations

import json
import logging
import statistics
import time
from datetime import date, datetime, timedelta
from typing import Any

log = logging.getLogger(__name__)
KEY = "aside.log"
KIND_GAP_DAYS = 7
KEEP_DAYS = 120
NOT_PEOPLE = ("autonomous", "briefing", "scheduler", "skill", "scout", "review", "hold")


def _hm(hours: float) -> str:
    h, m = divmod(int(round(hours * 60)), 60)
    return f"{h} h {m:02d} m" if m else f"{h} h"


class DailyAside:
    def __init__(self, db: Any, clock: Any, roadmap: Any = None, fresh: Any = None, mood: Any = None,
                 escalator: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.roadmap = roadmap
        self.fresh = fresh
        self.mood = mood
        self.escalator = escalator

    # ------------------------------------------------------------------ log
    def _log(self) -> dict[str, dict[str, str]]:
        try:
            data = json.loads(self.db.get_setting(KEY, "{}") or "{}")
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    def _save(self, log_: dict[str, dict[str, str]], today: date) -> None:
        cut = (today - timedelta(days=KEEP_DAYS)).isoformat()
        self.db.set_setting(KEY, json.dumps({d: v for d, v in log_.items() if d >= cut}))

    # ------------------------------------------------------------------ gates
    async def _something_wrong(self) -> bool:
        if self.escalator is not None and getattr(self.escalator, "open", None):
            return True
        if self.mood is not None:
            try:
                feeling = str((await self.mood.now()).get("feeling") or "")
            except Exception:  # noqa: BLE001
                return False
            return feeling in ("concerned", "gentle")
        return False

    # ------------------------------------------------------------------ what there is to say
    def candidates(self, now: datetime) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        today = now.date()
        week_ago = now.timestamp() - 7 * 86400
        try:  # emails Basil kept quiet this week, and who sent the most of them
            rows = self.db.query("SELECT sender FROM inbox_items WHERE status='quiet' AND source NOT IN ('fixture','demo') "
                                 "AND created_at>=?", (week_ago,))
            if len(rows) >= 10:
                counts: dict[str, int] = {}
                for r in rows:
                    name = str(r["sender"] or "").split("<")[0].strip().strip('"') or "someone"
                    counts[name] = counts.get(name, 0) + 1
                top, n = max(counts.items(), key=lambda kv: kv[1])
                tail = (f" {top} sent every one of them." if n == len(rows) else
                        f" {top} sent {n} of them on its own." if n >= 3 else "")
                out.append(("quiet_mail", f"I kept {len(rows)} emails out of your way this week.{tail}"))
        except Exception:  # noqa: BLE001
            log.debug("aside: inbox count failed", exc_info=True)
        try:  # how often the user talked to Basil yesterday
            y0 = datetime.combine(today - timedelta(days=1), datetime.min.time(), tzinfo=now.tzinfo).timestamp()
            rows = self.db.query("SELECT session FROM episodes WHERE role='user' AND ts>=? AND ts<?", (y0, y0 + 86400))
            n = sum(1 for r in rows if not str(r["session"]).startswith("zz-") and str(r["session"]) not in NOT_PEOPLE)
            if n >= 5:
                out.append(("talks", f"You talked to me {n} times yesterday. I'll take it as a compliment."))
        except Exception:  # noqa: BLE001
            log.debug("aside: episode count failed", exc_info=True)
        if self.roadmap is not None:
            try:  # what the overnight runs shipped
                night = self.roadmap.overnight(now.replace(tzinfo=None), include_seen=True)
                n = len(night.get("items") or [])
                if n >= 3 and now.hour < 14:
                    out.append(("overnight", f"I shipped {n} things overnight while you slept. I don't sleep, "
                                             "so it wasn't much of a sacrifice."))
            except Exception:  # noqa: BLE001
                log.debug("aside: overnight count failed", exc_info=True)
        if self.fresh is not None and getattr(self.fresh, "available", False):
            done = [i for i in self.fresh.items() if i["status"] == "done" and (i.get("updated_at") or 0) >= week_ago]
            if len(done) >= 3:
                out.append(("plan_week", f"{len(done)} plan steps done this week. I'd call that momentum, if anyone asked."))
        try:  # a night at or over his usual: the only kind of sleep aside (never a nudge about a short one)
            rows = self.db.query("SELECT date, sleep_hours FROM health_daily WHERE source='garmin' AND sleep_hours>0 "
                                 "AND date>=? ORDER BY date", ((today - timedelta(days=29)).isoformat(),))
            last = next((r for r in rows if r["date"] == today.isoformat()), None)
            usual = [r["sleep_hours"] for r in rows if r["date"] != today.isoformat()]
            if last is not None and len(usual) >= 10:
                med = statistics.median(usual)
                if last["sleep_hours"] >= med + 0.25:
                    out.append(("sleep", f"{_hm(last['sleep_hours'])} of sleep last night, {_hm(last['sleep_hours'] - med)} "
                                         "over your usual. Whatever you did, do it again."))
        except Exception:  # noqa: BLE001
            log.debug("aside: sleep read failed", exc_info=True)
        return out

    # ------------------------------------------------------------------ today's aside
    async def today(self, wit: str) -> dict[str, str]:
        now = self.clock.now()
        today = now.date()
        if wit not in ("light", "full") or await self._something_wrong():
            return {"text": "", "key": ""}
        log_ = self._log()
        if today.isoformat() in log_:
            entry = log_[today.isoformat()]
            return {"key": str(entry.get("key") or ""), "text": str(entry.get("text") or "")}
        recent_kinds = {v.get("key") for d, v in log_.items() if d >= (today - timedelta(days=KIND_GAP_DAYS)).isoformat()}
        said = {v.get("text") for v in log_.values()}
        fresh = [(k, t) for k, t in self.candidates(now) if k not in recent_kinds and t not in said]
        if not fresh:
            return {"text": "", "key": ""}
        key, text = fresh[today.toordinal() % len(fresh)]
        log_[today.isoformat()] = {"key": key, "text": text, "at": str(int(time.time()))}
        self._save(log_, today)
        return {"key": key, "text": text}
