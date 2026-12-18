""""Where did that number come from?": the source and date behind a mission or KPI figure in the last reply.
No model call. A figure the user typed is called typed in by hand; anything not named in the last reply is left to
the model."""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from .instant import _norm

_ASK = re.compile(r"^(?:and )?(?:where (?:did|does) (?:that|this|the) (?:number|figure) come from"
                  r"|where(?:'d| did) you get (?:that|this)(?: number| figure)?)$", re.I)
# KPI key -> where its number is read from
_KPI_FROM = {
    "sleep": "your watch's nights", "training": "your logged workouts", "habits": "your habit check-ins",
    "clients": "the coaching CRM, which you fill in by hand", "coursework": "your course list",
    "promises": "the open promises list", "fresh_start": "the move-and-launch list you tick off by hand",
    "answer_time": "my own logs", "spend": "my own usage records, at list prices", "errors": "my own logs",
    "nudges": "my own notification records", "waiting_on_you": "my own task board",
}
# KPI key -> the newest entry behind it, where there is a dated table
_NEWEST = {"sleep": "SELECT MAX(date) d FROM health_daily WHERE sleep_hours IS NOT NULL",
           "training": "SELECT MAX(date) d FROM workouts"}


def _day(iso: str) -> str:
    d = date.fromisoformat(str(iso)[:10])
    return f"{d:%b} {d.day}"


class Figures:
    def __init__(self, db: Any, clock: Any, missions: Any, kpis: Any, lastturn: Any) -> None:
        self.db, self.clock, self.missions, self.kpis, self.lastturn = db, clock, missions, kpis, lastturn

    async def sources(self, said: str) -> list[str]:
        today = self.clock.now().date().isoformat()
        out: list[str] = []
        text = said.lower()
        for row in self.missions.board()["missions"]:
            name = row["name"].lower()
            if name not in text or row.get("value") is None:
                continue
            text = text.replace(name, " ")  # "Strength training" must not also match the Training KPI
            if row.get("metric") == "manual":
                when = f" on {_day(row['value_at'])}" if row.get("value_at") else "; I don't have the date"
                out.append(f"{row['name']}: typed in by hand{when}.")
            else:
                out.append(f"{row['name']}: read from {row['source']}, as of {_day(today)}.")
        for group in (await self.kpis.scorecard())["groups"]:
            for item in group["kpis"]:
                if not re.search(rf"\b{re.escape(item['label'].lower())}\b", text) or item.get("value") is None:
                    continue
                where = _KPI_FROM.get(item["key"], "my own records")
                line = f"{item['label']}: from {where}, read {_day(today)}"
                if item["key"] in _NEWEST:
                    newest = self.db.one(_NEWEST[item["key"]])
                    if newest and newest["d"]:
                        line += f"; the newest entry is {_day(newest['d'])}"
                out.append(line + ".")
        return out[:3]

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        if not person or not _ASK.match(_norm(text.strip(" .?!"))) or self.lastturn.last is None:
            return None
        lines = await self.sources(self.lastturn.last["said"])
        if lines and self.lastturn.private is not None and not await self.lastturn.private():
            return "Ask me that when it's just you, or from your phone.", "figures"
        return (" ".join(lines), "figures") if lines else None
