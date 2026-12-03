"""Quarterly reset (BACKLOG §23): at each quarter's end, the retrospective drafted from real data and next quarter's
missions proposed with targets.

Slice 1 (2026-11-29): ``draft()`` builds both, plain code with no model call, from the missions board (each mission's
reading, target, status and pace), the decision log and the user's lessons filed in the quarter. A proposed target comes
only from a measured pace (the mission's own readings carried to the end of next quarter, rounded); with no pace,
or a target already reached, the proposal says so and leaves the number for the user instead of inventing one. Nothing
changes on the board: proposals are facts to decide on, not advice, and only the user's yes changes a mission.
``due()`` is true in a quarter's last ten days, when the draft is worth reading; Basil then says so once per quarter
(from 9 AM, with the quarter's counts). The user accepts a number through the missions tool ("set my coaching target to 7")
or with one tap on Mission Control's Quarterly reset card (GET /api/quarterly), which sets that target and its date
and offers Undo.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, timedelta
from typing import Any

log = logging.getLogger(__name__)
DUE_DAYS = 10


def quarter(d: date) -> tuple[date, date, str]:
    """(first day, last day, "Q4 2026") of the quarter d is in."""
    q = (d.month - 1) // 3
    start = date(d.year, q * 3 + 1, 1)
    end = date(d.year + (q == 3), (q * 3 + 3) % 12 + 1, 1) - timedelta(days=1)
    return start, end, f"Q{q + 1} {d.year}"


def next_quarter(d: date) -> tuple[date, date, str]:
    return quarter(quarter(d)[1] + timedelta(days=1))


def _n(v: Any) -> str:
    return f"{float(v):g}"


def propose(r: dict[str, Any], today: date) -> dict[str, Any]:
    """Next quarter for one mission, from its own numbers only."""
    _, nq_end, nq = next_quarter(today)
    name, unit = r.get("name") or r.get("id"), r.get("unit") or ""
    value, target = r.get("value"), r.get("target")
    deadline = date.fromisoformat(r["deadline"]) if r.get("deadline") else None
    per_day = (r.get("pace") or {}).get("per_day")
    base = {"id": r.get("id"), "name": name, "unit": unit, "value": value, "target": None}
    if value is None:
        return {**base, "action": "keep", "why": "no real data yet, so no target to carry forward"}
    if target is None and r.get("status") != "done":
        return {**base, "action": "set_target", "why": f"at {_n(value)} {unit} with no target yet; the number is yours to set"}
    if r.get("status") == "done" or (target and float(value) >= float(target)):
        return {**base, "action": "set_next", "why": f"reached {_n(target or value)} {unit}; the next target is yours to set"}
    if r.get("kind") == "rate":
        return {**base, "action": "keep", "target": target, "why": f"a weekly rate: {_n(value)} of {_n(target)} {unit} now"}
    if deadline and deadline < today:
        return {**base, "action": "redate", "target": target,
                "why": f"the {deadline.isoformat()} deadline passed at {_n(value)} of {_n(target)} {unit}: a new date, or close it"}
    if deadline and deadline <= quarter(today)[1]:
        return {**base, "action": "keep", "target": target,
                "why": f"{_n(target)} {unit} is due {deadline.isoformat()}, before {nq} starts; at {_n(value)} now, it "
                       "carries over only with a new date"}
    if deadline and deadline <= nq_end:
        return {**base, "action": "keep", "target": target,
                "why": f"{_n(target)} {unit} is due {deadline.isoformat()}, inside {nq}"}
    if per_day and per_day > 0.001:
        to_end = (nq_end - today).days
        carried = round(float(value) + float(per_day) * to_end)
        # "by" and "was" are what one tap on the HUD needs: the number's date, and what it would replace (for Undo)
        return {**base, "action": "target", "target": carried, "by": nq_end.isoformat(), "was": target,
                "was_deadline": r.get("deadline"),
                "why": f"at the pace of the last weeks ({float(per_day):.2g} {unit} a day), about {carried} {unit} by "
                       f"{nq_end.isoformat()}"}
    return {**base, "action": "keep", "target": target,
            "why": "no measured pace yet, so the target stays as it is"}


class QuarterlyReset:
    def __init__(self, missions: Any, clock: Any, decisions: Any = None, lessons: Any = None, db: Any = None,
                 notify: Any = None) -> None:
        self.missions, self.clock, self.decisions, self.lessons = missions, clock, decisions, lessons
        self.db, self.notify = db, notify
        self._task: asyncio.Task[None] | None = None

    async def announce_if_due(self) -> str | None:
        """Once per quarter, in its last ten days from 9 AM: that the draft is ready, with the quarter's counts."""
        if self.db is None or self.notify is None or not self.due() or self.clock.now().hour < 9:
            return None
        d = self.draft()
        key = f"quarterly.told.{d['quarter']}"
        if not d["missions"] or self.db.get_setting(key, ""):
            return None
        counts = ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in sorted(d["counts"].items()))
        numbers = sum(1 for p in d["proposals"] if p["action"] == "target")
        left = f"{d['days_left']} day{'' if d['days_left'] == 1 else 's'} left" if d["days_left"] else "its last day"
        said = (f"{d['quarter']} has {left}: missions {counts}. Your {d['next']} draft is ready, with {numbers} "
                f"target{'' if numbers == 1 else 's'} carried from measured pace. Ask me for your quarterly reset.")
        await self.notify("letter", said)
        self.db.set_setting(key, self.clock.now().date().isoformat())
        return said

    def start(self, every_s: float = 1800.0) -> None:
        async def loop() -> None:
            while True:
                try:
                    await self.announce_if_due()
                except Exception:  # noqa: BLE001
                    log.exception("quarterly reset notice failed")
                await asyncio.sleep(every_s)

        self._task = asyncio.get_running_loop().create_task(loop(), name="quarterly-reset")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    def _today(self) -> date:
        return self.clock.now().date()

    def due(self) -> bool:
        today = self._today()
        return (quarter(today)[1] - today).days < DUE_DAYS

    def _in(self, rows: list[dict[str, Any]], start: date, end: date) -> list[dict[str, Any]]:
        return [r for r in rows if start.isoformat() <= str(r.get("day") or "") <= end.isoformat()]

    def draft(self) -> dict[str, Any]:
        today = self._today()
        start, end, label = quarter(today)
        _, _, nq = next_quarter(today)
        try:
            rows = [r for r in self.missions.board().get("missions", []) if r.get("state") != "dropped"]
        except Exception:  # noqa: BLE001 - a broken board gives an empty retro, never a guessed one
            rows = []
        counts: dict[str, int] = {}
        for r in rows:
            counts[str(r.get("status") or "unknown")] = counts.get(str(r.get("status") or "unknown"), 0) + 1
        decided: list[dict[str, Any]] = []
        learned: list[dict[str, Any]] = []
        try:
            if self.decisions is not None:
                decided = self._in(self.decisions.recent(50), start, end)
            if self.lessons is not None:
                learned = self._in(self.lessons.recent(50), start, end)
        except Exception:  # noqa: BLE001
            pass
        proposals = [propose(r, today) for r in rows]
        return {"quarter": label, "start": start.isoformat(), "end": end.isoformat(), "next": nq,
                "days_left": (end - today).days, "due": self.due(),
                "missions": [{"id": r.get("id"), "line": r.get("line") or r.get("name"), "status": r.get("status")}
                             for r in rows],
                "counts": counts, "decisions": [{"what": d["what"], "day": d["day"]} for d in decided[:8]],
                "lessons": [{"situation": x["situation"], "day": x["day"]} for x in learned[:8]],
                "proposals": proposals}


