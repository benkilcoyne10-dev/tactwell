"""What Basil learned today: the facts, preferences and rules he saved since midnight, each with undo.

Shown as one line on Us in the evening (from 5 PM) so the user can see what stuck and take back anything that
shouldn't have. Only real, active memories count: guesses still waiting for the user's yes live in "What I've
noticed", and demo, simulator, scenario, fixture and zz-test rows never show. Undo only reaches today's
memories, so the card can't delete anything older.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

EVENING_HOUR = 17
SKIP_KINDS = ("episode_summary", "profile", "routine")
SKIP_SOURCES = ("demo", "scenario", "fixture", "simulator", "seed", "profile")
SKIP_MARKS = ("zz-test", "demo", "fixture", "simulator")
LABEL = {"fact": "fact", "preference": "preference", "rule": "rule", "note": "note", "lesson": "lesson"}


def _start_of_day(now: datetime) -> float:
    return now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def learned_today(db: Any, now: datetime) -> dict[str, Any]:
    placeholders = ",".join("?" for _ in SKIP_KINDS)
    rows = db.query(f"SELECT id, kind, content, tags, source, provenance, created_at FROM memories "
                    f"WHERE created_at>=? AND status='active' AND kind NOT IN ({placeholders}) ORDER BY created_at",
                    (_start_of_day(now), *SKIP_KINDS))
    items = []
    for r in rows:
        tags = {t for t in str(r["tags"] or "").split(",") if t}
        text = str(r["content"] or "")
        if str(r["source"] or "").lower() in SKIP_SOURCES or tags & set(SKIP_MARKS) or "zz-test" in text.lower():
            continue
        items.append({"id": int(r["id"]), "kind": LABEL.get(r["kind"], r["kind"]), "content": text,
                      "provenance": r["provenance"],
                      "at": datetime.fromtimestamp(float(r["created_at"]), now.tzinfo).strftime("%I:%M %p").lstrip("0")})
    return {"items": items, "count": len(items), "evening": now.hour >= EVENING_HOUR, "line": line(items)}


def line(items: list[dict[str, Any]]) -> str:
    """'Today I learned 2 things: you take your coffee black; a rule: never book before 9 AM.'"""
    if not items:
        return ""
    bits = [(f"a rule: {i['content']}" if i["kind"] == "rule" else i["content"]).rstrip(".") for i in items[:3]]
    more = f", and {len(items) - 3} more" if len(items) > 3 else ""
    noun = "thing" if len(items) == 1 else "things"
    return f"Today I learned {len(items)} {noun}: " + "; ".join(bits) + more + "."


def undo(db: Any, store: Any, memory_id: int, now: datetime) -> bool:
    """Forget one of today's memories. Older ones are refused, so this can't reach past today."""
    row = db.one("SELECT created_at FROM memories WHERE id=?", (memory_id,))
    if row is None or float(row["created_at"]) < _start_of_day(now):
        return False
    return bool(store.forget(memory_id))


def register_learned_tools(registry: Any, db: Any, clock: Any) -> None:
    from ..skills.registry import Tool, obj_schema

    async def learned(a: dict[str, Any], c: Any) -> Any:
        out = learned_today(db, clock.now())
        return {"items": [{k: i[k] for k in ("id", "kind", "content")} for i in out["items"]],
                "note": "Say what you learned today in a sentence or two. The user can undo any of them on Us."}

    registry.register(Tool("learned_today", "What Basil saved about the user today (facts, preferences, rules). Use "
                                            "for \"what did you learn today?\".", obj_schema(), learned,
                           category="memory"))
