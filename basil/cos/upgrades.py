"""Basil suggests his own upgrades.

Once a week (on the first briefing of each ISO week) Basil reads the last seven days of the user's own conversations
and looks for what no feature handles well:
  * repeated questions: the same ask (by word overlap) three or more times on two or more days, which the brain
    answered each time with a tool (the instant fast paths never reach this log, so a repeat here wants one);
  * tool errors: a tool that failed three or more times;
  * "I can't": replies where Basil said he couldn't do what the user asked, twice or more for the same kind of ask;
  * by hand: The user saying he did something himself ("I had to", "manually", "by hand").
The strongest three become "[BUILD]" items at the end of BACKLOG.md, unstarred and tagged "(suggested by Basil)",
each with its evidence. ``roadmap.pick_next`` builds a suggested item only once the user stars it.
Plain code, no model call. Test sessions ("zz-test"), demo and the briefing's own session never count.
"""
from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from ..atomic import write_text
from .diagnostics import NOT_PEOPLE

log = logging.getLogger(__name__)

WEEK_KEY = "upgrades.week"
TAG = "(suggested by Basil)"
MAX_ITEMS = 3
_SKIP_SESSIONS = ("zz-test", "demo", "fixture", "staff", "selfcheck", *NOT_PEOPLE)  # machine prompts aren't the user
_STOP = frozenset("""a an the is are was were be to of and or in on at for with my me i you your it that this what
whats what's how do does did can could would will please basil hey ok okay tell show give about any some there
""".split())
_SMALL_TALK = frozenset("""good morning afternoon evening night hi hello thanks thank yo sup hey morning gm gn
how's going doing are you up bye later see cool nice great awesome yes no yeah nope sure""".split())
_CANT = re.compile(r"\b(i can'?t|i cannot|i'?m not able to|i don'?t have (?:a way|access|any way)|isn'?t something i "
                   r"can|i'?m unable to|no way for me to)\b", re.I)
# a failed turn whose reply says it was a sign-in or an unlinked device: the user's step, not a bug in the tool
_NOT_A_BUG = re.compile(r"sign[- ]?in\b[^.]{0,40}\bexpired|signed (?:me )?out|reconnect google|"
                        r"(?:aren'?t|isn'?t|not) linked", re.I)
_BY_HAND = re.compile(r"\b(i had to|i ended up|manually|by hand|i did it myself|did that myself|i'?ll just do it)\b",
                      re.I)


def _words(text: str) -> frozenset[str]:
    t = re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", str(text or "").lower())
    return frozenset(w for w in re.findall(r"[a-z0-9']+", t) if w not in _STOP and len(w) > 1)


def _similar(a: frozenset[str], b: frozenset[str]) -> bool:
    if not a or not b:
        return False
    return len(a & b) / len(a | b) >= 0.6


