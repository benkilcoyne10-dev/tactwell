"""Proactive check-ins with quiet hours.

A check-in speaks up only when something needs the user: a task waiting on them, a loop
that's overdue or due soon, a reminder in the next hour, an important unread email or a
gym client on the calendar soon. Nothing new means it stays silent. During quiet hours a
check-in is held (logged to the HUD, not spoken) unless it's urgent.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable

from ..clock import Clock
from ..db import Database
from ..events import EventBus
from ..hal.simulator import URGENT
from ..nagfilter import OWNERS_WORDS, below_floor, strip_nags
from ..repeats import EXEMPT
from .board import OpenLoops, TaskBoard
from . import heldevening
from .daybudget import DayBudget
from .risingbar import RisingBars

log = logging.getLogger(__name__)
SpeakFn = Callable[[str, str | None], Awaitable[Any]]
GATHERING = "notify.gathering"  # ids gathered and not yet sent: a forced restart never runs stop_folding
RESEND_S = 3600  # a gathered notice older than this stays in the console only
GAP_CAP_S = 1800.0  # longest a notice waits for a call or meeting to end; then screen and phone only
GAP_POLL_S = 30.0
FLOORED = frozenset({"scout"})  # unasked kinds the model writes: the relevance floor (nagfilter.FLOOR) applies

# water, smoke and carbon monoxide are never held for quiet hours, whoever raised them and however
SAFETY_KINDS = frozenset({"leak", "water", "water_leak", "flood", "smoke", "co", "carbon_monoxide", "fire"})
HOUSE_KINDS = frozenset({"anomaly", "security", "automation", "senses", "house", "alert"})
SAFETY_WORDS = re.compile(r"\b(water leak|leak(?:ing|s)?|flood(?:ing|ed)?|water on the floor|smoke|carbon monoxide|"
                          r"co (?:alarm|detector|level)|fire alarm)\b", re.IGNORECASE)


def is_safety(kind: str, text: str) -> bool:
    return kind in SAFETY_KINDS or (kind in HOUSE_KINDS and bool(SAFETY_WORDS.search(text or "")))


def _hm(value: str) -> int:
    hours, minutes = value.strip().split(":")[:2]
    return int(hours) * 60 + int(minutes)


def in_quiet_hours(moment: datetime, start: str, end: str) -> bool:
    """True when ``moment`` falls in [start, end). Handles windows over midnight (22:00 to 08:00)."""
    if not start or not end:
        return False
    minute = moment.hour * 60 + moment.minute
    a, b = _hm(start), _hm(end)
    if a == b:
        return False
    return a <= minute < b if a < b else (minute >= a or minute < b)


class Notifier:
    """One door for anything Basil says unasked, so quiet hours apply everywhere."""

    def __init__(self, db: Database, bus: EventBus, clock: Clock, speak: SpeakFn | None = None,
                 quiet_start: str = "22:00", quiet_end: str = "08:00") -> None:
        self.db = db
        self.bus = bus
        self.clock = clock
        self.speak = speak
        self.quiet_start = quiet_start
        self.quiet_end = quiet_end
        self.speaker_rooms: Callable[[], Any] = tuple  # the rooms that have a speaker, set by the app
        self.insights: Any = None  # confirmed patterns (training window), set by the app
        self.flight: Any = None  # flight legs from the calendar (quiet while flying), set by the app
        self.focus: Any = None  # a focus block the user started (cos/focus.py), set by the app
        self.mission_modes: Any = None  # a multi-surface mission (cos/mission_modes.py), set by the app
        self.light_show: Any = None  # light show 2 playing (cos/lightshow.py): nothing non-urgent is said, set by the app
        # Burst folding: non-urgent notices that would be spoken are gathered for ``fold_window_s`` after the
        # last one (never past ``fold_cap_s`` from the first). ``fold_min`` or more go out as one line; fewer go
        # out one by one as usual. 0 turns it off (the default here; the app turns it on).
        self.daybudget: Any = DayBudget(db, lambda: clock.now().date().isoformat())  # five unasked lines a day
        self.bars: Any = RisingBars(db)  # three dismissals in a row raise that kind's bar for a week (cos/risingbar.py)
        self.cooldowns: Any = None  # kinds the user keeps marking "not useful" wait longer (cos/cooldown.py), set by the app
        self.hush: Any = None  # text -> text without a topic he muted everywhere (cos/mutes.py), set by the app
        self.repeats: Any = None  # the repeat guard (basil/repeats.py): no third unasked saying of an unchanged line
        self.learner: Any = None  # silent learning (memory/silent.py): topics the user keeps ignoring are held back
        self.senses: Any = None  # where someone probably is, and whether the house is asleep (senses/), set by the app
        self.busy: Any = None  # () -> True while the user is on a call or in a meeting, set by the app
        self._waited = False
        self.fold_window_s = 0.0
        self.fold_cap_s = 60.0
        self.fold_min = 3
        self._burst: list[dict[str, Any]] = []
        self._burst_started = 0.0
        self._flush_task: asyncio.Task[Any] | None = None  # the waiting timer only; safe to cancel
        self._sending: set[asyncio.Task[Any]] = set()  # timers that fired and are now speaking
        self._send_lock = asyncio.Lock()  # one batch is said at a time, in the order it came

    def quiet(self) -> bool:
        if in_quiet_hours(self.clock.now(), self.quiet_start, self.quiet_end):
            return True
        return (self.flying() or self.training() or self.focusing() or self.showing() or self.sleeping()
                or self.mission_hushing())

    def mission_hushing(self) -> bool:
        try:  # a mission the user started: workshop/sprint hush the speakerphone; decompress pauses work notices
            return bool(self.mission_modes is not None and self.mission_modes.hushing())
        except Exception:  # noqa: BLE001
            log.debug("mission-modes hush check failed", exc_info=True)
            return False

    def mission_holds(self, kind: str, urgent: bool, text: str) -> bool:
        try:
            return bool(self.mission_modes is not None and self.mission_modes.holds(kind, urgent, text))
        except Exception:  # noqa: BLE001
            log.debug("mission-modes hold check failed", exc_info=True)
            return False

    def mission_pauses_phone(self, kind: str, urgent: bool) -> bool:
        try:
            return bool(self.mission_modes is not None and self.mission_modes.pauses_phone(kind, urgent))
        except Exception:  # noqa: BLE001
            log.debug("mission-modes phone pause check failed", exc_info=True)
            return False

    def sleeping(self) -> bool:
        try:  # an early night or a late morning: the house is asleep outside quiet hours too
            return bool(self.senses is not None and self.senses.asleep())
        except Exception:  # noqa: BLE001
            log.debug("asleep check failed", exc_info=True)
            return False

    def nearest(self) -> str | None:
        try:  # the room someone is probably in, when it has a speaker; None is every room, as before
            return self.senses.speak_room(self.speaker_rooms()) if self.senses is not None else None
        except Exception:  # noqa: BLE001
            log.debug("room check failed", exc_info=True)
            return None

    def showing(self) -> bool:
        try:  # light show 2 is playing a song for a colour game: hold anything non-urgent until it ends
            return bool(self.light_show is not None and self.light_show.hushing())
        except Exception:  # noqa: BLE001
            log.debug("light show check failed", exc_info=True)
            return False

    def focusing(self) -> bool:
        try:  # The user started a focus block: hold anything non-urgent until it ends
            return bool(self.focus is not None and self.focus.active(self.clock.now()))
        except Exception:  # noqa: BLE001
            log.debug("focus check failed", exc_info=True)
            return False

    def flying(self) -> bool:
        try:  # a flight on the calendar right now: hold anything non-urgent for the landing summary
            return bool(self.flight is not None and self.flight.current(self.clock.now()))
        except Exception:  # noqa: BLE001
            log.debug("in-flight check failed", exc_info=True)
            return False

    def training(self) -> bool:
        try:  # The user said yes to "you usually train between ...": don't interrupt it with anything non-urgent
            return bool(self.insights is not None and self.insights.in_training_window(self.clock.now()))
        except Exception:  # noqa: BLE001
            log.debug("training-window check failed", exc_info=True)
            return False

    def in_something(self) -> bool:
        try:
            return bool(self.busy is not None and self.busy())
        except Exception:  # noqa: BLE001 - a broken check never holds a notice
            log.debug("busy check failed", exc_info=True)
            return False

    async def notify(self, kind: str, text: str, urgent: bool = False, room: str | None = None,
                     speak: bool = True, manual: bool = False, ref: dict[str, Any] | None = None,
                     push: bool = True, score: float | None = None) -> dict[str, Any]:
        """Say something unasked (or hold it for quiet hours) and record it.

        ``score`` ranks it for the daily budget (cos/daybudget.py); the kind's default is used when it's None.

        ``manual`` means the user just asked for this and is looking at the answer on the screen they asked from:
        it's recorded, but not spoken aloud or pushed to their phone a second time. ``push=False`` keeps an
        unspoken notice off the phone (a burst-folded one is always spoken, so it ignores this).
        """
        if not manual and not urgent and is_safety(kind, text):
            urgent = True  # a leak, smoke or CO: every station, quiet hours or not
        if not manual and kind not in OWNERS_WORDS:
            text = strip_nags(text, kind)  # the model can slip; generic reminders never reach the user unasked
            if kind in FLOORED and not urgent and below_floor(text, kind):
                text = ""  # model-written and names nothing specific: default to silence
        if not manual and kind != "reminder" and self.hush is not None:
            try:  # a topic he asked not to hear about anywhere ("no homework talk until Sunday")
                text = self.hush(text)
            except Exception:  # noqa: BLE001
                log.debug("hush filter failed", exc_info=True)
        if not manual and not text:
            return {"id": None, "kind": kind, "text": "", "spoken": False, "held_for_quiet": False,
                    "urgent": urgent, "manual": manual, "ts": time.time(), "dropped": True}
        # the welcome-home readout ("presence") checks each of its parts itself, so its greeting is never held back
        guarded = not manual and not urgent and kind not in EXEMPT and kind != "presence"
        if guarded and self.learner is not None:
            try:  # before the repeat guard, so a line held here isn't counted as said
                if self.learner.holds(kind, text):
                    log.info("silent learning held back a %s line: %s", kind, text[:160])
                    return {"id": None, "kind": kind, "text": "", "spoken": False, "held_for_quiet": False,
                            "urgent": urgent, "manual": manual, "ts": time.time(), "dropped": True, "learned": True}
            except Exception:  # noqa: BLE001 - learning never stops a notice
                log.debug("silent learning check failed", exc_info=True)
        if guarded and self.repeats is not None:
            try:
                if not self.repeats.allow(text, where=kind):
                    return {"id": None, "kind": kind, "text": "", "spoken": False, "held_for_quiet": False,
                            "urgent": urgent, "manual": manual, "ts": time.time(), "dropped": True, "repeat": True}
            except Exception:  # noqa: BLE001 - a broken guard never stops a notice
                log.debug("repeat guard failed", exc_info=True)
        if self.flight is not None and not urgent:
            try:
                await self.flight.refresh()
            except Exception:  # noqa: BLE001
                log.debug("flight refresh failed", exc_info=True)
        held = (self.quiet() or self.mission_holds(kind, urgent, text)) and not urgent
        if not manual and self.mission_pauses_phone(kind, urgent):
            push = False
        cooled = False
        if self.cooldowns is not None and speak and not manual and not held and not urgent:
            try:  # a kind the user keeps marking "not useful" waits longer between raises
                cooled = self.cooldowns.cooling(kind) > 0
                if not cooled:
                    self.cooldowns.raised(kind)
            except Exception:  # noqa: BLE001
                log.debug("cooldown check failed", exc_info=True)
        if guarded and not held and not cooled and self.bars is not None and (speak or push):
            try:  # a kind he dismissed three times in a row: only a line with more to say gets through this week
                cooled = self.bars.blocks(kind, text, score)
            except Exception:  # noqa: BLE001
                log.debug("rising bar check failed", exc_info=True)
        if guarded and not held and not cooled and (speak or push) and self.daybudget is not None:
            try:  # one shared daily count of unasked lines; past the cap a line waits for tomorrow's digest
                if not self.daybudget.admit(kind, text, score):
                    cur = self.db.execute("INSERT INTO notifications(ts, kind, text, spoken, held_for_quiet) "
                                          "VALUES(?,?,?,?,?)", (time.time(), kind, text, 0, 0))
                    over = {"id": int(cur.lastrowid), "kind": kind, "text": text, "spoken": False,
                            "held_for_quiet": False, "urgent": False, "manual": False, "ts": time.time(),
                            "over_budget": True, "no_push": True}
                    await self.bus.publish("notification", over)
                    return over
            except Exception:  # noqa: BLE001 - a broken budget never stops a notice
                log.debug("daily budget check failed", exc_info=True)
        # it reaches the user now (spoken or on their phone), so what they do next is its outcome
        learn = guarded and not held and not cooled and (speak or push)
        if self.fold_window_s > 0 and speak and not manual and not held and not urgent and not cooled \
                and not (kind in OWNERS_WORDS and self.in_something()):  # his own reminders never wait
            item = await self._gather(kind, text, room, ref)
            if learn:
                self._learn(kind, text, item["id"])
            return item
        spoken = False
        if speak and not manual and not held and not cooled:
            token = URGENT.set(urgent)  # an urgent one plays on every station too
            try:
                spoken = await self._say(text, room)
            finally:
                URGENT.reset(token)
        cur = self.db.execute("INSERT INTO notifications(ts, kind, text, spoken, held_for_quiet) VALUES(?,?,?,?,?)",
                              (time.time(), kind, text, int(spoken), int(held)))
        item = {"id": int(cur.lastrowid), "kind": kind, "text": text, "spoken": spoken, "held_for_quiet": held,
                "urgent": urgent, "manual": manual, "ts": time.time()}
        if learn:
            self._learn(kind, text, item["id"])
        if cooled:  # recorded for the console, never spoken or pushed
            item["cooled"] = True
        if not push:
            item["no_push"] = True
        if ref:  # what the notice is about (a reminder id, a plan step), for buttons on the phone notification
            item["ref"] = dict(ref)
        await self.bus.publish("notification", item)
        return item

    def _learn(self, kind: str, text: str, notification_id: int) -> None:
        if self.learner is not None:
            try:
                self.learner.sent(kind, text, notification_id)
            except Exception:  # noqa: BLE001
                log.debug("silent learning log failed", exc_info=True)

    # ------------------------------------------------------------------ burst folding
    async def _gather(self, kind: str, text: str, room: str | None, ref: dict[str, Any] | None) -> dict[str, Any]:
        """Record the notice now (so the console has it) and hold the speaking and pushing for the window."""
        now = time.time()
        cur = self.db.execute("INSERT INTO notifications(ts, kind, text, spoken, held_for_quiet) VALUES(?,?,?,?,?)",
                              (now, kind, text, 0, 0))
        item: dict[str, Any] = {"id": int(cur.lastrowid), "kind": kind, "text": text, "spoken": False,
                                "held_for_quiet": False, "urgent": False, "manual": False, "ts": now, "gathering": True}
        if ref:
            item["ref"] = dict(ref)
        if not self._burst:
            self._burst_started = now
        self._burst.append({"item": item, "room": room})
        self.db.set_setting(GATHERING, json.dumps([*self._unsent(), item["id"]]))
        self._arm(max(0.0, min(self.fold_window_s, self._burst_started + self.fold_cap_s - now)))
        return item

    def _arm(self, wait: float) -> None:
        if self._flush_task is not None and not self._flush_task.done():
            self._flush_task.cancel()
        self._flush_task = asyncio.get_running_loop().create_task(self._flush_after(wait), name="notify-fold")

    def _unsent(self) -> list[int]:
        try:
            return [int(i) for i in json.loads(self.db.get_setting(GATHERING, "[]") or "[]")]
        except (ValueError, TypeError):
            return []

    def _sent(self, ids: list[int]) -> None:
        self.db.set_setting(GATHERING, json.dumps([i for i in self._unsent() if i not in ids]))

    def resend_gathered(self) -> int:
        """At start: notices a forced restart caught before they were spoken or pushed go out now (or are held
        for the morning in quiet hours)."""
        ids = self._unsent()
        if not ids:
            return 0
        self.db.set_setting(GATHERING, "[]")
        marks = ",".join("?" * len(ids))
        now = time.time()
        rows = self.db.query(f"SELECT * FROM notifications WHERE id IN ({marks}) AND seen=0 AND ts>=? ORDER BY id",
                             (*ids, now - RESEND_S))
        if not rows:
            return 0
        if self.quiet():
            self.db.execute(f"UPDATE notifications SET held_for_quiet=1 WHERE id IN ({marks}) AND seen=0 AND ts>=?",
                            (*ids, now - RESEND_S))
            return len(rows)
        # shortcut: the room and the phone buttons aren't stored, so a resent notice goes to the default room without them
        self._burst_started = now
        self._burst += [{"item": {"id": r["id"], "kind": r["kind"], "text": r["text"], "spoken": False,
                                  "held_for_quiet": False, "urgent": False, "manual": False, "ts": r["ts"]},
                         "room": None} for r in rows]
        self.db.set_setting(GATHERING, json.dumps([r["id"] for r in rows]))
        self._arm(self.fold_window_s)
        return len(rows)

    async def _flush_after(self, wait: float) -> None:
        try:
            await asyncio.sleep(wait)
        except asyncio.CancelledError:
            return  # a newer notice restarted the window
        # speak in the gap: wait for the call or meeting to end (a newer notice restarts this, the cap stays)
        while self.in_something() and time.time() - self._burst_started < GAP_CAP_S:
            self._waited = True
            await asyncio.sleep(GAP_POLL_S)
        # From here a newer notice starts its own window: cancelling now would lose what's already taken off the list.
        task, self._flush_task = self._flush_task, None
        if task is not None:
            self._sending.add(task)
            task.add_done_callback(self._sending.discard)
        try:
            await self.flush()
        except Exception:  # noqa: BLE001
            log.exception("flushing gathered notices failed")

    async def flush(self) -> list[dict[str, Any]]:
        """Send what's gathered: one combined line for a burst, or each on its own when there are only a few.
        Returns what was published. Waits for a batch still being said, so shutdown loses nothing either."""
        async with self._send_lock:
            return await self._send_burst()

    async def _send_burst(self) -> list[dict[str, Any]]:
        burst, self._burst = self._burst, []
        waited, self._waited = self._waited, False
        if not burst:
            return []
        quiet = self.quiet()  # bedtime or a focus block may have started while these waited
        aloud = not quiet and not self.in_something()  # still busy after the cap: screen and phone only
        if len(burst) < (2 if waited else self.fold_min):
            out = []
            for entry in burst:
                item = {k: v for k, v in entry["item"].items() if k != "gathering"}
                item["spoken"] = aloud and await self._say(item["text"], entry["room"])
                item["held_for_quiet"] = quiet
                self.db.execute("UPDATE notifications SET spoken=?, held_for_quiet=? WHERE id=?",
                                (int(item["spoken"]), int(quiet), item["id"]))
                await self.bus.publish("notification", item)
                self._sent([item["id"]])
                out.append(item)
            return out
        texts = [b["item"]["text"].strip() for b in burst]
        shown = [t if t.endswith((".", "!", "?")) else t + "." for t in texts[:5]]
        lead = "came in while you were busy" if waited else "just came in"
        line = f"{len(texts)} things {lead}. " + " ".join(shown)
        if len(texts) > 5:
            line += f" Plus {len(texts) - 5} more in the console."
        room = next((b["room"] for b in burst if b["room"]), None)
        spoken = aloud and await self._say(line, room)
        ids = [b["item"]["id"] for b in burst]
        cur = self.db.execute("INSERT INTO notifications(ts, kind, text, spoken, held_for_quiet) VALUES(?,?,?,?,?)",
                              (time.time(), "burst", line, int(spoken), int(quiet)))
        marks = ",".join("?" * len(ids))
        self.db.execute(f"UPDATE notifications SET seen=1 WHERE id IN ({marks})", ids)  # the combined line carries them
        item = {"id": int(cur.lastrowid), "kind": "burst", "text": line, "spoken": spoken, "held_for_quiet": quiet,
                "urgent": False, "manual": False, "ts": time.time(), "folded": ids,
                "folded_kinds": sorted({b["item"]["kind"] for b in burst})}
        await self.bus.publish("notification", item)
        self._sent(ids)
        return [item]

    async def _say(self, text: str, room: str | None) -> bool:
        if self.speak is None:
            return False
        if room is None and not URGENT.get():  # an urgent one is for the whole house
            room = self.nearest()
        try:
            result = await self.speak(text, room)
        except Exception:  # noqa: BLE001
            log.exception("speaking a notification failed")
            return False
        # the voice reports a dead speaker, or nobody to hear it, instead of raising
        return not (isinstance(result, dict) and not result.get("spoken"))

    async def stop_folding(self) -> None:
        """On shutdown: send anything still gathered rather than drop it."""
        if self._flush_task is not None and not self._flush_task.done():
            self._flush_task.cancel()
        await self.flush()

    def list(self, limit: int = 50, unseen_only: bool = False) -> list[dict[str, Any]]:
        where = "WHERE seen=0" if unseen_only else ""
        return self.db.query(f"SELECT * FROM notifications {where} ORDER BY id DESC LIMIT ?", (limit,))

    def held(self) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM notifications WHERE held_for_quiet=1 AND seen=0 ORDER BY id")

    def mark_seen(self, ids: list[int] | None = None) -> int:
        if ids is None:
            return self.db.execute("UPDATE notifications SET seen=1 WHERE seen=0").rowcount
        marks = ",".join("?" * len(ids)) or "NULL"
        return self.db.execute(f"UPDATE notifications SET seen=1 WHERE id IN ({marks})", ids).rowcount


class CheckinService:
    def __init__(self, db: Database, bus: EventBus, clock: Clock, notifier: Notifier, tasks: TaskBoard,
                 loops: OpenLoops, reminders: Any = None, google: Any = None, times: tuple[str, ...] = (),
                 gym_keywords: tuple[str, ...] = ("session", "training", "client")) -> None:
        self.db = db
        self.bus = bus
        self.clock = clock
        self.notifier = notifier
        self.tasks = tasks
        self.loops = loops
        self.reminders = reminders
        self.google = google
        self.times = tuple(times)
        self.gym_keywords = gym_keywords
        self.unavailable: list[str] = []  # sources the last gather couldn't reach ("calendar", "email")
        self._task: asyncio.Task[Any] | None = None

    # ------------------------------------------------------------------ what needs him
    async def gather(self) -> list[dict[str, Any]]:
        now = self.clock.now()
        items: list[dict[str, Any]] = []
        for task in self.tasks.needs_you():
            items.append({"key": f"task:{task['id']}:{task['updated_at']}", "kind": "task",
                          "text": f"{task['title']}: {task['question']} (default: {task['default_answer']})"})
        for loop in self.loops.overdue(now.date()):
            who = f" {loop['who']}" if loop["who"] else ""
            items.append({"key": f"loop-overdue:{loop['id']}", "kind": "loop",
                          "text": f"Past its date: {loop['what']}{' for' + who if loop['direction'] == 'i_owe' else ' from' + who}"
                                  f" (was due {loop['due']})."})
        for loop in self.loops.due_soon(now.date(), days=1):
            items.append({"key": f"loop-soon:{loop['id']}", "kind": "loop",
                          "text": f"Due {'today' if loop['due'] == now.date().isoformat() else 'tomorrow'}: "
                                  f"{loop['what']}."})
        if self.reminders is not None:
            for rem in self.reminders.upcoming(hours=1):
                # the time is part of the key: a repeating or moved reminder keeps its id and is news again
                items.append({"key": f"reminder:{rem['id']}:{rem.get('due')}", "kind": "reminder",
                              "text": f"Coming up: {rem['text']} at {rem['due'][11:16]}."
                              if rem.get("due") else f"Coming up: {rem['text']}."})
        unavailable: list[str] = []
        if self.google is None:
            unavailable = ["calendar", "email"]
        else:
            try:
                for event in await self.google.events(now, now + timedelta(hours=2)):
                    title = event.get("title", "")
                    if not event.get("all_day") and any(k in title.lower() for k in self.gym_keywords):
                        start = str(event.get("start", ""))[11:16]
                        items.append({"key": f"event:{event.get('id')}:{event.get('start')}", "kind": "calendar",
                                      "text": f"{title} at {start}."})
            except Exception as exc:  # noqa: BLE001
                unavailable.append("calendar")
                log.info("calendar unavailable for check-in: %s", exc)
            try:
                for mail in await self.google.emails(hours=6, limit=10):
                    if mail.get("important") and mail.get("unread", True) and not mail.get("from_me"):
                        subject = str(mail.get("subject") or "").strip()
                        if not subject or subject == "(no subject)":
                            subject = (str(mail.get("snippet") or "").strip()[:60] or "no subject")
                        items.append({"key": f"mail:{mail.get('id')}", "kind": "email",
                                      "text": f"Email from {mail.get('from') or 'someone'}: {subject.rstrip('.')}."})
            except Exception as exc:  # noqa: BLE001
                unavailable.append("email")
                log.info("email unavailable for check-in: %s", exc)
        self.unavailable = unavailable
        return items

    def _seen(self) -> set[str]:
        return set(json.loads(self.db.get_setting("checkins.seen", "[]") or "[]"))

    def _mark(self, keys: list[str]) -> None:
        # oldest first, so the trim drops the oldest (a set's order would drop any, even the ones just raised)
        old = json.loads(self.db.get_setting("checkins.seen", "[]") or "[]")
        seen = list(dict.fromkeys([k for k in old if k not in keys] + list(keys)))[-500:]
        self.db.set_setting("checkins.seen", json.dumps(seen))

    async def run(self, force: bool = False, room: str | None = None, manual: bool = False) -> dict[str, Any]:
        """Speak up about anything new. Things already raised aren't raised twice.

        ``manual`` is the user pressing "Run a check-in now" (or asking for one): the answer goes back to the screen
        he asked from as ``summary`` (an all-clear included, so the button never looks dead) instead of being
        spoken or pushed.
        """
        items = await self.gather()
        seen = set() if force else self._seen()
        fresh = [i for i in items if i["key"] not in seen]
        result: dict[str, Any] = {"items": fresh, "notified": None, "unavailable": list(self.unavailable)}
        if fresh:
            count = len(fresh)
            lead = "One thing needs you." if count == 1 else f"{count} things need you."
            text = " ".join([lead, *[i["text"] for i in fresh[:3]]])
            if count > 3:
                text += f" Plus {count - 3} more in the console."
            result["notified"] = await self.notifier.notify("checkin", text, room=room, manual=manual)
            result["summary"] = text
            self._mark([i["key"] for i in fresh[:3]])  # the ones past three weren't said: next time
        else:
            result["summary"] = self._all_clear(already_raised=bool(items))
        self.db.set_setting("checkins.last", self.clock.now().isoformat())
        await self.bus.publish("checkin.done", {"count": len(fresh)})
        return result

    def _all_clear(self, already_raised: bool = False) -> str:
        """The one line a manual check-in shows when nothing new needs the user, including what it couldn't check."""
        email_checked = self.google is not None and "email" not in self.unavailable
        if already_raised:
            text = "Nothing new: everything that needs you was already flagged."
        else:
            text = "All clear: nothing's waiting on you, no loops due, no reminders in the next hour"
            text += " and no important unread email." if email_checked else "."
        if self.google is None:
            text += " Google isn't connected, so email wasn't checked."
        elif self.unavailable:
            text += f" I couldn't reach your {' or '.join(self.unavailable)} just now."
        return text

    def due_slot(self) -> str | None:
        """The scheduled check-in time that has just passed and hasn't run today, if any."""
        now = self.clock.now()
        if in_quiet_hours(now, self.notifier.quiet_start, self.notifier.quiet_end):
            return None
        done = json.loads(self.db.get_setting("checkins.slots_done", "{}") or "{}")
        today = now.date().isoformat()
        minute = now.hour * 60 + now.minute
        for slot in self.times:
            if 0 <= minute - _hm(slot) < 30 and done.get(slot) != today:
                return slot
        return None

    async def evening_held(self) -> dict[str, Any] | None:
        """From 19:00, once a day: the lines the daily budget held come out as one short line (or nothing)."""
        now = self.clock.now()
        today = now.date().isoformat()
        budget = getattr(self.notifier, "daybudget", None)
        if budget is None or self.notifier.quiet() \
                or not heldevening.due(now.strftime("%H:%M"), self.db.get_setting("notify.held_done", ""), today):
            return None
        self.db.set_setting("notify.held_done", today)
        text = heldevening.compose(budget.take_waiting(), today)
        return await self.notifier.notify("digest", text, push=True) if text else None

    async def tick(self) -> dict[str, Any] | None:
        try:
            await self.evening_held()
        except Exception:  # noqa: BLE001 - the evening line never stops a check-in
            log.debug("evening held line failed", exc_info=True)
        slot = self.due_slot()
        if slot is None:
            return None
        done = json.loads(self.db.get_setting("checkins.slots_done", "{}") or "{}")
        done[slot] = self.clock.now().date().isoformat()
        self.db.set_setting("checkins.slots_done", json.dumps(done))
        return await self.run()

    def start(self, interval: float = 60.0) -> None:
        self.notifier.resend_gathered()

        async def loop() -> None:
            while True:
                try:
                    await self.tick()
                except Exception:  # noqa: BLE001
                    log.exception("check-in failed")
                await asyncio.sleep(interval)

        self._task = asyncio.get_running_loop().create_task(loop(), name="checkins")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
