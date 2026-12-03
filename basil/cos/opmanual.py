"""The user's operating manual (BACKLOG §23): a living page on how the user works best, in two kinds of lines.

* What the user said, in his own words, filed under five sections: energy ("I'm sharpest before noon"), when he's stuck
  ("a walk gets me unstuck"), what drains him ("back-to-back calls"), what helps ("music on for admin work") and
  his rules ("no meetings before 9"). Only the user's own conversation adds or removes a line, never a background turn,
  and Basil never writes one for him.
* What Basil sees in the data, marked as observed: the hours he actually finishes work (the best focus window's
  last 60 days of done steps and focus blocks), and how many focus blocks he finished and their usual length.
  With too little history it says so instead of guessing.

``lines()`` is the short form the planners read (the week plan, the pre-mortem); ``hours()`` is what the best focus
window reads: the hours his energy lines prefer and his work rules keep clear. The HUD page (Basil → How I work,
GET/POST /api/opmanual) shows and edits it. Nothing leaves the PC.
"""
from __future__ import annotations

import json
import re
import time
import uuid
from datetime import datetime, timedelta
from typing import Any

from ..memory.learning import mentions

KEY = "opmanual.entries"
SECTIONS = {"energy": "Energy", "stuck": "When I'm stuck", "drains": "What drains me", "helps": "What helps",
            "rules": "My rules"}
MAX_ENTRIES = 80
MIN_FOCUS_WEIGHT = 5.0  # finished steps plus focus hours before the hours mean anything


def _hour(h: int) -> str:
    return f"{(h % 12) or 12} {'AM' if h < 12 else 'PM'}"


def best_hours(weights: dict[int, float]) -> str | None:
    """The two-to-three-hour stretch with the most finished work, e.g. '9 AM–12 PM'."""
    if sum(weights.values()) < MIN_FOCUS_WEIGHT:
        return None
    best = max(range(5, 22), key=lambda h: (weights.get(h, 0) + weights.get(h + 1, 0) + weights.get(h + 2, 0), -h))
    return f"{_hour(best)}–{_hour(best + 3)}"


_AT = r"(noon|midnight|\d{1,2})(?::\d{2})?\s*(a\.?m\.?|p\.?m\.?)?"
_PARTS = {"morning": range(6, 12), "afternoon": range(12, 17), "evening": range(17, 22), "night": range(19, 23)}
# a rule about meetings or calls is the calendar's business, not a reason to move a focus block
_FOCUS_RULE = re.compile(r"\b(no|don'?t|never|nothing)\b(?!.*\b(meetings?|calls?|zoom)\b)", re.I)


def _to_hour(word: str, mer: str | None, after: bool) -> int | None:
    """'noon' → 12, '9' + 'pm' → 21. Without AM/PM: 'after 9' means the evening (21), 'before 9' the morning (9),
    and 1–4 are always the afternoon."""
    w = word.lower()
    if w == "noon":
        return 12
    if w == "midnight":
        return 24
    h = int(w)
    if not 0 <= h <= 24:
        return None
    m = (mer or "").lower().replace(".", "")
    if m == "pm" and h < 12:
        return h + 12
    if m == "am":
        return 0 if h == 12 else h
    if 1 <= h <= 4 or (after and 5 <= h <= 11):
        return h + 12
    return h