def _cluster(rows: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    groups: list[tuple[frozenset[str], list[dict[str, Any]]]] = []
    for r in rows:
        w = _words(r["content"])
        if len(w) < 2 or w <= _SMALL_TALK:  # "good morning" is a greeting, not a feature request
            continue
        for key, members in groups:
            if _similar(key, w):
                members.append(r)
                break
        else:
            groups.append((w, [r]))
    return [m for _, m in groups]


def _looked_up(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The asks whose answer used a tool. A story or an explanation uses none, so no fast path could answer it,
    and "About '…': …" is a reply to one card, which never comes round again."""
    waiting: dict[str, dict[str, Any]] = {}
    out = []
    for r in rows:
        if r["role"] == "user":
            waiting[r["session"]] = r
        elif r["role"] == "assistant" and (ask := waiting.pop(r["session"], None)):
            try:
                used = json.loads(r.get("meta") or "{}").get("tools")
            except json.JSONDecodeError:
                continue
            if used and not str(ask["content"]).startswith("About '"):
                out.append(ask)
    return out


def _days(rows: list[dict[str, Any]]) -> int:
    return len({datetime.fromtimestamp(float(r["ts"])).date() for r in rows})


def _quote(text: str, n: int = 70) -> str:
    t = " ".join(str(text).split()).replace('"', "'").replace("*", "")
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


class UpgradeScout:
    def __init__(self, db: Any, clock: Any, backlog: Path | None) -> None:
        self.db, self.clock, self.backlog = db, clock, Path(backlog) if backlog else None

    def _episodes(self, days: int = 7) -> list[dict[str, Any]]:
        since = self.clock.now().timestamp() - days * 86400
        rows = self.db.query("SELECT ts, session, role, content, meta FROM episodes WHERE ts >= ? ORDER BY ts", (since,))
        return [r for r in rows if not str(r["session"]).lower().startswith(_SKIP_SESSIONS)]

    def findings(self, days: int = 7) -> list[dict[str, Any]]:
        rows = self._episodes(days)
        user = [r for r in rows if r["role"] == "user"]
        out: list[dict[str, Any]] = []
        for group in _cluster(_looked_up(rows)):
            if len(group) >= 3 and _days(group) >= 2:
                ask = _quote(group[-1]["content"])
                out.append({"kind": "repeat", "weight": len(group), "name": f"An instant answer for \"{ask}\"",
                            "what": f"the user asked this {len(group)} times on {_days(group)} days this week and each "
                                    "time it took a full model turn; a fast path (or a card) would answer it at once",
                            "evidence": f"asked {len(group)}× on {_days(group)} days, latest: \"{ask}\""})
        failed: dict[str, int] = defaultdict(int)
        for r in rows:
            if r["role"] != "assistant" or _NOT_A_BUG.search(str(r["content"]).replace("\u2019", "'")):
                continue
            try:
                meta = json.loads(r.get("meta") or "{}")
            except json.JSONDecodeError:
                continue
            for name in meta.get("failed") or []:
                failed[str(name)] += 1
        for name, n in failed.items():
            if n >= 3:
                out.append({"kind": "tool_error", "weight": n, "name": f"Fix the {name} tool",
                            "what": f"the {name} tool failed {n} times this week; find why (the errors are in the "
                                    "log) and make it reliable or say plainly what it needs",
                            "evidence": f"{name} failed {n}× in 7 days"})
        cant: list[dict[str, Any]] = []
        last_user: dict[str, dict[str, Any]] = {}
        for r in rows:
            if r["role"] == "user":
                last_user[r["session"]] = r
            elif r["role"] == "assistant" and _CANT.search(str(r["content"])) and r["session"] in last_user:
                cant.append(last_user[r["session"]])
        for group in _cluster(cant):
            if len(group) >= 2:
                ask = _quote(group[-1]["content"])
                out.append({"kind": "cant", "weight": len(group) + 1, "name": f"Learn to handle \"{ask}\"",
                            "what": f"Basil told the user he couldn't do this {len(group)} times this week",
                            "evidence": f"\"I can't\" {len(group)}×, latest ask: \"{ask}\""})
        by_hand = [r for r in user if _BY_HAND.search(str(r["content"]))]
        for group in _cluster(by_hand) if len(by_hand) >= 2 else []:
            if len(group) >= 2:
                said = _quote(group[-1]["content"])
                out.append({"kind": "by_hand", "weight": len(group), "name": f"Take over \"{said}\"",
                            "what": f"the user did this by hand {len(group)} times this week",
                            "evidence": f"by hand {len(group)}×, latest: \"{said}\""})
        out.sort(key=lambda f: -f["weight"])
        return out

    def _existing(self) -> str:
        if self.backlog is None or not self.backlog.is_file():
            return ""
        return self.backlog.read_text(encoding="utf-8")

    def item_line(self, f: dict[str, Any]) -> str:
        return (f"- [ ] [BUILD] **{f['name']}**: {f['what']}. Evidence: {f['evidence']}. {TAG} {{M, NOW}}")

    def suggest(self, days: int = 7) -> list[str]:
        """Append up to three new suggestions to the end of BACKLOG.md. Returns the lines added."""
        existing = self._existing()
        if self.backlog is None or not existing:
            return []
        lines = []
        for f in self.findings(days):
            if f"**{f['name']}**" in existing:
                continue  # suggested before (open, done or dropped): never twice
            lines.append(self.item_line(f))
            if len(lines) == MAX_ITEMS:
                break
        if lines:
            text = existing if existing.endswith("\n") else existing + "\n"
            write_text(self.backlog, text + "\n".join(lines) + "\n")
        return lines

    async def weekly(self) -> list[str]:
        """Once per ISO week."""
        year, week, _ = self.clock.now().isocalendar()
        key = f"{year}-W{week:02d}"
        if self.db.get_setting(WEEK_KEY, "") == key:
            return []
        self.db.set_setting(WEEK_KEY, key)
        try:
            return self.suggest()
        except Exception:  # noqa: BLE001
            log.exception("weekly upgrade suggestions failed")
            return []


def is_suggested(item: dict[str, Any]) -> bool:
    return TAG.lower() in str(item.get("desc") or "").lower()

