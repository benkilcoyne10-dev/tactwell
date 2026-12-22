"""Monthly letter from Basil: on the 1st, one page on last month across every mission.

What moved (each mission's first and last reading of the month, from the missions' own daily history), the best
week (the Monday-to-Sunday week the most missions moved forward), what slipped (behind or at risk now, or no
movement all month), and three bets for the new month (the open missions' next moves, most urgent first). All of
it is plain code over real readings: a mission with no readings that month is said to have none, never guessed.

It writes itself on the 1st from 8 AM (once; a notice says it's ready, held for quiet hours) and on request with
the tool. When the local brain is up, it redrafts the letter in Basil's own voice ($0.00, on the user's hardware); the
draft is kept only if every number in it is one of the real readings and every mission is still named, otherwise the
template stands. Memory shows the newest letter (GET /api/letter, with ?month=YYYY-MM for an older one).
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, timedelta
from typing import Any

log = logging.getLogger(__name__)

KEY = "letter."  # + YYYY-MM
SKIPPED = "letter_skipped."  # + YYYY-MM: a month with no readings at all (a new install), never written
RANK = {"at_risk": 0, "behind": 1, "on_track": 2, "unknown": 3, "done": 4}
NUM = re.compile(r"(?<![\w.])[+-]?\d+(?:\.\d+)?")
VOICE_PROMPT = (
    "You are Basil, the user's personal assistant and friend, writing him a one-page letter about last month. Rewrite the "
    "facts below as a warm, direct letter in plain prose (four to six short paragraphs, no headings, no bullets): what "
    "moved, the best week, what is behind or didn't move, and the three bets for the new month. Use only the numbers in the facts, "
    "exactly as written, and name every mission. Say what's true neutrally: never call anything stale, broken or "
    "neglected, no guilt, no generic advice. Open with the month, no greeting by name, and sign off \"Basil\".")


def grounded(draft: str, letter: dict[str, Any]) -> bool:
    """A draft is kept only if it invents no number, drops no mission, and is a real letter (not a stub or a ramble)."""
    text = (draft or "").strip()
    if not (200 <= len(text) <= 4000) or not text.rstrip(" .!").endswith("Basil"):
        return False
    allowed = {float(n) for n in NUM.findall(f"{letter['text']} {letter.get('title', '')}")}
    for n in NUM.findall(text):
        if float(n) not in allowed and abs(float(n)) not in allowed:
            return False
    low = text.lower()
    return all(m["name"].lower() in low for m in letter["moved"])


def month_bounds(year: int, month: int) -> tuple[date, date]:
    first = date(year, month, 1)
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    return first, nxt - timedelta(days=1)


def last_month(today: date) -> tuple[int, int]:
    d = today.replace(day=1) - timedelta(days=1)
    return d.year, d.month


def _readings(days: dict[str, Any]) -> list[tuple[date, float]]:
    out = []
    for k, v in (days or {}).items():
        try:
            out.append((date.fromisoformat(k), float(v)))
        except (TypeError, ValueError):
            continue
    return sorted(out)


def _fmt(v: float) -> str:
    return f"{v:g}"


def compose(rows: list[dict[str, Any]], history: dict[str, Any], year: int, month: int) -> dict[str, Any]:
    first, last = month_bounds(year, month)
    title = f"{first:%B %Y}"
    moved: list[dict[str, Any]] = []
    weeks: dict[date, set[str]] = {}
    for m in rows:
        pts = _readings(history.get(m["id"]) or {})
        inside = [(d, v) for d, v in pts if first <= d <= last]
        if not inside:
            moved.append({"id": m["id"], "name": m["name"], "start": None, "end": None, "delta": None,
                          "line": f"{m['name']}: no readings in {first:%B}."})
            continue
        before = [(d, v) for d, v in pts if d < first]
        start = before[-1][1] if before else inside[0][1]
        end = inside[-1][1]
        unit = m.get("unit") or ""
        delta = end - start
        sign = f"+{_fmt(delta)}" if delta > 0 else _fmt(delta)
        line = (f"{m['name']}: {_fmt(start)} → {_fmt(end)} {unit} ({sign})" if delta else
                f"{m['name']}: held at {_fmt(end)} {unit}").strip()
        moved.append({"id": m["id"], "name": m["name"], "start": start, "end": end, "delta": delta, "line": line + "."})
        prev = start
        for d, v in inside:  # the weeks this mission moved forward in (a weekly habit: any week it was kept up)
            if v > prev or (m.get("kind") == "rate" and v > 0):
                weeks.setdefault(d - timedelta(days=d.weekday()), set()).add(m["id"])
            prev = v
    best = None
    if weeks:
        wk = max(weeks, key=lambda w: (len(weeks[w]), -w.toordinal()))
        end_wk = wk + timedelta(days=6)
        best = {"monday": wk.isoformat(), "missions": len(weeks[wk]),
                "line": f"Best week: {wk:%b} {wk.day}–{end_wk:%b} {end_wk.day}, "
                        f"{len(weeks[wk])} mission{'s' if len(weeks[wk]) != 1 else ''} moved forward."}
    by_id = {r["id"]: r for r in moved}
    slipped = []
    for m in rows:
        r = by_id.get(m["id"])
        if m.get("status") in ("behind", "at_risk"):
            slipped.append(f"{m['name']} is {str(m.get('status_label') or m['status']).lower().replace('_', ' ')}"
                           + (f" ({m['line'].split(': ', 1)[-1].rstrip('.')})" if m.get("line") else ""))
        elif r and r["delta"] == 0 and m.get("kind") != "rate" and m.get("status") != "done":
            slipped.append(f"{m['name']} didn't move all month")
    open_ = sorted((m for m in rows if m.get("status") != "done" and m.get("next_move")),
                   key=lambda m: (RANK.get(m.get("status"), 3), m["days_left"] if m.get("days_left") is not None else 9999))
    bets = [{"mission": m["id"], "name": m["name"], "move": m["next_move"]["move"],
             "why": m["next_move"].get("why", "")} for m in open_[:3]]
    parts = [f"Here's {first:%B}."]
    parts += [r["line"] for r in moved]
    if best:
        parts.append(best["line"])
    if slipped:
        parts.append("Behind or not moving: " + "; ".join(slipped) + ".")
    if bets:
        parts.append("Three bets for " + f"{last + timedelta(days=1):%B}: "
                     + "; ".join(f"{b['move']} ({b['name']})" for b in bets) + ".")
    parts.append("Basil")
    return {"month": f"{year:04d}-{month:02d}", "title": title, "moved": moved, "best_week": best,
            "slipped": slipped, "bets": bets, "text": "\n\n".join(parts), "by": "template"}


class MonthlyLetter:
    def __init__(self, db: Any, clock: Any, missions: Any, notify: Any = None, at_hour: int = 8,
                 brain: Any = None) -> None:
        self.db, self.clock, self.missions = db, clock, missions
        self.notify, self.at_hour, self.brain = notify, at_hour, brain
        self._task: Any = None

    async def _voice(self, out: dict[str, Any]) -> str | None:
        """Basil's own draft on the local brain, or None (no local brain, it failed, or it strayed from the facts)."""
        local = getattr(self.brain, "local", None)
        try:
            if local is None or not await local.ready():
                return None
            draft = await local.complete(VOICE_PROMPT, f"<facts>\n{out['text']}\n</facts>", 900)
        except Exception as exc:  # noqa: BLE001 - the template stands
            log.warning("monthly letter draft failed: %s", exc)
            return None
        draft = (draft or "").strip()
        if not grounded(draft, out):
            log.info("monthly letter draft set aside: a number or a mission didn't match the readings")
            return None
        return draft

    async def write(self, year: int | None = None, month: int | None = None) -> dict[str, Any]:
        """The letter, in Basil's voice when the local brain gives a grounded draft; the template otherwise."""
        out = self.letter(year, month, keep=False)
        if kept := self.saved(out["month"]):
            return kept
        draft = await self._voice(out)
        if draft:
            out = {**out, "template": out["text"], "text": draft, "by": "local"}
        self._keep(out)
        return out

    def due(self) -> bool:
        """From 8 AM on the 1st until last month's letter exists, later days included if the laptop slept (a restart
        doesn't write it twice)."""
        now = self.clock.now()
        if now.day == 1 and now.hour < self.at_hour:
            return False
        y, m = last_month(now.date())
        month = f"{y:04d}-{m:02d}"
        return not self.db.get_setting(f"{KEY}{month}", "") and not self.db.get_setting(f"{SKIPPED}{month}", "")

    async def write_if_due(self) -> dict[str, Any] | None:
        if not self.due():
            return None
        draft = self.letter(keep=False)
        if not any(r["delta"] is not None for r in draft["moved"]):  # nothing was read that month: no letter, no notice
            self.db.set_setting(f"{SKIPPED}{draft['month']}", "1")
            return None
        out = await self.write()
        if self.notify is not None:
            moved = sum(1 for r in out["moved"] if r["delta"])
            await self.notify("letter", f"Your {out['title']} letter is ready: {moved} mission"
                                        f"{'s' if moved != 1 else ''} moved, {len(out['slipped'])} behind or not moving, and three "
                                        f"bets for the new month. Ask me for your monthly letter.")
        return out

    def start(self, every_s: float = 1800.0) -> None:
        import asyncio
        import logging

        async def loop() -> None:
            while True:
                try:
                    await self.write_if_due()
                except Exception:  # noqa: BLE001
                    logging.getLogger(__name__).exception("monthly letter failed")
                await asyncio.sleep(every_s)

        self._task = asyncio.get_running_loop().create_task(loop(), name="monthly-letter")

    async def stop(self) -> None:
        import asyncio

        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    def months(self) -> list[str]:
        """Every month a letter was written for, newest first."""
        rows = self.db.query("SELECT key FROM settings WHERE key LIKE ? ORDER BY key DESC", (f"{KEY}%",))
        return [r["key"][len(KEY):] for r in rows if re.fullmatch(r"\d{4}-\d{2}", r["key"][len(KEY):])]

    def saved(self, month: str | None = None) -> dict[str, Any] | None:
        """A written letter as it was kept (Basil's voice when he drafted it), without writing anything; the newest
        when no month is given. None when there isn't one."""
        months = self.months()
        key = month if month else (months[0] if months else None)
        if not key or key not in months:
            return None
        try:
            out = json.loads(self.db.get_setting(f"{KEY}{key}", "") or "{}")
        except ValueError:
            return None
        return out if isinstance(out, dict) and out.get("text") else None

    def view(self, month: str | None = None) -> dict[str, Any]:
        """For Memory: the kept letter (or last month's template, written now, when none exists yet) plus every
        month there's a letter for."""
        out = self.saved(month)
        if out is None and not month:
            out = self.letter(keep=False)  # a read never writes: the 1st's own letter and notice still come
            if not any(r["delta"] is not None for r in out["moved"]):  # a new install: no letter about a month it never saw
                out = None
        return {"letter": out, "months": self.months()}

    def _keep(self, out: dict[str, Any]) -> None:
        """Keep a finished month's letter. A month still under way is never kept: it would block the real one."""
        if out["month"] < f"{self.clock.now():%Y-%m}":
            self.db.set_setting(f"{KEY}{out['month']}", json.dumps(out))

    def letter(self, year: int | None = None, month: int | None = None, keep: bool = True) -> dict[str, Any]:
        """The kept letter for that month (default last month), else one composed now."""
        if year is None or month is None:
            year, month = last_month(self.clock.now().date())
        if kept := self.saved(f"{year:04d}-{month:02d}"):
            return kept
        rows = self.missions.board()["missions"]
        try:
            history = json.loads(self.db.get_setting("missions.history", "") or "{}")
        except ValueError:
            history = {}
        out = compose(rows, history if isinstance(history, dict) else {}, year, month)
        if keep:
            self._keep(out)
        return out


def register_letter_tools(registry: Any, letters: MonthlyLetter) -> None:
    from ..skills.registry import Tool, obj_schema

    async def monthly_letter(a: dict[str, Any], c: Any) -> Any:
        try:
            y, m = (int(x) for x in str(a["month"]).split("-")[:2]) if a.get("month") else (None, None)
            if y is None:
                out = await letters.write()
            else:
                out = await letters.write(y, m)
        except (ValueError, TypeError) as exc:
            return {"error": f"month is YYYY-MM ({exc})"}
        return {**out, "note": "Read the letter as written; every number is from his mission history."}

    registry.register(Tool(
        "monthly_letter", "Basil's one-page letter on a month across the user's missions: what moved (first and last "
                          "readings), the best week, what is behind or didn't move, and three bets for the next month. month: YYYY-MM "
                          "(default last month).",
        obj_schema({"month": {"type": "string"}}), monthly_letter, category="cos", timeout_s=20))
