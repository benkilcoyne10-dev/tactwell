"""Accountability with receipts (BACKLOG "Accountability with receipts"): The user commits to a number in his own words
("50 signatures by Sunday", "4 training days this week") and Basil asks once, under the reply: Hold you to it?
The morning after the deadline Basil checks the real number, the same one the mission tracks, and reports it
plainly: what the user said, what happened, the difference, what came in since he said it. No guilt, no lecture.

Only numbers Basil can check are caught. Each unit maps to a mission's metric: signatures to the school board
seat, paying clients to the coaching launch, training days (workouts, lifts) to strength, list items to the move.
A commitment with no real count behind it is left alone, because a receipt Basil can't back up isn't one. Rules only
(no model call), person sources only, and nothing is held without his yes.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any

from .promises import DUE_WORDS, HEDGE, PERSON_SOURCES, due_date

log = logging.getLogger(__name__)

_ASK, _HELD, _NO = "receipts.pending", "receipts.held", "receipts.declined"
ASK_TTL_S = 2 * 86400
REPORT_HOUR = 8  # the morning after the deadline, so the whole day counts
# unit words -> the mission whose real metric checks them
UNITS: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (re.compile(r"signatures?", re.I), "school-board", "signatures"),
    (re.compile(r"(?:paying )?clients?", re.I), "coaching", "paying clients"),
    (re.compile(r"(?:training days?|workouts?|lifts?|gym (?:days?|sessions?)|training sessions?)", re.I), "strength",
     "training days"),
    (re.compile(r"(?:(?:move )?list items?|things? (?:off|on) the (?:move )?list)", re.I), "maple-ave", "list items"),
)
NUMBER = re.compile(r"\b(\d{1,4})\s+(" + "|".join(p.pattern for p, _, _ in UNITS) + r")\b", re.I)
WEEK = re.compile(r"\bthis week\b", re.I)


def detect(text: str, today: date) -> dict[str, Any] | None:
    """The first checkable commitment in the user's words, as {target, unit, mission, due, said}, or None."""
    raw = " ".join(str(text or "").split())
    for s in re.split(r"(?<=[.!;])\s+", raw):
        s = s.strip()
        if not s or s.endswith("?") or HEDGE.search(s) or re.match(r"^(?:how|what|did|do|does|is|are)\b", s, re.I):
            continue
        m = NUMBER.search(s)
        if not m:
            continue
        rest = s[m.end():]
        due = None
        if WEEK.search(rest):
            due = today + timedelta(days=6 - today.weekday())  # Sunday ends the week
        elif (d := DUE_WORDS.search(rest)) is not None:
            due = due_date(d.group(1), today)
        if due is None:
            continue  # a number with no deadline isn't a commitment to check
        target = int(m.group(1))
        unit_text = m.group(2)
        mission, unit = next((mid, label) for p, mid, label in UNITS if p.fullmatch(unit_text))
        if target <= 0:
            continue
        return {"target": target, "unit": unit, "mission": mission, "due": due.isoformat(), "said": s[:200]}
    return None


def receipt_line(c: dict[str, Any], now_value: float | None) -> str:
    """The receipt itself: what he said, what happened, the difference. Plain, no guilt."""
    due = date.fromisoformat(c["due"])
    when = due.strftime("%A")
    said = f"you said {c['target']} {c['unit']} by {when}"
    if now_value is None:
        return f"Receipt: {said}, but I have no real count to check it against, so I can't tell you how it went."
    got = int(now_value) if float(now_value).is_integer() else round(float(now_value), 1)
    since = ""
    base = c.get("baseline")
    if c.get("mission") == "maple-ave" and isinstance(base, (int, float)):
        # the move list only counts up: "5 list items by Sunday" means 5 more than when he said it
        gain = got - base
        verdict = "done" if gain >= c["target"] else f"{c['target'] - gain:g} short"
        return f"Receipt: {said}. {gain:g} checked off since you said it: {verdict}."
    if isinstance(base, (int, float)) and got != base and c.get("mission") != "strength":
        since = f" {got - base:+g} since you said it."
    if got >= c["target"]:
        extra = got - c["target"]
        return f"Receipt: {said}. The count is {got}: done{f', with {extra:g} to spare' if extra else ''}.{since}"
    return f"Receipt: {said}. The count is {got}, {c['target'] - got:g} short.{since}"


