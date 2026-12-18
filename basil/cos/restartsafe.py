""""Is it safe to restart the PC?": what would be missed in the next hour. Read-only, no model call."""
from __future__ import annotations

import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from .instant import _hm

LOCK_STALE_S = 100 * 60  # as scripts/run_lock.py
_ASK = re.compile(r"^(?:basil[, ]+)?(?:is it (?:safe|ok|okay|fine) to (?:restart|reboot)|can i (?:safely )?(?:restart|reboot))"
                  r" (?:the|this|my) (?:pc|computer|laptop)(?: (?:now|right now))?$", re.I)


class RestartSafe:
    def __init__(self, reminders: Any, lock: Path) -> None:
        self.reminders, self.lock = reminders, lock

    def _building(self) -> bool:
        try:
            return time.time() - float(json.loads(self.lock.read_text(encoding="utf-8"))["since"]) < LOCK_STALE_S
        except (OSError, ValueError, KeyError, TypeError):
            return False

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        if not person or not _ASK.match(" ".join(text.split()).strip(" .?!")):
            return None
        due = self.reminders.upcoming(1)
        waits = []
        if due:  # what it says is not read out: this can be asked on a shared speaker
            at = _hm(datetime.fromisoformat(due[0]["due"]))
            waits.append(f"{'a reminder or timer is' if len(due) == 1 else f'{len(due)} reminders or timers are'} "
                         f"due within the hour, the first at {at}")
        if self._building():
            waits.append("a build run is working on my code")
        if not waits:
            return "Yes. Nothing is due in the next hour and no run is working.", "restart_safe"
        return f"I'd wait: {', and '.join(waits)}.", "restart_safe"