def text(d: dict[str, Any]) -> str:
    """The retrospective and the proposals as a short readable draft."""
    c = d["counts"]
    head = f"{d['quarter']} retrospective ({d['days_left']} days left): " + ", ".join(
        f"{n} {k.replace('_', ' ')}" for k, n in sorted(c.items())) + "." if c else f"{d['quarter']}: no missions yet."
    lines = [head, ""]
    lines += [f"- {m['line']}" for m in d["missions"]]
    if d["decisions"]:
        lines += ["", "Decided this quarter: " + "; ".join(x["what"] for x in d["decisions"]) + "."]
    if d["lessons"]:
        lines += ["Lessons filed: " + "; ".join(x["situation"] for x in d["lessons"]) + "."]
    lines += ["", f"Proposed for {d['next']} (nothing changes until you say so):"]
    for p in d["proposals"]:
        tgt = f" → {p['target']:g} {p['unit']}" if isinstance(p.get("target"), (int, float)) else ""
        lines.append(f"- {p['name']}{tgt}: {p['why']}.")
    return "\n".join(lines)


def register_quarterly_tools(registry: Any, reset: QuarterlyReset) -> None:
    from ..skills.registry import Tool, obj_schema

    async def handle(a: dict[str, Any], c: Any) -> Any:
        d = reset.draft()
        return {**d, "text": text(d),
                "note": "Every number is from his missions board, decision log and lessons. Proposals are facts to "
                        "decide on, not advice; nothing on the board changes without the user's yes."}

    registry.register(Tool(
        "quarterly_reset",
        "The quarter's retrospective (each mission's real reading and status, decisions made and lessons filed this "
        "quarter) and next quarter's missions proposed with targets carried from each mission's measured pace. Use "
        "for 'draft my quarterly reset', 'how did this quarter go?', 'what should next quarter's targets be?'.",
        obj_schema({}), handle, category="cos"))
