"""Pick up where you left off: starting focus on something brings back where the user stopped last time.

When the user starts a focus block with a label ("focus on the LLC"), Basil gathers, from his own records only:

* the last focus block on the same thing (when, how long, and what the user said got done);
* decisions saved about it (the decision log);
* open loops that mention it;
* the next open plan step that matches, with its first action;
* the last thing the user himself said about it in chat or voice.

Matching is plain word overlap (no model call), so it's instant and the same every time. The result is one
short line, carried on the focus status so the HUD shows it under the focus chip, plus the parts for the model.
Nothing found means nothing said.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any

from .decisions import _words

log = logging.getLogger(__name__)

OWNER = "(session='console' OR session LIKE 'voice%')"
FOCUS_CMD = re.compile(r"\b(focus|heads down|block)\b", re.I)
LOOKBACK_DAYS = 60
_GENERIC = {"work", "working", "stuff", "things", "focus", "minutes", "hour", "hours", "time", "now", "today",
            "some", "more", "get", "do", "done", "start", "let", "let's", "lets", "me", "you"}


def _key(text: str) -> set[str]:
    return {w for w in _words(text) if w not in _GENERIC}


def _short(text: str, n: int = 90) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


class Resume:
    def __init__(self, db: Any, clock: Any, decisions: Any = None, loops: Any = None, fresh: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.decisions = decisions
        self.loops = loops
        self.fresh = fresh

    def _last_block(self, want: set[str], before: datetime) -> dict[str, Any] | None:
        try:
            rows = json.loads(self.db.get_setting("focus.log", "[]") or "[]")
        except json.JSONDecodeError:
            return None
        for r in reversed(rows if isinstance(rows, list) else []):
            try:
                end = datetime.fromisoformat(r["end"])
            except (KeyError, ValueError, TypeError):
                continue
            if end <= before and want & _key(r.get("label", "")):
                return r
        return None

    def _decisions(self, want: set[str], topic: str) -> list[dict[str, Any]]:
        if self.decisions is None:
            return []
        try:
            rows = self.decisions.search(topic, 3)
        except Exception:  # noqa: BLE001
            return []
        return [r for r in rows if want & _key(f"{r.get('what', '')} {r.get('why', '')} {r.get('topic', '')}")]

    def _loops(self, want: set[str]) -> list[dict[str, Any]]:
        if self.loops is None:
            return []
        try:
            rows = self.loops.list()
        except Exception:  # noqa: BLE001
            return []
        return [r for r in rows if want & _key(f"{r.get('what', '')} {r.get('who', '')}")][:3]

    def _plan_step(self, want: set[str]) -> dict[str, Any] | None:
        if self.fresh is None or not getattr(self.fresh, "available", False):
            return None
        try:
            items = self.fresh.open_items()
        except Exception:  # noqa: BLE001
            return None
        scored = [(len(want & _key(f"{i.get('title', '')} {i.get('key', '')} {i.get('phase', '')}")), n, i)
                  for n, i in enumerate(items)]
        scored = [s for s in scored if s[0]]
        if not scored:
            return None
        scored.sort(key=lambda s: (-s[0], s[1]))
        return scored[0][2]

    def _last_said(self, want: set[str], before: datetime) -> dict[str, Any] | None:
        lo = (before - timedelta(days=LOOKBACK_DAYS)).timestamp()
        hi = (before - timedelta(minutes=2)).timestamp()  # not the "focus on X" he just said
        try:
            rows = self.db.query(f"SELECT ts, content FROM episodes WHERE role='user' AND {OWNER} AND ts>=? AND ts<? "
                                 "ORDER BY ts DESC LIMIT 400", (lo, hi))
        except Exception:  # noqa: BLE001
            return None
        for r in rows:
            text = str(r.get("content") or "")
            if want & _key(text) and not (FOCUS_CMD.search(text) and len(text) < 60):
                return {"ts": float(r["ts"]), "text": _short(text, 120)}
        return None

    def for_topic(self, topic: str) -> dict[str, Any]:
        topic = " ".join(str(topic or "").split())
        want = _key(topic)
        if not want:
            return {"topic": topic, "line": ""}
        now = self.clock.now()
        tz = now.tzinfo
        block = self._last_block(want, now)
        decisions = self._decisions(want, topic)
        loops = self._loops(want)
        step = self._plan_step(want)
        said = self._last_said(want, now)

        def day(dt: datetime) -> str:
            delta = (now.date() - dt.date()).days
            return "today" if delta == 0 else "yesterday" if delta == 1 else f"{dt:%a %b} {dt.day}" if delta > 6 \
                else f"{dt:%A}"

        parts: list[str] = []
        if block:
            end = datetime.fromisoformat(block["end"])
            end = end.astimezone(tz) if end.tzinfo and tz else end
            got = f": {_short(block['done'], 80)}" if block.get("done") else ""
            parts.append(f"Last time ({day(end)}, {block.get('minutes', 0)} min){got}")
        elif said:
            when = datetime.fromtimestamp(said["ts"], tz=tz)
            parts.append(f"Last you said ({day(when)}): “{said['text']}”")
        if decisions:
            parts.append("Decided: " + "; ".join(_short(d["what"], 70) for d in decisions[:2]))
        if loops:
            parts.append("Open: " + "; ".join(_short(lp["what"], 60) for lp in loops[:2]))
        if step:
            first = step.get("first_action") or ""
            parts.append(f"Next step: {_short(step['title'], 60)}"
                         + (f" ({_short(first, 70).rstrip('.')})" if first else ""))
        line = ". ".join(p.rstrip(".") for p in parts) + ("." if parts else "")
        return {"topic": topic, "line": line, "last_block": block, "decisions": decisions, "loops": loops,
                "plan_step": {k: step.get(k) for k in ("key", "title", "first_action")} if step else None,
                "last_said": said}