class Receipts:
    def __init__(self, db: Any, clock: Any, missions: Any, notify: Any = None, bus: Any = None) -> None:
        self.db, self.clock, self.missions, self.notify, self.bus = db, clock, missions, notify, bus
        self._task: asyncio.Task[Any] | None = None

    # ------------------------------------------------------------------ storage
    def _load(self, key: str) -> list[Any]:
        try:
            data = json.loads(self.db.get_setting(key, "[]") or "[]")
        except ValueError:
            return []
        return data if isinstance(data, list) else []

    def _save(self, key: str, rows: list[Any], keep: int = 50) -> None:
        self.db.set_setting(key, json.dumps(rows[-keep:]))

    def value(self, mission_id: str) -> float | None:
        """The mission's real number right now (the same one Mission Control shows), or None without data."""
        try:
            rows = self.missions.board(include_inactive=True).get("missions", [])
        except Exception:  # noqa: BLE001
            log.debug("receipts: missions unavailable", exc_info=True)
            return None
        row = next((r for r in rows if r.get("id") == mission_id), None)
        v = (row or {}).get("value")
        return float(v) if isinstance(v, (int, float)) else None

    def value_by(self, mission_id: str, due: date) -> float | None:
        """What the commitment is judged on. Training days are counted over the week ending on the due date: the
        mission's rolling 7 days, read the morning after, would already have dropped the first of them."""
        now = self.value(mission_id)
        kpis = getattr(self.missions, "kpis", None)
        if mission_id != "strength" or now is None or kpis is None:
            return now
        return float(len(kpis._training_days(due - timedelta(days=6), due)))

    # ------------------------------------------------------------------ asking
    def pending(self) -> list[dict[str, Any]]:
        cutoff = self.clock.now().timestamp() - ASK_TTL_S
        return [p for p in self._load(_ASK) if p.get("at", 0) >= cutoff]

    def held(self) -> list[dict[str, Any]]:
        return [c for c in self._load(_HELD) if not c.get("reported")]

    async def observe(self, text: str, source: str = "chat", session: str = "console") -> dict[str, Any] | None:
        if source not in PERSON_SOURCES or session.startswith("zz-test"):
            return None
        now = self.clock.now()
        found = detect(text, now.date())
        if not found:
            return None
        if found["said"].lower() in self._load(_NO) or any(p["said"] == found["said"] for p in self.pending()):
            return None
        base = self.value(found["mission"])
        if base is None:
            return None  # no real count behind it: a receipt Basil couldn't back up isn't one
        item = {**found, "baseline": base, "id": f"r{int(now.timestamp() * 1000)}", "at": now.timestamp()}
        self._save(_ASK, (self.pending() + [item])[-5:])
        if self.bus is not None:
            await self.bus.publish("receipt.proposed", item)
        return item

    async def answer(self, rid: str, hold: bool) -> dict[str, Any] | None:
        rows = self.pending()
        item = next((p for p in rows if p["id"] == rid), None)
        if item is None:
            raise KeyError(rid)
        self._save(_ASK, [p for p in rows if p["id"] != rid])
        if not hold:
            self._save(_NO, self._load(_NO) + [item["said"].lower()])
            return None
        held = {k: item[k] for k in ("id", "target", "unit", "mission", "due", "said", "baseline")}
        self._save(_HELD, self._load(_HELD) + [held])
        if self.bus is not None:
            await self.bus.publish("receipt.held", held)
        return held

    def board(self) -> list[dict[str, Any]]:
        """What the user committed to, each with where the real number stands now."""
        return [{**c, "now": self.value(c["mission"])} for c in self.held()]

    # ------------------------------------------------------------------ the receipt
    async def check(self, now: datetime | None = None) -> list[str]:
        """Report every commitment whose deadline has passed (the morning after). Returns what was said."""
        now = now or self.clock.now()
        rows = self._load(_HELD)
        said: list[str] = []
        for c in rows:
            if c.get("reported"):
                continue
            due = date.fromisoformat(c["due"])
            if now.date() <= due or now.hour < REPORT_HOUR:
                continue
            line = receipt_line(c, self.value_by(c["mission"], due))
            c["reported"] = now.timestamp()
            said.append(line)
            if self.notify is not None:
                try:
                    await self.notify(line)
                except Exception:  # noqa: BLE001
                    log.debug("receipt notice failed", exc_info=True)
        if said:
            # read again: The user may have held a new one while the notice went out; only the reported marks are ours
            marks = {c["id"]: c["reported"] for c in rows if c.get("reported")}
            self._save(_HELD, [{**c, "reported": marks[c["id"]]} if c["id"] in marks else c
                               for c in self._load(_HELD)])
        return said

    def start(self, every_s: float = 1800.0) -> None:
        async def loop() -> None:
            while True:
                try:
                    await self.check()
                except Exception:  # noqa: BLE001
                    log.exception("receipts check failed")
                await asyncio.sleep(every_s)

        self._task = asyncio.get_running_loop().create_task(loop(), name="receipts")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)


def register_receipt_tools(registry: Any, receipts: Receipts) -> None:
    from ..skills.registry import Tool, obj_schema

    async def hold_me_to_it(a: dict[str, Any], c: Any) -> Any:
        rows = receipts.pending()
        if not rows:
            return {"held": None, "note": "No commitment is waiting for a yes."}
        rid = str(a.get("id") or rows[-1]["id"])
        try:
            return {"held": await receipts.answer(rid, a.get("hold") is not False)}
        except KeyError:
            return {"error": "no such commitment"}

    async def commitments(a: dict[str, Any], c: Any) -> Any:
        return {"commitments": receipts.board()}

    registry.register(Tool("hold_me_to_it", "When Basil asked \"hold you to it?\" about a number the user committed to "
                           "(\"50 signatures by Sunday\"), record his answer: hold=true keeps it, and the morning after "
                           "the deadline Basil reports the real count; hold=false drops it for good.",
                           obj_schema({"hold": {"type": "boolean"}, "id": {"type": "string"}}, ["hold"]),
                           hold_me_to_it, category="tasks", timeout_s=10))
    registry.register(Tool("commitments", "The numbers the user committed to and is being held to, each with its "
                           "deadline and where the real count stands now.", obj_schema(), commitments,
                           category="tasks", timeout_s=10))
