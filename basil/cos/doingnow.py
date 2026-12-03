"""What Basil is doing now: one live list of everything working on the user's behalf (staff jobs, standing staff duties,
mail watches, the overnight builder, the local brain, Garlic's security sweep), each with why it exists and what it
costs. Plain code over state Basil already keeps; no model call, no network.

`build()` is pure (tests feed it plain dicts); `DoingNow.collect()` gathers the inputs from the live app.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

LOCK_STALE_S = 100 * 60  # matches scripts/run_lock.py: an older lock was left by a run that died

# the whole sentence only: "help me answer Sam asking what are you doing" is not a status question
_ASK = re.compile(r"^\W*(?:(?:hey|ok|okay)\W+)?(?:basil\W+)?(?:(?:so|and)\s+)?"
                  r"(?:what (?:are|r) (?:you|u) (?:doing|working on|up to|running)|what'?s running|what is running)"
                  r"(?:\s+(?:right now|now|today|tonight))?(?:\W+basil)?\W*$", re.I)


def is_doing_request(text: str) -> bool:
    return bool(_ASK.search(text or ""))


def _money(usd: float) -> str:
    if usd <= 0:
        return "free"
    return f"${usd:.2f}" if usd >= 0.01 else "under 1¢"


def _ago(seconds: float) -> str:
    m = max(0, int(seconds // 60))
    return f"{m} min" if m < 90 else f"{m // 60} h {m % 60:02d} m"


def build(*, now: float, staff: list[dict[str, Any]] | None = None, watches: list[dict[str, Any]] | None = None,
          lock: dict[str, Any] | None = None, local: dict[str, Any] | None = None, eval_running: bool = False,
          security: dict[str, Any] | None = None, jobs: dict[str, Any] | None = None,
          month: dict[str, Any] | None = None, garmin: dict[str, Any] | None = None) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    job_cost = {r["purpose"]: float(r.get("cost") or 0) for r in (jobs or {}).get("jobs", [])}

    for emp in staff or []:
        name, emoji = emp.get("name", "?"), emp.get("emoji", "")
        for w in emp.get("working") or []:
            rows.append({"kind": "staff", "live": True, "icon": emoji, "title": f"{name}: {w.get('task', '')}"[:140],
                         "why": emp.get("title") or "staff job", "cost": "Claude, billed when it finishes"})
        st = emp.get("standing")
        if isinstance(st, dict) and st.get("task"):
            last = emp.get("last") or {}
            spent = float(last.get("cost_usd") or 0)
            rows.append({"kind": "standing", "live": False, "icon": emoji,
                         "title": f"{name} {st.get('days', 'daily')} at {st.get('at', '?')}: {st['task']}"[:140],
                         "why": (emp.get("brief") or emp.get("title") or "")[:140],
                         "cost": f"last run {_money(spent)}" if last else "no run yet"})

    for w in watches or []:
        since = float(w.get("since") or now)
        until = float(w.get("until") or now)
        rows.append({"kind": "watch", "live": True, "icon": "✉",
                     "title": f"Watching your mail for “{w.get('term', '')}”",
                     "why": f"you asked {_ago(now - since)} ago; lapses in {max(0, int((until - now) // 86400))} d",
                     "cost": "free (plain code)"})

    if lock and now - float(lock.get("since") or 0) < LOCK_STALE_S:
        rows.append({"kind": "build", "live": True, "icon": "🛠",
                     "title": f"Overnight builder at work ({_ago(now - float(lock['since']))} in)",
                     "why": "working down the roadmap while you sleep; every change tested and snapshotted",
                     "cost": "The user's Claude Code plan, not Basil's API budget"})

    if local and local.get("configured"):
        busy = eval_running
        rows.append({"kind": "brain", "live": busy, "icon": "🧠",
                     "title": (f"Local brain ({local.get('model') or 'model'}): "
                               + ("running the local eval" if busy else
                                  f"{int(local.get('turns') or 0)} turns answered" if local.get("ready")
                                  else "not reachable")),
                     "why": "answers on hardware you own first, so Claude is the upgrade, not the dependency",
                     "cost": "free (your electricity)"})

    if garmin and garmin.get("line"):
        rows.append({"kind": "garmin", "live": bool(garmin.get("live")), "icon": "⌚", "title": garmin["line"][:140],
                     "why": "keeps sleep, training and the lift log current without tripping Garmin's limits",
                     "cost": "free (plain code)"})

    if security and security.get("checked_at"):
        rows.append({"kind": "security", "live": False, "icon": "🧄",
                     "title": f"Garlic's security sweep: {security.get('summary', '')}"[:140],
                     "why": "nightly check of ports, tokens and dependencies on this PC",
                     "cost": "free (plain code)"})

    top = sorted(((p, c) for p, c in job_cost.items() if c > 0), key=lambda pc: -pc[1])[:3]
    live = sum(1 for r in rows if r["live"])
    head = f"{live} thing{'s' if live != 1 else ''} running now" if live else "Nothing running this minute"
    extra = len(rows) - live
    if extra:
        head += f", {extra} on a schedule"
    out = {"rows": sorted(rows, key=lambda r: not r["live"]), "live": live, "head": head,
           "month": (month or {}).get("line"), "top_jobs": [{"purpose": p, "cost": round(c, 4)} for p, c in top]}
    out["line"] = head + (f". {out['month']}." if out["month"] else ".")
    return out


def spoken(p: dict[str, Any]) -> str:
    live = [r["title"] for r in p["rows"] if r["live"]][:3]
    said = p["line"]
    if live:
        said += " " + "; ".join(live) + "."
    return said


def read_lock(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


class DoingNow:
    def __init__(self, app: Any, lock_path: Path, time_fn: Any = time.time) -> None:
        self.app = app
        self.lock_path = lock_path
        self._time = time_fn

    async def collect(self) -> dict[str, Any]:
        a = self.app
        today = a.clock.now().date()
        local = None
        mind = getattr(a, "local_mind", None)
        if mind is not None:
            try:
                local = {**mind.status(), "ready": await mind.ready()}
            except Exception:  # noqa: BLE001 - a dead local engine is a row, not a crash
                local = {"configured": True, "ready": False}
        from ..brain import governor
        from ..brain.jobs import job_costs

        def safe(fn: Any, default: Any) -> Any:
            try:
                return fn()
            except Exception:  # noqa: BLE001 - one broken source must not blank the whole panel
                return default

        ev = getattr(a, "localeval", None)
        sec = getattr(a, "securitywatch", None)
        garmin = getattr(a, "garmin_sync", None)
        return build(now=self._time(), staff=safe(a.staff.status, []), watches=safe(a.mailwatch.list, []),
                     lock=read_lock(self.lock_path), local=local, eval_running=bool(ev and ev.running),
                     security=safe(sec.status, None) if sec else None,
                     jobs=safe(lambda: job_costs(a.db, today), {}),
                     month=safe(lambda: governor.status(a.db, today, a.brain.local is not None), {}),
                     garmin=safe(lambda: garmin.status() if a.garmin_configured() else None, None)
                     if garmin is not None else None)

    async def answer(self, text: str) -> str | None:
        if not is_doing_request(text):
            return None
        return spoken(await self.collect())


def register_doing_tools(registry: Any, doing: DoingNow) -> None:
    from ..skills.registry import Tool, obj_schema

    async def now_doing(a: dict[str, Any], c: Any) -> Any:
        return await doing.collect()

    registry.register(Tool(
        "doing_now",
        "Everything Basil has working for the user right now: staff jobs, standing staff duties, mail watches, the "
        "overnight builder, the local brain and Garlic's sweep, each with why it exists and what it costs, plus "
        "this month's spend.", obj_schema({}), now_doing, category="cos"))


__all__ = ["DoingNow", "build", "is_doing_request", "spoken", "register_doing_tools"]
