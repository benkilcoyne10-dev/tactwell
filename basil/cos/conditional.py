"""Conditional reminders: a reminder with a condition the user sets himself, checked against real data when its moment
comes. "Remind me to bring the snow brush if it's below 20 when I leave", "at 8 PM if the LLC report task is still
open", "when I get home if I didn't train". When the condition holds Basil says one line that carries the data that
made it true ("It's 14°F out."); when it doesn't, he says nothing and logs that he checked.

Triggers: a time ("at"), getting home ("arrive") or leaving ("leave", from presence). Conditions: colder or warmer
than a temperature, rain or snow in the next few hours (Open-Meteo), trained or not today (real workouts only; demo
rows never count), a task still open on the board. Data Basil can't read right now is said plainly, never guessed.
Each reminder is one-shot, like "remind me when I get home".
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from typing import Any

log = logging.getLogger(__name__)

KEY = "conditional.reminders"
HISTORY_KEY = "conditional.history"
TRIGGERS = ("at", "arrive", "leave")
CONDITIONS = ("below_f", "above_f", "rain", "snow", "not_trained", "trained", "task_open")
RAIN_PCT = 50
AHEAD_H = 4


def describe(cond: dict[str, Any]) -> str:
    t = cond.get("type")
    if t == "below_f":
        return f"if it's below {cond['f']:g}°F"
    if t == "above_f":
        return f"if it's above {cond['f']:g}°F"
    if t == "rain":
        return "if rain is likely soon"
    if t == "snow":
        return "if snow is coming"
    if t == "not_trained":
        return "if you haven't trained today"
    if t == "trained":
        return "if you trained today"
    if t == "task_open":
        return f"if \"{cond['match']}\" is still open"
    return ""


def _when_text(trigger: dict[str, Any]) -> str:
    if trigger["type"] == "arrive":
        return "when you get home"
    if trigger["type"] == "leave":
        return "when you leave"
    try:
        return f"at {datetime.fromisoformat(trigger['at']).strftime('%a %I:%M %p').replace(' 0', ' ')}"
    except (KeyError, ValueError):
        return "at the time you set"


class ConditionalReminders:
    def __init__(self, db: Any, bus: Any, clock: Any, notifier: Any, weather: Any = None, health: Any = None,
                 board: Any = None) -> None:
        self.db, self.bus, self.clock, self.notifier = db, bus, clock, notifier
        self.weather, self.health, self.board = weather, health, board
        self._task: asyncio.Task[Any] | None = None

    # ------------------------------------------------------------------ storage
    def items(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(KEY, "[]") or "[]")
        except ValueError:
            return []
        return data if isinstance(data, list) else []

    def _save(self, items: list[dict[str, Any]]) -> None:
        self.db.set_setting(KEY, json.dumps(items))

    def history(self) -> list[dict[str, Any]]:
        try:
            return list(json.loads(self.db.get_setting(HISTORY_KEY, "[]") or "[]"))
        except ValueError:
            return []

    def _log(self, item: dict[str, Any], fired: bool, why: str) -> None:
        rows = [{"text": item["text"], "fired": fired, "why": why, "at": self.clock.now().isoformat(timespec="minutes")}]
        self.db.set_setting(HISTORY_KEY, json.dumps((rows + self.history())[:20]))

    def add(self, text: str, trigger: dict[str, Any], condition: dict[str, Any]) -> dict[str, Any]:
        text = " ".join(str(text).split())[:200]
        if not text:
            raise ValueError("say what to remind you about")
        kind = trigger.get("type")
        if kind not in TRIGGERS:
            raise ValueError("when: a time ('at'), getting home ('arrive') or leaving ('leave')")
        trig: dict[str, Any] = {"type": kind}
        if kind == "at":
            from ..tools.reminders import parse_when

            now = self.clock.now()
            due = parse_when(str(trigger.get("at") or ""), now)
            if due <= now:
                raise ValueError("that time has already passed")
            trig["at"] = due.isoformat(timespec="minutes")
        ctype = condition.get("type")
        if ctype not in CONDITIONS:
            raise ValueError(f"condition must be one of {', '.join(CONDITIONS)}")
        cond: dict[str, Any] = {"type": ctype}
        if ctype in ("below_f", "above_f"):
            try:
                cond["f"] = float(condition["f"])
            except (KeyError, TypeError, ValueError):
                raise ValueError("give the temperature in °F") from None
        if ctype == "task_open":
            cond["match"] = " ".join(str(condition.get("match") or "").split())[:60]
            if not cond["match"]:
                raise ValueError("which task?")
        items = self.items()
        item = {"id": max([i["id"] for i in items], default=0) + 1, "text": text, "trigger": trig, "condition": cond,
                "created": self.clock.now().isoformat(timespec="minutes")}
        self._save(items + [item])
        return {**item, "summary": f"{text}, {_when_text(trig)} {describe(cond)}"}

    def cancel(self, item_id: int) -> bool:
        items = self.items()
        keep = [i for i in items if i["id"] != int(item_id)]
        self._save(keep)
        return len(keep) != len(items)

    # ------------------------------------------------------------------ checking conditions
    async def _weather(self) -> dict[str, Any] | None:
        if self.weather is None:
            return None
        try:
            data = await self.weather.get()
        except Exception:  # noqa: BLE001
            return None
        return data if data.get("available") and not data.get("stale") else None  # old numbers decide nothing

    async def evaluate(self, cond: dict[str, Any]) -> tuple[bool | None, str]:
        """(holds, the data behind it). None means Basil couldn't check, and the reason says why."""
        t = cond["type"]
        if t in ("below_f", "above_f", "rain", "snow"):
            w = await self._weather()
            if w is None:
                return None, "I couldn't check the weather"
            if t in ("below_f", "above_f"):
                temp = (w.get("now") or {}).get("temp_f")
                if temp is None:
                    return None, "I couldn't read the temperature"
                feels = (w.get("now") or {}).get("feels_f")
                said = f"It's {round(temp)}°F out" + (f", feels like {round(feels)}" if feels is not None
                                                     and abs(feels - temp) >= 5 else "")
                return (temp < cond["f"] if t == "below_f" else temp > cond["f"]), said
            hours = (w.get("hours") or [])[:AHEAD_H]
            if t == "rain":
                wet = [h for h in hours if (h.get("precip_pct") or 0) >= RAIN_PCT]
                if not wet:
                    return False, "no rain in the next few hours"
                peak = max(wet, key=lambda h: h.get("precip_pct") or 0)
                return True, f"{peak['precip_pct']}% chance of rain around {str(peak.get('time', ''))[11:16]}"
            snowy = [h for h in hours if "snow" in str(h.get("label", "")).lower()]
            nights = w.get("snow_nights") or []
            if snowy:
                return True, f"snow around {str(snowy[0].get('time', ''))[11:16]}"
            if nights and (nights[0].get("total_in") or 0) > 0:  # dry nights are listed too, with 0
                return True, "snow is in tonight's forecast"
            return False, "no snow coming"
        if t in ("trained", "not_trained"):
            if self.health is None:
                return None, "I can't see your training"
            today = self.clock.now().date().isoformat()
            rows = self.health.db.query("SELECT kind, duration_min FROM workouts WHERE date=? AND "
                                        "COALESCE(source,'') NOT IN ('demo','simulator','fixture')", (today,))
            did = bool(rows)
            what = f"you logged {rows[0]['kind']} today" if did else "no workout logged today"
            return (did if t == "trained" else not did), what
        if t == "task_open":
            if self.board is None:
                return None, "I can't see the task list"
            match = cond["match"].lower()
            hits = [r for r in self.board.list(include_done=True) if match in str(r.get("title", "")).lower()]
            if not hits:
                return None, f"I couldn't find a task called \"{cond['match']}\""
            open_ = [r for r in hits if r.get("state") not in ("done", "dropped")]
            return bool(open_), (f"\"{open_[0]['title']}\" is still open" if open_ else "it's done")
        return None, "I don't know that condition"

    async def _fire(self, item: dict[str, Any]) -> bool:
        holds, why = await self.evaluate(item["condition"])
        if holds is False:
            self._log(item, False, why)
            await self.bus.publish("conditional.skipped", {"id": item["id"], "why": why})
            return False
        line = (f"Reminder: {item['text']}. {why[0].upper()}{why[1:]}." if holds
                else f"Reminder: {item['text']}. ({why}, so I'm saying it anyway.)")
        self._log(item, True, why)
        # The user set it himself, so it speaks even in quiet hours, like a timed reminder
        await self.notifier.notify("reminder", line, urgent=True)
        await self.bus.publish("conditional.fired", {"id": item["id"], "text": line})
        return True

    async def check_time(self) -> int:
        """Fire (or quietly skip) the timed ones that are due; returns how many were checked."""
        now = self.clock.now()
        items = self.items()
        due = []
        for i in items:
            if i["trigger"]["type"] != "at":
                continue
            try:
                at = datetime.fromisoformat(i["trigger"]["at"])
            except ValueError:
                due.append(i)
                continue
            if at.tzinfo is None and now.tzinfo is not None:
                at = at.replace(tzinfo=now.tzinfo)
            if at <= now:
                due.append(i)
        if not due:
            return 0
        for item in due:
            # taken off one at a time: an error or a restart on this one never loses the rest
            self._save([i for i in self.items() if i != item])
            try:
                await self._fire(item)
            except Exception:  # noqa: BLE001
                log.exception("a conditional reminder failed")
        return len(due)

    async def on_presence(self, event: Any) -> None:
        data = getattr(event, "data", event) or {}
        new, old = data.get("state"), data.get("previous")
        if old not in ("home", "away") or new == old or new not in ("home", "away"):
            return  # the first sighting after a restart isn't arriving or leaving
        when = "arrive" if new == "home" else "leave"
        items = self.items()
        due = [i for i in items if i["trigger"]["type"] == when]
        if not due:
            return
        self._save([i for i in items if i not in due])
        for item in due:
            await self._fire(item)

    # ------------------------------------------------------------------ lifecycle
    def start(self, interval: float = 30.0) -> None:
        async def loop() -> None:
            while True:
                try:
                    await self.check_time()
                except Exception:  # noqa: BLE001
                    log.exception("conditional reminder check failed")
                await asyncio.sleep(interval)

        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(loop(), name="conditional-reminders")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None


