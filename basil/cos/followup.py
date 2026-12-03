"""Follow-up nudges with a draft: when someone has gone quiet on the user, Basil has the follow-up already written.

A "they owe you" loop with no movement for ``QUIET_DAYS`` gets a ready email: to the right person, as a
reply in the same thread when Basil knows it ("Re: <subject>"), with a body that fits how long it's been
(a light bump first, a "still on your radar?" after ten days). Nothing is sent and nothing is created in
Gmail: the HUD shows the draft with Copy and Open thread, and the user sends it himself.

Rules and templates, no model call. Each draft names the person, the thread and how many days it's been,
which he can't see at a glance, so it isn't a generic reminder.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

QUIET_DAYS = 4  # no movement on the loop for this long
LONG_WAIT = 10  # past this, ask whether it's still on their radar


def _first(who: str) -> str:
    w = str(who or "").strip()
    if not w or "@" in w or w.isupper():
        return ""
    return w.split()[0]


def _waited(loop: dict[str, Any], meta: dict[str, Any], now: datetime) -> int:
    sent = meta.get("sent_at") or ""
    try:
        start = datetime.fromisoformat(str(sent)).timestamp() if sent else float(loop["created_at"])
    except ValueError:
        start = float(loop["created_at"])
    return max(0, int((now.timestamp() - start) // 86400))


def draft(loop: dict[str, Any], meta: dict[str, Any] | None, now: datetime, sign: str = "") -> dict[str, Any]:
    meta = meta or {}
    sign = sign or "[your name]"
    first = _first(loop.get("who") or "")
    about = str(meta.get("about") or loop.get("what") or "").removeprefix("Reply about ").strip() or "this"
    days = _waited(loop, meta, now)
    hello = f"Hi {first}," if first else "Hi,"
    if days >= LONG_WAIT:
        body = (f"{hello}\n\nI wanted to circle back on {about}. Is this still on your radar, or is there someone "
                f"else I should be talking to?\n\nThanks,\n{sign}")
    else:
        body = (f"{hello}\n\nJust bumping this up in case it got buried: {about}. Any update when you get a "
                f"chance?\n\nThanks,\n{sign}")
    subject = str(meta.get("subject") or "").strip()
    subject = subject if subject.lower().startswith("re:") else (f"Re: {subject}" if subject else f"Following up: {about}")
    tid = str(meta.get("thread_id") or "")
    return {"loop_id": loop["id"], "who": loop.get("who") or "", "what": loop.get("what") or "", "waited_days": days,
            "to": str(meta.get("to_addr") or ""), "subject": subject, "body": body,
            "open_url": f"https://mail.google.com/mail/u/0/#all/{tid}" if tid else ""}


def followups(loops: list[dict[str, Any]], meta: dict[str, dict[str, Any]], now: datetime,
              sign: str = "") -> list[dict[str, Any]]:
    """Drafts for every quiet owed-to-you loop, longest wait first."""
    out = []
    for lp in loops:
        if lp.get("direction") != "owed_to_me" or lp.get("status", "open") != "open":
            continue
        m = meta.get(str(lp["id"]))
        quiet_s = now.timestamp() - float(lp.get("updated_at") or lp["created_at"])
        if m is None and quiet_s < QUIET_DAYS * 86400:
            continue
        d = draft(lp, m, now, sign)
        if m is not None and d["waited_days"] < QUIET_DAYS + 1:
            continue  # the watcher files at 3 days; give them a couple more before the nudge
        out.append(d)
    return sorted(out, key=lambda d: -d["waited_days"])


def register_followup_tools(registry: Any, loops: Any, watch: Any, clock: Any, sign: Any = "") -> None:
    from ..skills.registry import Tool, obj_schema

    async def follow_up_drafts(a: dict[str, Any], c: Any) -> Any:
        meta = watch.meta() if watch is not None else {}
        out = followups(loops.list(), meta, clock.now(), sign() if callable(sign) else sign)
        if a.get("loop_id"):
            out = [d for d in out if d["loop_id"] == int(a["loop_id"])]
        return {"drafts": out, "note": "Drafts only: nothing was sent or saved to Gmail. The user sends them himself "
                                       "(the HUD has Copy and Open thread under Tasks → Open loops)."}

    registry.register(Tool("follow_up_drafts", "Ready-to-send follow-up emails for people who've gone quiet on the user "
                                               "(owed-to-you loops with no movement for a few days). Use for \"who "
                                               "should I nudge?\" or \"write a follow-up to …\". Never sends.",
                           obj_schema({"loop_id": {"type": "integer"}}), follow_up_drafts,
                           category="info", timeout_s=20))
