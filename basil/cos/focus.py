"""Focus mode: The user says "focus for 45 minutes" (or holds the orb → Focus) and Basil holds every non-urgent
notice until it ends. When the block ends, on time or early, the held notes arrive as one "while you were
focused" line carrying the notes themselves, so it passes the not-naggy rule. Urgent notices always get
through. State lives in the settings table, so a restart mid-block keeps the block.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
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

# "focus for 45 minutes", "be quiet for an hour", "don't disturb me until 3". A bare "be quiet" or "stop talking"
# is the voice pipeline's stop word, so those need a length here
_HUSH = r"(?:be quiet|stay quiet|stop talking|(?:don'?t|do not) disturb(?: me)?)"
_SPAN = r"(?:for (?P<n>\d{1,3}|an?|half an) (?P<unit>minutes?|hours?)|for a (?:while|bit)|until (?P<h>1[0-2]|[1-9])(?::(?P<m>[0-5]\d))? ?(?P<ap>[ap]\.?m\.?)?)"
_START = re.compile(rf"^(?:(?:start )?focus(?: mode)?(?: {_SPAN})?|start (?:a )?focus (?:block|session)(?: {_SPAN.replace('?P<', '?P<x')})?"
                    rf"|{_HUSH} {_SPAN.replace('?P<', '?P<y')}"
                    r"|start (?:a |an )?(?P<zn>\d{1,3}|an?)[- ](?P<zunit>min(?:ute)?|hour) focus (?:block|session))$", re.I)
_STOP = re.compile(r"^(?:(?:end|stop|cancel|exit|leave) (?:the |my )?focus(?: mode| block| session)?|you can talk (?:now|again))$", re.I)
_STATUS = re.compile(r"^(?:am i (?:in focus(?: mode)?|focusing)|is focus(?: mode)? on"
                     r"|how (?:long|much time) is (?:left (?:on|in)|in) (?:my |the )?focus(?: block| session| mode)?)$", re.I)
_QUIET = r"(?:quiet mode|do not disturb|dnd)"  # the same hold, by its other names
_QUIET_ASK = re.compile(rf"^(?:is {_QUIET} (?:still )?on|are you holding (?:my )?(?:notices|notifications))$", re.I)
_QUIET_OFF = re.compile(rf"^(?:(?:turn off|end|stop|cancel) {_QUIET}|turn {_QUIET} off)$", re.I)
_ELAPSED = re.compile(r"^how long (?:have i been (?:focusing|in focus(?: mode)?)|has focus(?: mode)? been on)$", re.I)
_WEEK = re.compile(r"^how (?:much|long) (?:focus time|have i focused|did i focus)(?: (?:have i had|did i get))?(?: this week)?$", re.I)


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

    # ------------------------------------------------------------------ said out loud, no model call
    def _minutes(self, g: dict[str, str | None]) -> int:
        if g.get("n"):
            n = g["n"].lower()
            count = 0.5 if n == "half an" else 1 if n in ("a", "an") else int(n)
            return int(count * (60 if g["unit"].lower().startswith("h") else 1))
        if g.get("h"):  # "until 3": the next time the clock says it
            now = self.clock.now()
            hour, minute = int(g["h"]) % 12, int(g.get("m") or 0)
            ap = (g.get("ap") or "").lower()[:1]
            hours = [hour + 12] if ap == "p" else [hour] if ap == "a" else [hour, hour + 12]
            waits = []
            for h in hours:
                end = now.replace(hour=h, minute=minute, second=0, microsecond=0)
                if end <= now:
                    end += timedelta(days=1)
                waits.append((end - now).total_seconds())
            return int(-(-min(waits) // 60))
        return DEFAULT_MIN

    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        t = " ".join(t.split()).rstrip(".?!").replace("\u2019", "'")
        if m := _START.match(t):
            if not person:
                return None
            # the three start wordings carry their own group names (x, y): fold them into one
            g = {k.lstrip("xyz"): v for k, v in m.groupdict().items() if v}
            out = await self.start(self._minutes(g))
            until = datetime.fromisoformat(out["until"]).strftime("%I:%M %p").lstrip("0")
            return f"Holding notices until {until}. Urgent ones still get through.", "focus"
        if _STOP.match(t):
            if not person or (not self.active() and t.lower().startswith("you ")):
                return None  # "you can talk now" also ends discreet mode: leave it to that
            if not self.active():
                return "No focus block is running.", "focus"
            await self.stop()
            return "Focus is over.", "focus"
        if _QUIET_ASK.match(t):
            if self.active():
                until = self._block()["_until"].strftime("%I:%M %p").lstrip("0")  # type: ignore[index]
                return f"Yes, holding notices until {until}.", "focus"
            if self._quiet_hours():
                return "Quiet hours are on, so only urgent notices get through.", "focus"
            return "No, I'm not holding notices.", "focus"
        if _QUIET_OFF.match(t):
            if not person:
                return None
            if self.active():
                await self.stop()
                return "Quiet mode is off.", "focus"
            if self._quiet_hours():
                return "That's quiet hours, which I leave on.", "focus"
            return "It's already off.", "focus"
        if _ELAPSED.match(t):
            if not self.active():
                return "No focus block is running.", "focus"
            done = self.clock.now() - self._block()["_start"]  # type: ignore[index]
            return f"{_remaining_text(int(done.total_seconds() // 60))} so far.", "focus"
        if _STATUS.match(t):
            status = self.status()
            return (f"{status['text']}." if status["active"] else "No focus block is running."), "focus"
        if _WEEK.match(t):
            week = self.history()
            if not week["blocks"]:
                return "No focus blocks finished in the last 7 days.", "focus"
            n = len(week["blocks"])
            return (f"{_remaining_text(week['minutes']) if week['minutes'] else '0 min'} of focus over {n} "
                    f"block{'s' if n != 1 else ''} in the last 7 days."), "focus"
        return None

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

    def _quiet_hours(self) -> bool:
        n = self.notifier
        if n is None:
            return False
        from .checkins import in_quiet_hours

        return in_quiet_hours(self.clock.now(), n.quiet_start, n.quiet_end)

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
