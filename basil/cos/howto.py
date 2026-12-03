"""How the user does things: the steps he repeats, written down from what he finished.

For coaching, a step is a finished task that names a client. With the name swapped for "{client}", the same step finished for
two or more clients is part of how he does it; the order is the order he usually finished them in. For a client
who has some of those steps, the first missing one is "what came next last time". Only finished tasks and CRM
names are read, nothing is guessed, and it's said only when the user asks, or offered as one first step when he adds a
client. Outside coaching, ``routines`` finds the task that usually follows another. Plain code, no model call.
"""
from __future__ import annotations

import re
from typing import Any

MIN_CLIENTS = 2  # one client is a single case, not a way of doing things
CLOSED = ("alumni", "lost")
NEXT_DAYS = 3  # "then" means soon after


def _patterns(names: list[str]) -> dict[str, list[re.Pattern[str]]]:
    """Per client: the full name (any case), then the first name when no other client has it (capitalized only,
    so a client called Will doesn't match the word "will")."""
    firsts = [n.split()[0].lower() for n in names if n.split()]
    out: dict[str, list[re.Pattern[str]]] = {}
    for name in names:
        parts = name.split()
        if not parts:
            continue
        pats = [re.compile(rf"(?<!\w){re.escape(name)}(?!\w)", re.I)]
        if len(parts) > 1 and len(parts[0]) > 1 and firsts.count(parts[0].lower()) == 1:
            first = parts[0][0].upper() + parts[0][1:]
            pats.append(re.compile(rf"(?<!\w){re.escape(first)}(?!\w)"))
        out[name] = pats
    return out


def procedure(titles: list[str], clients: list[dict[str, Any]]) -> dict[str, Any]:
    """``titles``: finished task titles, oldest first. ``clients``: CRM rows with name and stage."""
    pats = _patterns([str(c.get("name") or "") for c in clients])
    done: dict[str, list[str]] = {}  # client -> step keys in the order he finished them
    words: dict[str, str] = {}       # step key -> the first wording seen
    for title in titles:
        hits = []
        for name, options in pats.items():
            for pat in options:
                text, n = pat.subn("{client}", title)
                if n:
                    hits.append((name, text))
                    break
        if len(hits) != 1:  # no client, or two in one task: not a per-client step
            continue
        name, text = hits[0]
        text = " ".join(text.split()).rstrip(".!")
        key = text.lower()
        words.setdefault(key, text)
        if key not in done.setdefault(name, []):
            done[name].append(key)
    count: dict[str, int] = {}
    place: dict[str, float] = {}
    for keys in done.values():
        shared = [k for k in keys if sum(k in other for other in done.values()) >= MIN_CLIENTS]
        for i, k in enumerate(shared):
            count[k] = count.get(k, 0) + 1
            place[k] = place.get(k, 0.0) + i / max(1, len(shared) - 1)
    order = sorted(count, key=lambda k: (place[k] / count[k], -count[k], k))
    steps = [{"step": words[k], "clients": count[k]} for k in order]
    stage = {str(c.get("name")): str(c.get("stage") or "") for c in clients}
    next_up = []
    for name, keys in done.items():
        missing = [k for k in order if k not in keys]
        if stage.get(name) not in CLOSED and missing and len(missing) < len(order):
            next_up.append({"client": name, "next": words[missing[0]].replace("{client}", name),
                            "done": len(order) - len(missing), "of": len(order)})
    if steps:
        say = "For a client you usually: " + "; ".join(s["step"].replace("{client}", "them") for s in steps[:6]) + "."
    else:
        say = ("Nothing repeats yet: a step shows up once you've finished the same task, with the client's name in "
               "it, for two clients.")
    return {"steps": steps, "next": next_up, "say": say}


def _key(title: str) -> str:
    """A task's wording without its numbers and months, so "File the 2026 report" and next year's are one step."""
    text = re.sub(r"\d+|\b(jan|feb|mar|apr|june?|july?|aug|sep|sept|oct|nov|dec)\b|"
                  r"\b(january|february|march|april|august|september|october|november|december)\b", " ", title.lower())
    return " ".join(re.sub(r"[^\w\s]", " ", text).split())


def routines(rows: list[dict[str, Any]], clients: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Outside coaching (filing papers and the like): "after A, then B", when B was the very next task finished
    within ``NEXT_DAYS`` of A on two or more occasions. ``rows``: finished tasks (title, done_at), oldest first."""
    pats = [p for options in _patterns([str(c.get("name") or "") for c in clients]).values() for p in options]
    mine = [(r["title"], float(r["done_at"] or 0)) for r in rows if not any(p.search(r["title"]) for p in pats)]
    seen: dict[tuple[str, str], list[Any]] = {}
    for (a, at), (b, bt) in zip(mine, mine[1:]):
        pair = (_key(a), _key(b))
        if all(pair) and pair[0] != pair[1] and bt - at <= NEXT_DAYS * 86400:
            hit = seen.setdefault(pair, [0, a, b])
            hit[0], hit[1], hit[2] = hit[0] + 1, a, b  # the latest wording
    found = [{"after": a, "then": b, "times": n} for n, a, b in seen.values() if n >= MIN_CLIENTS]
    return sorted(found, key=lambda r: -r["times"])


def first_step(db: Any, name: str) -> str | None:
    """What the user usually does first for a client, worded for ``name``; None until a step has repeated."""
    titles = [r["title"] for r in db.query("SELECT title FROM tasks WHERE state = 'done' ORDER BY done_at, id")]
    steps = procedure(titles, db.query("SELECT name, stage FROM clients"))["steps"]
    return steps[0]["step"].replace("{client}", name) if steps else None


def register_howto_tools(registry: Any, db: Any) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    async def how(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "") not in PERSON_SOURCES:
            return {"error": "client steps are read only for the user's own question"}
        rows = db.query("SELECT title, done_at FROM tasks WHERE state = 'done' ORDER BY done_at, id")
        clients = db.query("SELECT name, stage FROM clients")
        out = procedure([r["title"] for r in rows], clients)
        other = routines(rows, clients)
        if other:
            line = "Outside coaching: " + "; ".join(f"after “{r['after']}” you usually do “{r['then']}”"
                                                    for r in other[:3]) + "."
            out["say"] = f"{out['say']} {line}" if out["steps"] else line
        return {**out, "routines": other, "note": "From the user's own finished tasks and CRM. Private: never mention a "
                "client to anyone but the user. Offer the next step, don't add tasks unless he asks."}

    registry.register(Tool(
        "how_you_do_things", "The steps the user repeats, learned from tasks he finished: for coaching clients (\"how do I "
        "usually onboard a client?\", \"what's next for this client?\", with each open client's next step) and "
        "elsewhere, like filing papers (\"what do I usually do after filing?\").",
        obj_schema({}, []), how, category="cos"))