def register_conditional_tools(registry: Any, service: ConditionalReminders) -> None:
    from ..skills.registry import Tool, obj_schema

    async def handle(a: dict[str, Any], c: Any) -> Any:
        action = str(a.get("action") or "add")
        if action == "list":
            return {"reminders": [{**i, "summary": f"{i['text']}, {_when_text(i['trigger'])} "
                                                   f"{describe(i['condition'])}"} for i in service.items()],
                    "recent": service.history()[:5]}
        if action == "cancel":
            return {"cancelled": service.cancel(int(a.get("id") or 0))}
        cond = {"type": a.get("condition"), "f": a.get("temp_f"), "match": a.get("task")}
        trig = {"type": a.get("when"), "at": a.get("at")}
        try:
            item = service.add(str(a.get("text") or ""), trig, cond)
        except ValueError as exc:
            return {"error": str(exc)}
        return {**item, "note": "Confirm in one short line using the summary. If the condition doesn't hold then, "
                                "Basil stays quiet."}

    registry.register(Tool(
        "conditional_reminder",
        "A reminder that only fires if a condition holds when its moment comes, checked against real data: "
        "'remind me to bring the snow brush if it's below 20 when I leave' (when=leave, condition=below_f, "
        "temp_f=20), 'at 8 PM if the LLC report task is still open' (when=at, at='8 pm', condition=task_open, "
        "task='LLC report'), 'when I get home if I didn't train' (when=arrive, condition=not_trained). Also "
        "action=list and action=cancel.",
        obj_schema({"action": {"type": "string", "enum": ["add", "list", "cancel"]},
                    "text": {"type": "string", "description": "what to remind the user of"},
                    "when": {"type": "string", "enum": list(TRIGGERS)},
                    "at": {"type": "string", "description": "for when=at: '8 pm', 'tomorrow at 7', an ISO time"},
                    "condition": {"type": "string", "enum": list(CONDITIONS)},
                    "temp_f": {"type": "number"}, "task": {"type": "string"},
                    "id": {"type": "integer"}}, []),
        handle, category="reminders"))
