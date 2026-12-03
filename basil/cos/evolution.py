"""Basil's evolution log (BACKLOG §23): how Basil changed night by night, before and after.

Basil → Roadmap already lists what each night shipped. This adds the before-and-after: for every night, what Basil
was at the start of it and at the end (the size of his test suite, how many distinct things the user can ask for, how
many upgrades have shipped in all) and the new asks that night taught him. All from Basil's own record of what
shipped (CHANGELOG_AUTO.md), so it never claims a change that isn't logged. Plain code, read-only, cached until the
changelog changes. A night runs from 9 PM to 9 PM the next day, labelled by its evening (the Roadmap's rule).
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Iterable

from .capmap import HEAD, TRY, _say_key

START_HOUR = 21  # the overnight builder starts at 9 PM
TESTS = re.compile(r"^- Tests:\D*?(?P<n>\d{1,3}(?:,\d{3})+|\d{2,6}) passed", re.M)


def entries(text: str) -> list[dict[str, Any]]:
    """Every logged entry, oldest first: when, id, name, result, its test count and its Try phrase."""
    out: list[dict[str, Any]] = []
    for block in re.split(r"\n(?=### )", text or ""):
        lines = block.strip().splitlines()
        m = HEAD.match(lines[0]) if lines else None
        if not m:
            continue
        try:
            at = datetime.strptime(lines[0][4:20], "%Y-%m-%d %H:%M")
        except ValueError:
            continue
        t = TESTS.search(block)
        say = next((x["say"].strip() for x in (TRY.match(ln) for ln in lines[1:]) if x), "")
        out.append({"at": at, "id": m["id"], "name": m["name"].split(":")[0].strip(), "result": m["status"],
                    "tests": int(t["n"].replace(",", "")) if t else 0, "say": say})
    return sorted(out, key=lambda e: e["at"])


def evening_of(at: datetime) -> str:
    return (at if at.hour >= START_HOUR else at - timedelta(days=1)).date().isoformat()


def build(rows: list[dict[str, Any]], nightly: Iterable[str] = ()) -> list[dict[str, Any]]:
    """Night by night, oldest first, each with its before and after."""
    nightly = set(nightly)
    nights: dict[str, list[dict[str, Any]]] = {}
    for e in rows:
        nights.setdefault(evening_of(e["at"]), []).append(e)
    asks: set[str] = set()
    shipped_ids: set[str] = set()
    tests = 0
    out = []
    for night in sorted(nights):
        before = {"tests": tests, "asks": len(asks), "upgrades": len(shipped_ids)}
        new_asks: list[str] = []
        shipped: list[str] = []
        for e in nights[night]:
            if e["tests"]:
                tests = e["tests"]  # the latest full-suite count that night is where it ended
            if e["result"] == "failed" or e["id"] in nightly:
                continue
            key = _say_key(e["say"]) if e["say"] else ""
            if key and key not in asks:
                asks.add(key)
                new_asks.append(e["say"])
            if e["result"] == "shipped" and e["id"] not in shipped_ids:
                shipped_ids.add(e["id"])
                shipped.append(e["name"])
        day = datetime.fromisoformat(night)
        out.append({"night": night, "label": f"{day:%a %b} {day.day}", "before": before,
                    "after": {"tests": tests, "asks": len(asks), "upgrades": len(shipped_ids)},
                    "shipped": shipped, "new_asks": new_asks})
    return out


def _n(x: int) -> str:
    return f"{x:,}"


class Evolution:
    def __init__(self, changelog: Path, nightly_fn: Callable[[], Iterable[str]] | None = None) -> None:
        self.path = Path(changelog)
        self.nightly_fn = nightly_fn
        self._cache: tuple[float, list[dict[str, Any]]] | None = None

    def nights(self) -> list[dict[str, Any]]:
        """Oldest first."""
        try:
            mtime = self.path.stat().st_mtime
        except OSError:
            return []
        if self._cache is None or self._cache[0] != mtime:
            nightly = set(self.nightly_fn() if self.nightly_fn else ())
            text = self.path.read_text(encoding="utf-8", errors="replace")
            self._cache = (mtime, build(entries(text), nightly))
        return self._cache[1]

    def view(self, limit: int = 14) -> dict[str, Any]:
        nights = self.nights()
        recent = list(reversed(nights))[:max(1, limit)]
        return {"nights": recent, "line": self.line(nights), "first": nights[0]["night"] if nights else ""}

    @staticmethod
    def line(nights: list[dict[str, Any]]) -> str:
        """One spoken breath: where Basil started, where he is, and what the newest night added."""
        if not nights:
            return "There's no record of my changes yet."
        first, last = nights[0], nights[-1]
        start, now = first["before"], last["after"]
        span = f"In {len(nights)} night{'s' if len(nights) != 1 else ''}"
        # the first count on record, when the first night began before anything was counted
        t0 = start["tests"] or next((n["after"]["tests"] for n in nights if n["after"]["tests"]), 0)
        grew = []
        if now["tests"] and now["tests"] != t0:
            grew.append(f"from {_n(t0)} tests to {_n(now['tests'])}" if t0 else f"to {_n(now['tests'])} tests")
        grew.append(f"from {start['asks']} things you can ask me to {now['asks']}" if start["asks"]
                    else f"to {now['asks']} things you can ask me for")
        out = f"{span} I've gone {' and '.join(grew)}, with {now['upgrades']} upgrades shipped."
        night = last if last["shipped"] or last["new_asks"] or len(nights) == 1 else nights[-2]
        added = night["after"]["upgrades"] - night["before"]["upgrades"]
        out += f" {night['label']}: {added} shipped"
        if night["new_asks"]:
            out += f", and you can now say “{night['new_asks'][-1].removeprefix('Basil, ').rstrip('.')}”"
        return out + "."

    # "how have you changed?", "how have you evolved this week?", "evolution log": answered in code
    _ASK = re.compile(r"^(?:how (?:have|did) you (?:changed?|evolved?|grown|improved?)(?: (?:lately|this week|"
                      r"so far|since (?:you started|the start)|overnight))?|(?:your |basil's )?evolution(?: log)?"
                      r"|show me (?:your|the) evolution(?: log)?)\??$", re.I)

    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        if not self._ASK.match(" ".join(str(t or "").split()).strip(" ,.!")):
            return None
        return self.line(self.nights()), "evolution_log"


def register_evolution_tools(registry: Any, evo: Evolution) -> None:
    from ..skills.registry import Tool, obj_schema

    async def evolution_log(a: dict[str, Any], c: Any) -> Any:
        return evo.view(int(a.get("nights") or 14))

    registry.register(Tool(
        "evolution_log", "How Basil changed night by night: for each night, his test count, how many things the user "
                         "can ask for and upgrades shipped, before and after, plus the new asks that night. "
                         "Optional nights (default 14).",
        obj_schema({"nights": {"type": "integer"}}), evolution_log, category="info", timeout_s=10))
