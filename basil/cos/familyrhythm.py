"""Family rhythm (BACKLOG §23): Sam, Pat and Nia at a glance, private to the user.

For each of them, from what the user has told Basil (the People records), never invented:
* their important dates: the birthday plus any date in the user's own notes about them ("anniversary June 14",
  "graduation 5/16"), each with when it comes round next;
* the last real conversation: the day of the latest "talked" note and what it was about, in the user's words;
* an easy next touch, only when his notes give one: a date inside two weeks (with a gift idea he already
  mentioned, or that there isn't one yet), or a follow-up on what they last talked about. With nothing to go on
  it says nothing; there is no generic "give your mom a call".

Read-only and plain code, on demand (no proactive nudges: the People module's own rhythm setting does those),
and only in the user's own conversations: an automated run or a skill gets nothing.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from .people import FAMILY_RELATIONS, next_birthday, parse_birthday

SOON_DAYS = 14
_DATE = re.compile(r"(?P<label>[A-Za-z][A-Za-z' ]{1,40}[A-Za-z])(?:\s+(?:is|on|falls on)|\s*[:\-—])?\s+(?P<date>\b(?:jan(?:uary)?|"
                   r"feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|"
                   r"nov(?:ember)?|dec(?:ember)?)\.?\s+\d{1,2}(?:st|nd|rd|th)?|\d{1,2}/\d{1,2})\b", re.I)
# "8/10" is only a date beside a word that makes it one ("graduation 5/16", never "rated it 8/10")
_DATE_WORD = re.compile(r"\b(birthday|bday|born|anniversary|graduat\w*|wedding|married|party|recital|due|date|"
                        r"trip|visit\w*|surgery|appointment|on)\b", re.I)


def note_dates(text: str) -> list[tuple[str, str]]:
    """Dates in one of the user's notes: [(label, MM-DD)], e.g. "our anniversary is June 14" → ("our anniversary", "06-14")."""
    out = []
    for m in _DATE.finditer(text or ""):
        if "/" in m.group("date") and not _DATE_WORD.search(text[max(0, m.start() - 20):m.start("date")]):
            continue
        try:
            mmdd = parse_birthday(re.sub(r"(st|nd|rd|th)$", "", m.group("date").strip(), flags=re.I))
        except ValueError:
            continue
        label = re.sub(r"^(?:and|but|so|her|his|their)\s+", "", " ".join(m.group("label").split()), flags=re.I)
        label = re.sub(r"\s+(?:is|on|falls on|was)$", "", label, flags=re.I)
        out.append((label[:40], mmdd))
    return out


def _md(d: date) -> str:
    return f"{d.strftime('%b')} {d.day}"


def person_rhythm(card: dict[str, Any], last_text: str, today: date) -> dict[str, Any]:
    dates = []
    if card.get("birthday"):
        nxt = next_birthday(card["birthday"], today)
        if nxt:
            dates.append({"label": "birthday", "on": nxt.isoformat(), "in_days": (nxt - today).days})
    for jot in card.get("jots") or []:
        for label, mmdd in note_dates(jot.get("text", "")):
            nxt = next_birthday(mmdd, today)
            if nxt:
                dates.append({"label": label, "on": nxt.isoformat(), "in_days": (nxt - today).days})
    dates.sort(key=lambda d: d["in_days"])
    gifts = [g["text"] for g in card.get("gifts") or []]

    touch = ""
    soon = next((d for d in dates if d["in_days"] <= SOON_DAYS), None)
    if soon:
        when = "today" if soon["in_days"] == 0 else f"{_md(date.fromisoformat(soon['on']))}, in {soon['in_days']} " \
                                                    f"day{'s' if soon['in_days'] != 1 else ''}"
        touch = f"{soon['label'].capitalize()} {when}: " + (f"you mentioned {gifts[0]}" if gifts
                                                             else "no gift idea saved yet")
    elif last_text:
        touch = f"Ask how it went: {last_text}"

    parts = []
    if card.get("last_talked"):
        d = card["days_since_talked"]
        ago = "today" if d == 0 else "yesterday" if d == 1 else f"{d} days ago"
        parts.append(f"last talked {ago}" + (f" ({last_text})" if last_text else ""))
    else:
        parts.append("no conversation logged yet")
    if dates:
        first = dates[0]
        parts.append(f"{first['label']} {_md(date.fromisoformat(first['on']))}")
    line = f"{card['name']}: " + "; ".join(parts) + "." + (f" Next: {touch}." if touch else "")
    return {"name": card["name"], "relation": card.get("relation", ""), "dates": dates,
            "last_talked": card.get("last_talked", ""), "last_about": last_text,
            "days_since_talked": card.get("days_since_talked"), "gift_ideas": gifts, "next_touch": touch,
            "line": line}


class FamilyRhythm:
    def __init__(self, people: Any) -> None:
        self.people = people

    def _last_text(self, person_id: int) -> str:
        row = self.people.db.one("SELECT text FROM person_notes WHERE person_id=? AND kind='talked' "
                                 "ORDER BY day DESC, id DESC LIMIT 1", (person_id,))
        return " ".join(str((row or {}).get("text") or "").split())[:120]

    def view(self) -> dict[str, Any]:
        today = self.people.clock.now().date()
        cards = [c for c in self.people.list() if str(c.get("relation") or "").lower() in FAMILY_RELATIONS]
        rows = [person_rhythm(c, self._last_text(int(c["id"])), today) for c in cards]
        return {"family": rows, "line": " ".join(r["line"] for r in rows)}


def register_family_rhythm_tools(registry: Any, rhythm: FamilyRhythm) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    async def family_rhythm(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "") not in PERSON_SOURCES:
            return {"error": "family rhythm is private to the user's own conversations"}
        return rhythm.view()

    registry.register(Tool(
        "family_rhythm", "Sam, Pat and Nia at a glance: their next important dates (birthdays and dates in "
                         "the user's notes), the last real conversation and what it was about, and an easy next touch "
                         "only when his notes give one. Read-only; private to the user.",
        obj_schema({}), family_rhythm, category="memory", timeout_s=10))
