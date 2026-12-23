"""'I already did that': close a topic everywhere at once (the owner, Dec 11).

The user had their license and their car for weeks while Basil still asked about the DMV and rides to another state. The plan,
the license chain, an open loop, curiosity questions, mind-map cards and memories each kept their own copy of the
old to-do, and nothing closed them together. ``resolve_topic`` does: from a few words for the thing ("car", "DMV",
"state license") and the user's own words, it marks matching plan steps and chain steps done (a later chain step
done means the ones before it are too), closes matching open loops, skips matching curiosity questions, archives
matching map cards, retires matching memories that describe a pending state ("rides until he has a car", never
"his car is a 2019 Honda") and saves one stated memory of what he said. The topic is kept, so a new curiosity
question about it is not queued for 30 days. Only from the user's own words (the rule chains.py uses).

A topic matches a line when every real word of it is in the line ("dmv" matches "DMV visit downtown").
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, timedelta
from typing import Any

from .fresh_start import _real_words

log = logging.getLogger(__name__)

RESOLVED_KEY = "resolved.topics"
KEEP = 100
BLOCK_DAYS = 30  # a settled topic keeps new questions away this long; after that life may have moved on
# a memory is only retired when it describes a pending, not-yet state; "The user's car is a 2019 Honda" stays
PENDING = re.compile(r"\b(?:until|waiting|not yet|isn['’]?t|is not|still|will|plans? to|needs? to|expects?|before|"
                     r"relying|pending|this week|tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day|hasn['’]?t|"
                     r"haven['’]?t)\b", re.I)


def resolved_topics(db: Any) -> list[dict[str, Any]]:
    try:
        data = json.loads(db.get_setting(RESOLVED_KEY, "[]") or "[]")
    except (TypeError, ValueError):
        return []
    return [t for t in data if isinstance(t, dict) and t.get("topic")] if isinstance(data, list) else []


def is_resolved(db: Any, text: str, today: date | None = None) -> bool:
    """Is ``text`` about something the user said is already done, in the last ``BLOCK_DAYS`` days?"""
    have, since = _real_words(text), (today or date.today()) - timedelta(days=BLOCK_DAYS)
    for t in resolved_topics(db):
        try:
            if date.fromisoformat(str(t.get("at"))[:10]) < since:
                continue
        except ValueError:
            continue
        words = _real_words(t["topic"])
        if words and words <= have:
            return True
    return False


class Resolver:
    def __init__(self, db: Any, clock: Any, fresh: Any = None, chains: Any = None, loops: Any = None,
                 curiosity: Any = None, mindmap: Any = None, memory: Any = None) -> None:
        self.db, self.clock = db, clock
        self.fresh, self.chains, self.loops = fresh, chains, loops
        self.curiosity, self.mindmap, self.memory = curiosity, mindmap, memory

    async def resolve(self, topics: list[str], said: str) -> dict[str, Any]:
        sets = [w for w in (_real_words(t) for t in topics) if w]
        if not sets:
            raise ValueError("name what's done in a few words (e.g. 'car', 'DMV')")

        def hit(text: str) -> bool:
            have = _real_words(text)
            return any(w <= have for w in sets)

        out: dict[str, list[str]] = {"plan": [], "chain": [], "loops": [], "questions": [], "map": [], "memories": []}
        if self.fresh is not None and getattr(self.fresh, "available", False):
            for item in self.fresh.items():
                if item["status"] == "todo" and hit(f"{item['key']} {item['title']}"):
                    await self.fresh.mark(item["key"], "done")
                    out["plan"].append(item["title"])
        loop_patterns: list[re.Pattern[str]] = []
        if self.chains is not None:
            from .chains import CHAINS

            for chain in CHAINS:
                steps = chain["steps"]
                last = len(steps) - 1 if hit(chain["title"]) else max(
                    (n for n, st in enumerate(steps) if hit(f"{st['title']} {st.get('plan_key', '')}")), default=-1)
                for step in steps[:last + 1]:  # the DMV done means the letter and the check came first
                    if step.get("match"):
                        loop_patterns.append(re.compile(step["match"], re.I))
                    if not self.chains._done(chain["key"], step)[0]:
                        await self.chains.mark(chain["key"], step["key"], True)
                        out["chain"].append(step["title"])
        if self.loops is not None:
            for loop in self.loops.list("open"):
                words = f"{loop.get('what', '')} {loop.get('who', '')}"
                if hit(words) or any(p.search(words) for p in loop_patterns):
                    await self.loops.close(int(loop["id"]))
                    out["loops"].append(str(loop.get("what") or ""))
        if self.curiosity is not None:
            for q in self.curiosity.questions():
                if q.get("status") in ("open", "asked") and hit(str(q.get("question") or "")):
                    self.curiosity.skip(q["id"])
                    out["questions"].append(str(q["question"]))
        if self.mindmap is not None:
            for node in self.mindmap.nodes():
                if node["level"] >= 2 and node["status"] == "active" and hit(str(node["label"])):
                    await self.mindmap.archive(node["id"])
                    out["map"].append(str(node["label"]))
        today = self.clock.now().date().isoformat()
        if self.memory is not None:
            for m in self.memory.list(status="active", limit=1000):
                text = str(m["content"])
                if m["kind"] in ("fact", "note") and "resolved" not in m["tags"] and hit(text) and PENDING.search(text):
                    self.memory.set_status(m["id"], "rejected")  # retired: recall no longer offers it
                    out["memories"].append(str(m["content"])[:120])
            words = said.strip() or ", ".join(topics)
            self.memory.remember(f"Already done as of {today} (the user: \"{words[:300]}\"): {', '.join(topics)}.",
                                 kind="fact", tags=["resolved", *topics[:4]], importance=0.8, source="user",
                                 provenance="stated")
        kept = [t for t in resolved_topics(self.db) if t["topic"].lower() not in {x.lower() for x in topics}]
        kept += [{"topic": t, "said": said[:300], "at": today} for t in topics]
        self.db.set_setting(RESOLVED_KEY, json.dumps(kept[-KEEP:]))
        log.info("resolved %s: %s", topics, {k: len(v) for k, v in out.items()})
        return {"topics": topics, "closed": out,
                "note": "Closed everywhere it was open. Don't raise it again unless the user does."}


def register_resolve_tools(registry: Any, resolver: Resolver) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    async def resolve_topic(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "") not in PERSON_SOURCES:
            return {"error": "a topic is only closed from the user's own words"}
        topics = [str(t).strip() for t in a.get("topics") or [] if str(t).strip()][:6]
        try:
            return await resolver.resolve(topics, str(a.get("said") or ""))
        except ValueError as exc:
            return {"error": str(exc)}

    registry.register(Tool(
        "resolve_topic", "The user says something is already done or that they already have it (\"I have my car already\", "
        "\"the DMV is done\"), or that you keep repeating yourself about it: close it everywhere at once. Marks "
        "matching plan and chain steps done, closes matching open loops, skips matching curiosity questions, "
        "archives matching mind-map cards and retires matching not-yet memories. topics: 1-6 short names for the thing "
        "(e.g. [\"car\", \"rides to the airport\"]); said: the user's words.",
        obj_schema({"topics": {"type": "array", "items": {"type": "string", "minLength": 2}, "minItems": 1,
                               "maxItems": 6},
                    "said": {"type": "string"}}, ["topics", "said"]), resolve_topic, category="memory"))
