"""Weekly war council: on Sunday evening (or when the user asks) Basil reviews every mission from real data, names the
three bets for next week and proposes calendar blocks for them that wait for the user's yes.

Everything that matters is computed in code: what moved (each mission's reading now against a week ago, from the
missions' daily history), what slipped and why (its status with the pace or the blocker behind it), the bets (the
next move of the three missions that need it most) and the blocks (the first free 90 minutes on separate days next
week, from the real calendar; a demo calendar is never read). One model call a week turns that into a short
summary in Basil's voice; its cost is recorded in the usage ledger and shown. Without a brain the summary is
written in code. Nothing is ever put on the calendar: Basil's Google access is read-only, so a block the user says yes
to is marked accepted for him to add.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, time, timedelta
from typing import Any

from .weekend import free_blocks

log = logging.getLogger(__name__)

KEY = "warcouncil."           # + the council's Sunday, ISO
OPENS = time(17, 0)           # Sunday from 5 PM the council is due
BLOCK_MIN = 90                # a proposed block is this long
WINDOW = (time(8, 0), time(21, 0))
_AT = r"\d{1,2}(?::\d{2})? ?[AP]M"
TODAYS_TIME = re.compile(rf"\s+at (?:{_AT}|noon); you're free until (?:{_AT}|noon|midnight)$")  # the next move's own ending, nothing of the user's
RANK = {"at_risk": 0, "behind": 1, "on_track": 2, "unknown": 3, "done": 4}
PROMPT = ("You are Basil, the user's chief of staff, holding his weekly war council. From the JSON facts only, write "
          "at most four short sentences: what moved, what is behind and why, and the three bets for next week. Numbers "
          "first. Never add a fact, a number or advice that isn't in the facts. No greeting, no exclamation marks.")


def council_sunday(d: date) -> date:
    """The Sunday this week's council belongs to: today if it's Sunday, else the last one."""
    return d - timedelta(days=(d.weekday() + 1) % 7)


def _day(d: date) -> str:
    return f"{d:%a} {d:%b} {d.day}"


def _clock(m: datetime) -> str:
    return m.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")


class WarCouncil:
    def __init__(self, db: Any, clock: Any, missions: Any, *, brain: Any = None, google: Any = None) -> None:
        self.db, self.clock, self.missions, self.brain, self.google = db, clock, missions, brain, google

    # ------------------------------------------------------------------ storage
    def _key(self, sunday: date) -> str:
        return f"{KEY}{sunday.isoformat()}"

    def cached(self, sunday: date | None = None) -> dict[str, Any] | None:
        sunday = sunday or council_sunday(self.clock.now().date())
        raw = self.db.get_setting(self._key(sunday), "")
        try:
            return json.loads(raw) if raw else None
        except ValueError:
            return None

    def _save(self, c: dict[str, Any]) -> None:
        self.db.set_setting(self._key(date.fromisoformat(c["sunday"])), json.dumps(c))

    def due(self, now: datetime | None = None) -> bool:
        """Sunday from 5 PM, until this week's council exists."""
        now = now or self.clock.now()
        return now.weekday() == 6 and now.time() >= OPENS and self.cached(now.date()) is None

    # ------------------------------------------------------------------ the review, in code
    def review(self, today: date) -> list[dict[str, Any]]:
        """Each open mission: its status now, how far it moved in the last 7 days, and why it slipped if it did."""
        board = self.missions.board()
        hist = self.missions._history()
        week_ago = today - timedelta(days=7)
        out = []
        for r in board["missions"]:
            days = hist.get(r["id"]) if isinstance(hist.get(r["id"]), dict) else {}
            readings = sorted((k, float(v)) for k, v in days.items() if isinstance(v, (int, float)))
            before = [v for k, v in readings if k <= week_ago.isoformat()]
            base, since = (before[-1], week_ago) if before else (
                (readings[0][1], date.fromisoformat(readings[0][0])) if readings else (None, None))
            value = r.get("value")
            moved = None if value is None or base is None or r.get("kind") == "rate" else round(float(value) - base, 2)
            slipped = None
            if r["status"] in ("behind", "at_risk"):
                pace = (r.get("pace") or {}).get("line") or ""
                slipped = pace or "; ".join(r.get("blockers") or []) or r.get("line", "")
            out.append({"id": r["id"], "name": r["name"], "status": r["status"], "status_label": r["status_label"],
                        "value": value, "target": r.get("target"), "unit": r.get("unit"), "moved": moved,
                        "since": since.isoformat() if since else None, "slipped": slipped, "line": r.get("line", ""),
                        "next_move": r.get("next_move"), "days_left": r.get("days_left"),
                        "blockers": r.get("blockers") or []})
        return out

    @staticmethod
    def bets(review: list[dict[str, Any]], n: int = 3) -> list[dict[str, Any]]:
        """The next move of the n missions that need it most: worst status first, then the soonest deadline."""
        open_ = [r for r in review if r["status"] != "done" and r.get("next_move")]
        open_.sort(key=lambda r: (RANK.get(r["status"], 3), r["days_left"] if r["days_left"] is not None else 9999))
        return [{"mission": r["id"], "name": r["name"], "move": r["next_move"]["move"], "why": r["next_move"]["why"]}
                for r in open_[:n]]

    async def _events(self, start: datetime, end: datetime) -> list[dict[str, Any]] | None:
        g = self.google
        if g is None or getattr(g, "name", "") == "fixture":
            return None
        try:
            return list(await g.events(start, end) or [])
        except Exception:  # noqa: BLE001 - no calendar, no proposed times
            log.debug("war council: calendar read failed", exc_info=True)
            return None

    @staticmethod
    def _answered(c: dict[str, Any], bets: list[dict[str, Any]],
                  blocks: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """A fresh proposal around the user's answers in ``c``: answered bets and blocks stay exactly as he left them."""
        mine = {b["mission"]: b for b in c.get("bets", []) if b.get("state")}
        held = [b for b in c.get("blocks", []) if b["state"] != "proposed"]
        if mine:
            bets = list(mine.values()) + [b for b in bets if b["mission"] not in mine][:max(0, 3 - len(mine))]
        done = {b["mission"] for b in held} | {m for m, b in mine.items() if b["state"] == "skipped"}
        blocks = held + [b for b in blocks if b["mission"] not in done]
        return bets, sorted(blocks, key=lambda b: b["start"])

    async def blocks(self, today: date, bets: list[dict[str, Any]], tz: Any,
                     taken: set[date] | None = None) -> list[dict[str, Any]]:
        """For each bet, the first free 90 minutes in the seven days from tomorrow (Mon to Sun when held on Sunday)
        on a day no other bet took. Proposed only: each waits for the user's yes."""
        monday = today + timedelta(days=1)
        start = datetime.combine(monday, time(0, 0), tzinfo=tz)
        events = await self._events(start, start + timedelta(days=7))
        if events is None or not bets:
            return []
        out, used = [], set(taken or ())
        for bet in bets:
            for i in range(7):
                d = monday + timedelta(days=i)
                if d in used:
                    continue
                fits = [b for b in free_blocks(d, events, tz, WINDOW) if (b[1] - b[0]) >= timedelta(minutes=BLOCK_MIN)]
                if not fits:
                    continue
                s = min(b[0] for b in fits)
                e = s + timedelta(minutes=BLOCK_MIN)
                used.add(d)
                # the move may name today's free time ("Train at 5:12 PM; you're free until 9 PM"): a block on
                # another day at another hour keeps only what to do
                out.append({"id": f"{bet['mission']}-{d.isoformat()}", "mission": bet["mission"],
                            "title": TODAYS_TIME.sub("", bet["move"]),
                            "start": s.isoformat(), "end": e.isoformat(),
                            "label": f"{_day(d)}, {_clock(s)} to {_clock(e)}", "state": "proposed"})
                break
        return out

    # ------------------------------------------------------------------ the summary
    @staticmethod
    def plain(review: list[dict[str, Any]], bets: list[dict[str, Any]]) -> str:
        moved = [f"{r['name']} {r['moved']:+g} {r['unit']}" for r in review if r.get("moved")]
        slipped = [f"{r['name']} ({r['status_label']})" for r in review if r.get("slipped")]
        parts = [f"Moved: {', '.join(moved)}." if moved else "Nothing measurable moved this week."]
        if slipped:
            parts.append(f"Behind or at risk: {', '.join(slipped)}.")
        if bets:
            parts.append("Bets for next week: " + "; ".join(f"{b['move'][:1].lower()}{b['move'][1:]}" for b in bets) + ".")
        return " ".join(parts)

    async def _write(self, facts: dict[str, Any]) -> tuple[str, float]:
        """The week's one model call: the local brain when the background switch says so (free), else Claude.
        Returns (text, estimated cost in dollars)."""
        from ..brain.jobs import job_model, record_job, try_local

        user = f"<facts>\n{json.dumps(facts, default=str)[:10000]}\n</facts>"
        local = await try_local(self.brain, "war_council", PROMPT, user, 350)
        if local:
            return local, 0.0
        from ..brain.replies import cut_off, room, text_of

        client = self.brain.client
        model = job_model(self.brain, self.brain.settings.model)
        resp = await client.messages.create(  # about 350 tokens of summary, plus room for the model to think first
            model=model, max_tokens=room(350), system=PROMPT, output_config={"effort": "low"},
            messages=[{"role": "user", "content": user}])
        cost = 0.0
        ledger = getattr(self.brain, "ledger", None)
        if ledger is not None:
            try:
                cost = float(ledger.record(getattr(resp, "model", None) or model, getattr(resp, "usage", None),
                                           "war_council") or 0.0)
            except Exception:  # noqa: BLE001
                log.debug("war council: ledger failed", exc_info=True)
        record_job(self.brain, "war_council", "claude", cost)
        # half a summary would sit on the council all week: the plain one from code stands instead
        text = "" if cut_off(resp) else text_of(resp, " ")
        return text, round(cost, 4)

    # ------------------------------------------------------------------ the council
    async def hold(self, refresh: bool = False) -> dict[str, Any]:
        """This week's council: the cached one, or a new one. A refresh recomputes the review and whatever the user hasn't
        answered, and keeps the week's summary, so the model is called at most once a week."""
        now = self.clock.now()
        sunday = council_sunday(now.date())
        old = self.cached(sunday)
        if old is not None and not refresh:
            return old
        review = self.review(now.date())
        bets, held = self._answered(old or {}, self.bets(review), [])
        done = {b["mission"] for b in held} | {b["mission"] for b in bets if b.get("state") == "skipped"}
        blocks = await self.blocks(now.date(), [b for b in bets if b["mission"] not in done], now.tzinfo,
                                   {date.fromisoformat(b["start"][:10]) for b in held if b["state"] == "accepted"})
        summary, cost, by = (old or {}).get("summary"), (old or {}).get("cost_usd", 0.0), (old or {}).get("by")
        if not summary:
            summary, cost, by = self.plain(review, bets), 0.0, "code"
            if self.brain is not None and getattr(self.brain, "available", False):
                try:
                    text, cost = await self._write({"week_ending": sunday.isoformat(), "missions": review,
                                                    "bets": bets})
                    if text:
                        summary, by = text, "model"
                except Exception:  # noqa: BLE001 - the code summary stands
                    log.exception("war council summary failed")
        # read again: he may have answered while the calendar was read or the model was writing
        bets, blocks = self._answered(self.cached(sunday) or {}, bets, blocks)
        c = {"sunday": sunday.isoformat(), "held_at": now.isoformat(), "review": review, "bets": bets,
             "blocks": blocks, "summary": summary, "by": by, "cost_usd": cost,
             "cost_line": (f"one model call, about ${cost:.3f}" if by == "model" else "no model call")}
        self._save(c)
        return c

    def answer_block(self, block_id: str, yes: bool) -> dict[str, Any]:
        """The user's yes or no on a proposed block. Yes marks it accepted for him to add (Basil can't write the
        calendar); nothing outside Basil changes."""
        c = self.cached()
        if c is None:
            raise KeyError("no war council this week yet")
        b = next((x for x in c["blocks"] if x["id"] == block_id), None)
        if b is None:
            raise KeyError(block_id)
        b["state"] = "accepted" if yes else "declined"
        self._save(c)
        return c

    def spoken(self, c: dict[str, Any]) -> str:
        bits = [c["summary"]]
        held = [b for b in c.get("blocks", []) if b["state"] == "proposed"]
        if held:
            bits.append(f"I've proposed {len(held)} block{'s' if len(held) != 1 else ''} for next week; "
                        "they wait for your yes on Mission Control.")
        return " ".join(bits)


_ASKS = ("war council", "weekly review of my missions", "weekly mission review", "hold the war council",
         "hold a war council", "run the war council")


def is_council_request(text: str) -> bool:
    t = " ".join((text or "").lower().replace(",", " ").split())
    return any(a in t for a in _ASKS)


def register_council_tools(registry: Any, council: WarCouncil) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    async def show(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "") not in PERSON_SOURCES and council.cached() is None:
            return {"error": "the war council is held when the user asks or on Sunday evening"}
        out = await council.hold(refresh=bool(a.get("refresh")))
        return {**out, "note": "Say the summary as given, then the bets. Blocks are proposals that wait for the user's "
                               "yes; Basil never puts them on the calendar."}

    registry.register(Tool(
        "war_council",
        "The user's weekly war council: every mission reviewed from real data (what moved, what is behind and why), the "
        "three bets for next week, and proposed calendar blocks that wait for his yes.",
        obj_schema({"refresh": {"type": "boolean", "description": "recompute from the latest data"}}),
        show, category="cos", skill_callable=False))
