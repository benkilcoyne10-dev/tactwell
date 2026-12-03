"""The number on the installed Basil app's icon: what needs the user right now.

Real emails waiting on him (each once, never the demo inbox), the questions Basil is waiting on him for, and
confirmations waiting for his yes. Set by the HUD whenever it's open and by the service worker with every push,
so it stays right with the app closed; at zero the badge clears.
"""
from __future__ import annotations

from typing import Any

MAX_BADGE = 99


def badge_count(pending_mail: list[dict[str, Any]], tasks_waiting: list[dict[str, Any]], confirmations: int) -> dict[str, int]:
    mail = sum(1 for i in pending_mail if str(i.get("source") or "") not in ("fixture", "demo"))
    tasks = len(tasks_waiting)
    confirm = max(0, int(confirmations))
    return {"count": min(MAX_BADGE, mail + tasks + confirm), "mail": mail, "tasks": tasks, "confirm": confirm}


def current(app: Any) -> dict[str, int]:
    """The badge for Basil as he is now; a part that can't be read counts as nothing rather than failing."""
    try:
        mail = app.inbox.pending()
    except Exception:  # noqa: BLE001
        mail = []
    try:
        tasks = app.board.needs_you()
    except Exception:  # noqa: BLE001
        tasks = []
    try:
        confirm = len(app.confirmations.list_pending())
    except Exception:  # noqa: BLE001
        confirm = 0
    return badge_count(mail, tasks, confirm)