def time_hints(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Plain-code reading of the time in the user's lines. Energy lines ("I'm sharpest before noon", "best in the
    mornings") give hours to prefer; rule lines that limit work ("no work after 9 PM", "nothing before 8") give hours
    to keep clear. Rules about meetings or calls are left out. Only what he wrote counts, and each hint keeps his
    words so the planner can quote them."""
    prefer: set[int] = set()
    avoid: set[int] = set()
    used: list[str] = []
    for e in entries:
        text = str(e.get("text", ""))
        low = text.lower()
        sec = e.get("section")
        if sec not in ("energy", "rules"):
            continue
        hours: set[int] = set()
        for kind, word, mer in re.findall(r"\b(before|after|until|till|from)\s+" + _AT, low):
            h = _to_hour(word, mer, kind in ("after", "from"))
            if h is None:
                continue
            hours |= set(range(5, h)) if kind in ("before", "until", "till") else set(range(h, 23))
        if not hours:
            for part, rng in _PARTS.items():
                if re.search(rf"\b{part}s?\b", low):
                    hours |= set(rng)
        if not hours:
            continue
        if sec == "energy" and not re.search(r"\b(not|never|worst|slow|tired|foggy|dead)\b", low):
            prefer |= hours
            used.append(text)
        elif sec == "rules" and _FOCUS_RULE.search(low):
            avoid |= hours
            used.append(text)
    return {"prefer": sorted(prefer - avoid), "avoid": sorted(avoid), "from": used}


class OperatingManual:
    def __init__(self, db: Any, clock: Any, focuswindow: Any = None) -> None:
        self.db, self.clock, self.focuswindow = db, clock, focuswindow

    def entries(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(KEY, "[]") or "[]")
        except ValueError:
            return []
        return [e for e in data if isinstance(e, dict)] if isinstance(data, list) else []

    def add(self, section: str, text: str) -> dict[str, Any]:
        section = (section or "").strip().lower()
        if section not in SECTIONS:
            raise ValueError(f"section is one of: {', '.join(SECTIONS)}")
        text = " ".join(str(text or "").split())[:240]
        if len(text) < 3:
            raise ValueError("say it in a few words")
        rows = self.entries()
        if any(e["section"] == section and e["text"].lower() == text.lower() for e in rows):
            return next(e for e in rows if e["section"] == section and e["text"].lower() == text.lower())
        entry = {"id": uuid.uuid4().hex[:8], "section": section, "text": text,
                 "day": self.clock.now().date().isoformat(), "at": time.time()}
        self.db.set_setting(KEY, json.dumps((rows + [entry])[-MAX_ENTRIES:]))
        return entry

    def remove(self, entry_id: str = "", words: str = "") -> dict[str, Any] | None:
        rows = self.entries()
        hit = next((e for e in rows if entry_id and e["id"] == entry_id), None)
        if hit is None and words.strip():
            w = words.lower().strip()
            # whole words: "run" is not in "morning", so it never takes an unrelated line out
            hit = next((e for e in reversed(rows) if mentions(w, e["text"])), None)
        if hit is None:
            return None
        self.db.set_setting(KEY, json.dumps([e for e in rows if e["id"] != hit["id"]]))
        return hit

    def observed(self, now: datetime | None = None) -> list[dict[str, str]]:
        now = now or self.clock.now()
        out: list[dict[str, str]] = []
        if self.focuswindow is not None:
            try:
                hours = best_hours(self.focuswindow.weights(now))
            except Exception:  # noqa: BLE001 - the manual never fails on one source
                hours = None
            out.append({"section": "energy", "text": f"Gets the most done {hours} (last 60 days of finished steps and "
                                                     f"focus blocks)." if hours else
                        "Not enough finished work on record yet to say which hours are his best."})
        try:
            blocks = [b for b in json.loads(self.db.get_setting("focus.log", "[]") or "[]")
                      if datetime.fromisoformat(b["end"]).replace(tzinfo=None) >= (now - timedelta(days=30)).replace(tzinfo=None)
                      and b.get("minutes", 0) >= 10]
        except (ValueError, KeyError, TypeError):
            blocks = []
        if blocks:
            mins = sorted(int(b["minutes"]) for b in blocks)
            out.append({"section": "helps", "text": f"{len(blocks)} focus block{'s' if len(blocks) != 1 else ''} in "
                                                    f"the last 30 days, usually {mins[len(mins) // 2]} minutes."})
        return out

    def page(self) -> dict[str, Any]:
        rows = self.entries()
        obs = self.observed()
        sections = []
        for key, title in SECTIONS.items():
            sections.append({"key": key, "title": title,
                             "said": [e for e in rows if e["section"] == key],
                             "observed": [o["text"] for o in obs if o["section"] == key]})
        return {"sections": sections, "count": len(rows),
                "summary": (f"{len(rows)} line{'s' if len(rows) != 1 else ''} in the user's words" if rows else
                            "Nothing in the user's words yet") + f", {len(obs)} observed."}

    def hours(self) -> dict[str, Any]:
        """The hours the user's own words point at, for the focus window (see time_hints)."""
        return time_hints(self.entries())

    def lines(self) -> list[str]:
        """The short form for planners: The user's words first, then what the data shows."""
        out = [f"{SECTIONS[e['section']]}: {e['text']}" for e in self.entries()]
        out += [f"Observed ({SECTIONS[o['section']].lower()}): {o['text']}" for o in self.observed()]
        return out


def register_opmanual_tools(registry: Any, manual: OperatingManual) -> None:
    from ..skills.registry import Tool, obj_schema

    def _person(c: Any) -> bool:
        from ..security import PERSON_SOURCES

        return getattr(c, "source", "") in PERSON_SOURCES

    async def operating_manual(a: dict[str, Any], c: Any) -> Any:
        action = (a.get("action") or "show").lower()
        if action == "show":
            return {**manual.page(), "note": "The user's lines are his own words; observed lines are from his data."}
        if not _person(c):
            return {"error": "only the user's own conversation changes his operating manual"}
        try:
            if action == "add":
                return {"saved": manual.add(a.get("section", ""), a.get("text", ""))}
            if action == "remove":
                gone = manual.remove(a.get("id", ""), a.get("text", ""))
                return {"removed": gone} if gone else {"error": "no line like that in the manual"}
        except ValueError as exc:
            return {"error": str(exc)}
        return {"error": "action is show, add or remove"}

    registry.register(Tool(
        "operating_manual", "the user's operating manual: how he works best. show: his lines (his own words) by section "
                            "plus what the data shows. add: save a line the user just told you about how he works (section: "
                            "energy, stuck, drains, helps or rules; text in his words). remove: drop a line by id or "
                            "words. Only add what the user says about himself, never your own guess.",
        obj_schema({"action": {"type": "string", "enum": ["show", "add", "remove"]},
                    "section": {"type": "string", "enum": list(SECTIONS)}, "text": {"type": "string", "maxLength": 240},
                    "id": {"type": "string"}}), operating_manual, category="cos", timeout_s=10))
