"""Local-first background jobs: summaries, digests and labels that nobody is waiting on go to the local brain when
The user's background switch (Systems -> Brain, "Background jobs") says Local and the model server answers; Claude takes
them otherwise, or when the local model fails. Every job is logged per day and per purpose with the mind that ran it
and its estimated cost (local runs cost $0), so Basil can show what each kind of job costs.

Jobs call ``try_local()`` first and fall back to their own Claude call, then ``record_job()`` the Claude cost.
"""
from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from typing import Any

log = logging.getLogger(__name__)

KEY = "jobs:"  # + ISO date


def _today(brain: Any) -> date:
    fn = getattr(getattr(brain, "ledger", None), "_today", None)
    try:
        return fn() if callable(fn) else date.today()
    except Exception:  # noqa: BLE001
        return date.today()


def _db(brain: Any) -> Any:
    return getattr(getattr(brain, "ledger", None), "db", None)


JOB_MODEL_KEY = "brain.background_model"  # "haiku" or "" (the same model as conversations)
HAIKU = "claude-haiku-5-5"


def job_model(brain: Any, default: str) -> str:
    """The Claude model for a write-up nobody is waiting on: Haiku when the user picked it, else ``default``."""
    db = _db(brain)
    return HAIKU if db is not None and db.get_setting(JOB_MODEL_KEY, "") == "haiku" else default


def record_job(brain: Any, purpose: str, mind: str, cost_usd: float = 0.0) -> None:
    """Count one run of a background job: which mind ran it and what it cost."""
    db = _db(brain)
    if db is None:
        return
    key = f"{KEY}{_today(brain).isoformat()}"
    try:
        data = json.loads(db.get_setting(key, "") or "{}")
    except ValueError:
        data = {}
    row = data.setdefault(purpose, {"runs": 0, "local": 0, "claude": 0, "cost": 0.0})
    row["runs"] += 1
    row["local" if mind == "local" else "claude"] += 1
    row["cost"] = round(row["cost"] + float(cost_usd or 0.0), 5)
    db.set_setting(key, json.dumps(data))


async def try_local(brain: Any, purpose: str, system: str, user: str, max_tokens: int = 400) -> str | None:
    """The job's text from the local brain when the background switch says Local and it answers; None otherwise
    (the caller then uses Claude). A local failure is logged and falls through to Claude."""
    if brain is None:
        return None
    try:
        local_first = brain.background_mode() == "local"
    except Exception:  # noqa: BLE001
        local_first = False
    if not local_first:  # the cost governor: a feature past the user's monthly budget falls back to the local brain
        db = _db(brain)
        if db is not None:
            from .governor import over_budget
            try:
                local_first = over_budget(db, purpose, _today(brain))
            except Exception:  # noqa: BLE001
                local_first = False
    offline = getattr(brain, "is_offline", None)
    if not local_first and callable(offline):
        local_first = offline()  # the line is down: Claude can't take the job
    local = getattr(brain, "local", None)
    if not local_first or local is None:
        return None
    try:
        if not await local.ready():
            return None
        text = await local.complete(system, user, max_tokens)
    except Exception:  # noqa: BLE001 - Claude takes it
        log.warning("local brain failed on the %s job; Claude takes it", purpose, exc_info=True)
        return None
    if not text:
        return None
    record_job(brain, purpose, "local", 0.0)
    return text


def job_costs(db: Any, today: date, days: int = 7) -> dict[str, Any]:
    """Per purpose over the last `days`: runs, how many ran locally, and the estimated Claude cost."""
    rows: dict[str, dict[str, Any]] = {}
    for back in range(days):
        try:
            data = json.loads(db.get_setting(f"{KEY}{(today - timedelta(days=back)).isoformat()}", "") or "{}")
        except ValueError:
            continue
        for purpose, r in data.items():
            acc = rows.setdefault(purpose, {"purpose": purpose, "runs": 0, "local": 0, "claude": 0, "cost": 0.0})
            for k in ("runs", "local", "claude"):
                acc[k] += int(r.get(k, 0))
            acc["cost"] = round(acc["cost"] + float(r.get("cost", 0.0)), 4)
    out = sorted(rows.values(), key=lambda r: (-r["cost"], -r["runs"]))
    return {"days": days, "jobs": out, "cost": round(sum(r["cost"] for r in out), 4),
            "local_share": round(sum(r["local"] for r in out) / max(1, sum(r["runs"] for r in out)), 2)}
