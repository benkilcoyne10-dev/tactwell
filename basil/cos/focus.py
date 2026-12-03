"""Focus mode: The user says "focus for 45 minutes" (or holds the orb → Focus) and Basil holds every non-urgent
notice until it ends. When the block ends, on time or early, the held notes arrive as one "while you were
focused" line carrying the notes themselves, so it passes the not-naggy rule. Urgent notices always get
through. State lives in the settings table, so a restart mid-block keeps the block.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta
from typing import Any

log = logging.getLogger(__name__)
KEY = "focus.block"
LOG_KEY = "focus.log"  # finished blocks: label, minutes, held notes, what got done
SCHEDULED_KEY = "focus.scheduled"  # a block set to start on its own later (the best focus window)
PARKED_KEY = "focus.parked"  # thoughts parked mid-block, filed through the brain dump when it ends
MAX_PARKED = 30
DEFAULT_MIN = 45
MAX_MIN = 240


def _remaining_text(minutes: int) -> str:
    if minutes >= 60:
        h, m = divmod(minutes, 60)
        return f"{h} h {m:02d} m" if m else f"{h} h"
    return f"{max(1, minutes)} min"


class FocusMode:
    def __init__(self, db: Any, clock: Any, notifier: Any = None, bus: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.notifier = notifier
        self.bus = bus
        self.resume: Any = None  # "pick up where you left off" for a labelled block (set by the app)
        self.on_parked: Any = None  # async (thoughts) -> None: files parked thoughts when the block ends (the app)
        self._task: asyncio.Task | None = None

    # ------------------------------------------------------------------ state
    def _block(self) -> dict[str, Any] | None:
        raw = self.db.get_setting(KEY, "") or ""
        if not raw:
            return None
        try:
            block = json.loads(raw)
            block["_start"] = datetime.fromisoformat(block["start"])
            block["_until"] = datetime.fromisoformat(block["until"])
            return block
        except (ValueError, KeyError, TypeError):
            log.warning("ignoring a malformed focus block")
            return None

    def active(self, moment: datetime | None = None) -> bool:
        block = self._block()
        moment = moment or self.clock.now()
        return block is not None and block["_start"] <= moment < block["_until"]

    def status(self) -> dict[str, Any]:
        block = self._block()
        now = self.clock.now()
        if block is None or now >= block["_until"]:
            return {"active": False}
        left = max(0, int((block["_until"] - now).total_seconds() // 60))
        label = block.get("label", "")
        out = {"active": True, "label": label, "start": block["start"], "until": block["until"],
               "minutes_left": left, "text": f"Focus{': ' + label if label else ''} · {_remaining_text(left)} left"}
        if block.get("pick_up"):
            out["pick_up"] = block["pick_up"]
        out["parked"] = len(self.parked())
        return out

    # ------------------------------------------------------------------ the tunnel's "park a thought"
    def parked(self) -> list[dict[str, Any]]:
        try:
            rows = json.loads(self.db.get_setting(PARKED_KEY, "[]") or "[]")
        except json.JSONDecodeError:
            return []
        return [r for r in rows if isinstance(r, dict) and r.get("text")]

    async def park(self, text: str) -> dict[str, Any]:
        """A thought that pops up mid-block waits, out of sight, until the block ends; then it goes to the brain
        dump to be filed. Outside a block there's nothing to park against."""
        text = " ".join(str(text or "").split())[:500]
        if not text:
            raise ValueError("nothing to park")
        if not self.active():
            raise ValueError("no focus block is running")
        rows = self.parked()
        if len(rows) >= MAX_PARKED:
            raise ValueError("that's a lot of parked thoughts; end the block and sort them")
        rows.append({"text": text, "at": self.clock.now().isoformat(timespec="minutes")})
        self.db.set_setting(PARKED_KEY, json.dumps(rows))
        return {"parked": len(rows)}

    async def _release_parked(self) -> list[dict[str, Any]]:
        rows = self.parked()
        self.db.set_setting(PARKED_KEY, "[]")
        if rows and self.on_parked is not None:
            try:
                await self.on_parked([r["text"] for r in rows])
            except Exception:  # noqa: BLE001 - never lose them: put them back for the HUD to show
                log.warning("filing parked thoughts failed; keeping them", exc_info=True)
                self.db.set_setting(PARKED_KEY, json.dumps(rows))
        return rows

    # ------------------------------------------------------------------ actions
    async def start(self, minutes: int = DEFAULT_MIN, label: str = "") -> dict[str, Any]:
        minutes = max(5, min(MAX_MIN, int(minutes or DEFAULT_MIN)))
        if self.active():  # a new block replaces the old one, but notes held so far still count
            start = self._block()["_start"]  # type: ignore[index]
        else:
            start = self.clock.now()
        until = self.clock.now() + timedelta(minutes=minutes)
        label = str(label or "").strip()[:60]
        block = {"start": start.isoformat(), "until": until.isoformat(), "label": label}
        detail: dict[str, Any] = {}
        if label and self.resume is not None:
            try:  # where the user stopped last time on this, from his own records
                detail = self.resume.for_topic(label)
                if detail.get("line"):
                    block["pick_up"] = detail["line"]
            except Exception:  # noqa: BLE001
                log.debug("pick-up lookup failed", exc_info=True)
        self.db.set_setting(KEY, json.dumps(block))
        out = self.status()
        if detail.get("line"):
            out["pick_up_detail"] = {k: v for k, v in detail.items() if k not in ("topic", "line")}
        await self._publish(out)
        return out

    async def stop(self, early: bool = True, done: str = "") -> dict[str, Any]:
        """End the block now, deliver what was held during it, and log it (with what got done, if said)."""
        block = self._block()
        if block is None:
            return {"active": False, "summary": None, "held": 0}
        end = min(self.clock.now(), block["_until"])
        self.db.set_setting(KEY, "")
        summary, count = await self._summarise(block["_start"], end)
        self._log(block, end, early, count, done)
        parked = await self._release_parked()
        out = {"active": False, "summary": summary, "held": count, "ended_early": early}
        if parked:
            out["parked"] = [r["text"] for r in parked]
        await self._publish(out)
        return out

    async def _summarise(self, start: datetime, end: datetime) -> tuple[dict[str, Any] | None, int]:
        rows = self.db.query("SELECT id, text FROM notifications WHERE held_for_quiet=1 AND seen=0 AND ts>=? "
                             "AND ts<=? ORDER BY id", (start.timestamp(), end.timestamp() + 1))
        if not rows or self.notifier is None:
            return None, 0
        texts: list[str] = []
        for r in rows:
            if r["text"] not in texts:
                texts.append(r["text"])
        shown = "; ".join(texts[:3]) + (f"; +{len(texts) - 3} more" if len(texts) > 3 else "")
        self.notifier.mark_seen([int(r["id"]) for r in rows])
        # if quiet hours (or a flight) started meanwhile, the summary is held for that too, as it should be
        note = await self.notifier.notify("focus", f"While you were focused: {shown}")
        return note, len(texts)

    def _really_quiet(self) -> bool:
        """Quiet hours or a flight, not counting the focus block itself (which is why we're speaking)."""
        n = self.notifier
        if n is None:
            return True
        try:
            from .checkins import in_quiet_hours

            if in_quiet_hours(self.clock.now(), n.quiet_start, n.quiet_end):
                return True
            return bool(getattr(n, "flying", lambda: False)())
        except Exception:  # noqa: BLE001
            return True

    async def halfway(self) -> str:
        """The body-double check-in: once, halfway through a block of 20+ minutes, say how long is left and
        how many notes are waiting. Never in quiet hours or on a flight."""
        block = self._block()
        now = self.clock.now()
        if block is None or block.get("halfway_said") or now >= block["_until"]:
            return ""
        length = block["_until"] - block["_start"]
        if length < timedelta(minutes=20) or now < block["_start"] + length / 2:
            return ""
        block["halfway_said"] = True
        self.db.set_setting(KEY, json.dumps({k: v for k, v in block.items() if not k.startswith("_")}))
        if self._really_quiet():
            return ""
        left = max(1, int((block["_until"] - now).total_seconds() // 60))
        held = self.db.one("SELECT COUNT(*) AS n FROM notifications WHERE held_for_quiet=1 AND seen=0 AND ts>=?",
                           (block["_start"].timestamp(),)) or {"n": 0}
        label = block.get("label", "")
        text = (f"Halfway{' on ' + label if label else ''}: {_remaining_text(left)} left"
                + (f", and {held['n']} note{'s' if held['n'] != 1 else ''} waiting for after." if held["n"] else "."))
        await self.notifier.notify("focus", text, urgent=True)  # urgent only past the block's own hold
        return text

    def _log(self, block: dict[str, Any], end: datetime, early: bool, held: int, done: str = "") -> None:
        try:
            rows = json.loads(self.db.get_setting(LOG_KEY, "[]") or "[]")
        except json.JSONDecodeError:
            rows = []
        rows.append({"label": block.get("label", ""), "start": block["start"], "end": end.isoformat(),
                     "minutes": max(0, int((end - block["_start"]).total_seconds() // 60)),
                     "ended_early": early, "held": held, "done": str(done or "").strip()[:200]})
        self.db.set_setting(LOG_KEY, json.dumps(rows[-100:]))

    def history(self, days: int = 7) -> dict[str, Any]:
        """Focus blocks in the last ``days``: what, how long, what got done."""
        try:
            rows = json.loads(self.db.get_setting(LOG_KEY, "[]") or "[]")
        except json.JSONDecodeError:
            rows = []
        cutoff = self.clock.now() - timedelta(days=days)
        recent = [r for r in rows if datetime.fromisoformat(r["end"]) >= cutoff]
        return {"blocks": recent, "minutes": sum(r["minutes"] for r in recent)}

    async def note_done(self, done: str) -> bool:
        """Attach what got done to the last block (said after it ended)."""
        try:
            rows = json.loads(self.db.get_setting(LOG_KEY, "[]") or "[]")
        except json.JSONDecodeError:
            return False
        if not rows or not str(done).strip():
            return False
        rows[-1]["done"] = str(done).strip()[:200]
        self.db.set_setting(LOG_KEY, json.dumps(rows))
        return True

    # ------------------------------------------------------------------ a block set to start later
    def scheduled(self) -> dict[str, Any] | None:
        try:
            data = json.loads(self.db.get_setting(SCHEDULED_KEY, "") or "null")
            return data if isinstance(data, dict) and data.get("start") and data.get("until") else None
        except json.JSONDecodeError:
            return None

    def schedule(self, start: datetime, until: datetime, label: str = "") -> dict[str, Any]:
        """Start a block on its own at ``start`` (the best focus window), running until ``until``."""
        if until <= start or until <= self.clock.now():
            raise ValueError("that window has already passed")
        data = {"start": start.isoformat(), "until": until.isoformat(), "label": str(label or "")[:60]}
        self.db.set_setting(SCHEDULED_KEY, json.dumps(data))
        return data

    def unschedule(self) -> bool:
        had = self.scheduled() is not None
        self.db.set_setting(SCHEDULED_KEY, "")
        return had

    async def _start_scheduled(self) -> dict[str, Any] | None:
        plan = self.scheduled()
        if plan is None or self.active():
            return None
        now = self.clock.now()
        start, until = datetime.fromisoformat(plan["start"]), datetime.fromisoformat(plan["until"])
        if now >= until:
            self.unschedule()  # missed (Basil was off): don't start a block late
            return None
        if now < start:
            return None
        self.unschedule()
        return await self.start(max(5, int((until - now).total_seconds() // 60)), plan.get("label", ""))

    async def tick(self) -> dict[str, Any] | None:
        """Halfway, say the check-in; when a block runs out, deliver what it held (once). A block set to start
        later starts on time."""
        block = self._block()
        if block is None:
            await self._start_scheduled()
            return None
        if self.clock.now() < block["_until"]:
            await self.halfway()
            return None
        out = await self.stop(early=False)
        return out

    async def _publish(self, data: dict[str, Any]) -> None:
        if self.bus is not None:
            try:
                await self.bus.publish("focus", {k: v for k, v in data.items() if k != "summary"})
            except Exception:  # noqa: BLE001
                log.debug("focus publish failed", exc_info=True)

    def start_loop(self, interval: float = 30.0) -> None:
        async def loop() -> None:
            while True:
                try:
                    await self.tick()
                except Exception:  # noqa: BLE001
                    log.exception("focus tick failed")
                await asyncio.sleep(interval)

        self._task = asyncio.get_running_loop().create_task(loop(), name="focus")

    async def shutdown(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)


def register_focus_tools(registry: Any, focus: FocusMode) -> None:
    from ..skills.registry import Tool, obj_schema

    async def focusing(a: dict[str, Any], c: Any) -> Any:
        action = str(a.get("action") or "start")
        if action == "status":
            return focus.status()
        if action == "history":
            return {**focus.history(), "note": "The user's focus blocks this week, from his own starts and stops."}
        if action == "done":
            return {"logged": await focus.note_done(str(a.get("done") or ""))}
        if action == "stop":
            out = await focus.stop(done=str(a.get("done") or ""))
            if out.get("summary"):
                out["summary"] = out["summary"]["text"]
            return {**out, "note": "Say what was held, if anything; otherwise just that focus is over."}
        return {**await focus.start(int(a.get("minutes") or DEFAULT_MIN), str(a.get("label") or "")),
                "note": "Confirm in one short line. Urgent things still get through. If pick_up is there, add it "
                        "as where he left off last time, in a sentence."}

    registry.register(Tool(
        "focus",
        "Focus mode: hold every non-urgent notice for a block of time (default 45 min, up to 4 h), then deliver "
        "them as one line when it ends. Use for 'focus for an hour', 'I'm heads down on the ENGL essay', 'end "
        "focus', 'am I in focus?'. Urgent notices still get through.",
        obj_schema({"action": {"type": "string", "enum": ["start", "stop", "status", "history", "done"]},
                    "done": {"type": "string", "description": "what got done in the block, in the user's words"},
                    "minutes": {"type": "integer", "minimum": 5, "maximum": MAX_MIN},
                    "label": {"type": "string", "description": "what he's focusing on, a few words"}}, []),
        focusing, category="cos"))
