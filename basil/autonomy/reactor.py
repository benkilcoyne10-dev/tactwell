"""What Basil does when an anomaly fires, by autonomy policy.

* ``off``: log it, say nothing.
* ``suggest``: tell the user what was seen and the step Basil would take. Nothing changes.
* ``act``: take the safe step (close, lock, light on) and say so. With an API key Claude
  writes the words and may check more first (source "autonomous", so unlocking and opening
  are refused by the tools); without one, a deterministic step and message are used.
"""
from __future__ import annotations

import logging
from collections import deque
from typing import Any

from ..events import Event, EventBus
from .rules import is_safe_action

log = logging.getLogger(__name__)

STEP_WORDS = {
    "set_garage": "close the garage",
    "set_lock": "lock the {door} door",
    "set_light": "turn on the {room} light",
}


def describe(action: dict[str, Any]) -> str:
    args = {k: str(v).replace("_", " ") for k, v in action.get("args", {}).items()}
    return STEP_WORDS.get(action["tool"], action["tool"]).format(**{"door": "", "room": "", **args}).replace("  ", " ")


class Reactor:
    def __init__(self, bus: EventBus, home: Any, notifier: Any, policy: str = "suggest", brain: Any = None) -> None:
        self.bus = bus
        self.home = home
        self.notifier = notifier
        self.policy = policy
        self.brain = brain
        self.log: deque[dict[str, Any]] = deque(maxlen=200)  # runs for months: keep the newest
        self._unsub: Any = None
        # The simulator's motion and doors aren't the user's house: no paid model call to word them, a
        # "Simulator:" label, and nothing spoken or pushed to his phone. Set by the app.
        self.simulated = False
        # The user's autonomy ladder (set by the app). Once he has set "safe house steps" himself, that level wins over
        # the config policy: ask -> suggest, tell -> act and say so, do -> act quietly (logged, not spoken).
        # "off" in config still silences everything. Unlocking and opening are never safe steps (rules.py).
        self.ladder: Any = None
        self.journal: Any = None  # the undo journal (set by the app): a step it can reverse ends in "Undo?"
        self.snoozes: Any = None  # areas the user quieted for a while (snooze.py, set by the app)

    def _level(self) -> str | None:
        if self.ladder is None or self.policy == "off":
            return None
        try:
            return self.ladder.explicit("safe_house_steps")
        except Exception:  # noqa: BLE001
            return None

    async def _do(self, action: dict[str, Any]) -> Any:
        args = dict(action["args"])
        if action["tool"] == "set_garage":
            return await self.home.set_garage(False, source="autonomous")
        if action["tool"] == "set_lock":
            return await self.home.set_lock(args["door"], True, source="autonomous")
        if action["tool"] == "set_light":
            return await self.home.set_light(args["room"], True, source="autonomous")
        raise ValueError(f"not a safe autonomous step: {action}")

    async def handle(self, anomaly: dict[str, Any]) -> dict[str, Any]:
        action = anomaly.get("action")
        safe = is_safe_action(action)
        level = self._level()
        policy = {"ask": "suggest", "tell": "act", "do": "act"}.get(level or "", self.policy)
        outcome: dict[str, Any] = {"anomaly": anomaly, "policy": policy, "acted": False, "text": ""}
        if level:
            outcome["ladder"] = level
        if policy == "off":
            self.log.append(outcome)
            return outcome
        if policy == "act" and safe and self.brain is not None and self.brain.available and not self.simulated:
            prompt = (f"<anomaly>{anomaly['text']} (rule: {anomaly['kind']}, time {anomaly['time']})</anomaly>\n"
                      f"Autonomy policy: act. The safe step is to {describe(action)}. Check the house state, "
                      "take that step if it's still needed, then tell me in one or two short spoken sentences "
                      "what you saw and did.")
            try:
                reply = await self.brain.ask(prompt, session="autonomous", source="autonomous")
                if getattr(reply, "backup", False):  # the stand-in has no tools: its words say nothing about the house
                    raise RuntimeError("only the backup brain answered")
                # only this step, on this thing, and only when it worked counts as done
                acted = any(c["name"] == action["tool"] and c.get("ok") is True
                            and all((c.get("input") or {}).get(k) == v for k, v in action["args"].items())
                            for c in reply.tool_calls)
                # its words are dropped when it tried the step and missed: the plain step below reports instead
                missed = not acted and any(c["name"] == action["tool"] for c in reply.tool_calls)
                outcome.update(acted=acted, text="" if missed else reply.text, by="rule" if missed else "brain")
            except Exception as exc:  # noqa: BLE001
                log.warning("brain failed on an anomaly, using the plain step: %s", exc)
        # A standing auto-step the user asked for (the garage closing itself after an hour idle) runs under "suggest"
        # too; only "off" stops it. It is only ever a safe step: close, lock or light on.
        auto = bool(anomaly.get("auto")) and safe
        if (policy == "act" or auto) and safe and not outcome["acted"]:
            try:
                journal = self.journal if not self.simulated else None
                before = await journal.snapshot() if journal is not None else None
                await self._do(action)
                outcome["acted"] = True
                outcome["text"] = outcome["text"] or f"{anomaly['text']} I went ahead and {self._past(action)}."
                outcome.setdefault("by", "rule")
                # "I've taken the liberty… Undo?": a light it turned on can go back off; a close or a lock is
                # journalled as not undoable (an undo never opens or unlocks), so it gets no Undo
                entry = await journal.record_house(self._past(action), before, source="autonomous") \
                    if before is not None else None
                if isinstance(entry, dict) and entry.get("kind") == "house":
                    outcome["undo_id"] = int(entry["id"])
                    outcome["text"] = outcome["text"].rstrip() + " Undo?"
            except Exception as exc:  # noqa: BLE001
                outcome["text"] = f"{anomaly['text']} I tried to {describe(action)} but it failed: {exc}."
        if not outcome["text"]:
            step = f" Want me to {describe(action)}?" if safe else ""
            outcome["text"] = f"{anomaly['text']}{step}"
        # A step already taken can wait for morning; an untouched alert is urgent enough to break quiet hours.
        urgent = anomaly.get("severity") == "alert" and not outcome["acted"]
        if self.simulated:
            outcome["text"] = f"Simulator: {outcome['text']}"
            outcome["notification"] = await self.notifier.notify("simulator", outcome["text"], speak=False)
        elif (level == "do" and outcome["acted"]) or (self.snoozes is not None and self.snoozes.covers(anomaly)):
            # "just do it", or an area he snoozed: shown on the HUD and logged, not spoken or pushed
            outcome["notification"] = await self.notifier.notify("anomaly", outcome["text"], speak=False, push=False)
        elif outcome.get("undo_id") is not None:  # the phone gets an Undo button for this one action
            outcome["notification"] = await self.notifier.notify("anomaly", outcome["text"], urgent=urgent,
                                                                 ref={"undo_id": outcome["undo_id"]})
        else:
            outcome["notification"] = await self.notifier.notify("anomaly", outcome["text"], urgent=urgent)
        if outcome["acted"] and self.ladder is not None and not self.simulated:
            try:
                self.ladder.record("safe_house_steps", outcome["text"], outcome.get("undo_id"))
            except Exception:  # noqa: BLE001
                log.debug("ladder log failed", exc_info=True)
        await self.bus.publish("autonomy.reacted", {k: v for k, v in outcome.items() if k != "notification"})
        self.log.append(outcome)
        return outcome

    @staticmethod
    def _past(action: dict[str, Any]) -> str:
        words = describe(action)
        for verb, past in (("close", "closed"), ("lock", "locked"), ("turn on", "turned on")):
            if words.startswith(verb):
                return past + words[len(verb):]
        return "did that"

    async def _on_anomaly(self, event: Event) -> None:
        await self.handle(event.data)

    def start(self) -> None:
        self._unsub = self.bus.subscribe("anomaly.detected", self._on_anomaly)

    def stop(self) -> None:
        if self._unsub:
            self._unsub()
