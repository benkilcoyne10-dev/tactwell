"""'Stop telling me about X': The user mutes a kind of proactive line (or one recurring heads-up) in his own words.

A mute is the opposite of a snooze: it holds until the user undoes it. Each one is also kept as a rule in his
words ("Don't tell me about the weather"), so the model sees it and Us lists it with an undo.

A mute can also be time-boxed ("until Sunday": ``until``, after which it lifts on its own along with its
rule) and strict ("don't mention it anywhere": ``strict``). A strict mute also keeps the topic out of the
briefing, every unasked notice, the planning views, the scorecard and the staff's reports.

Stored in the settings table as a JSON list under ``headsup.muted``:
    [{"id": "kind:weather", "type": "kind", "kinds": ["weather", "route_weather"], "label": "weather",
      "rule_id": 12, "at": "2026-11-27T04:10"}]
    [{"id": "key:plan:jf", "type": "key", "family": "plan:jf", "label": "Due tomorrow: JF letter", ...}]
    [{"id": "kind:coursework", ..., "until": "2026-11-29T08:00-06:00", "strict": true}]
"""
from __future__ import annotations

from ..localpack import L

import json
import re
from datetime import datetime
from typing import Any

from ..nagfilter import split_sentences

SETTING = "headsup.muted"

# topic -> (the heads-up kinds it covers, words the user might use for it)
TOPICS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "weather": (("weather", "route_weather"),
                ("weather", "forecast", "snow", "cold", "wind", "ice", "icy", "freeze", "rain", "storm")),
    "flights": (("flight",), ("flight", "flights", "airport")),
    "events starting soon": (("event",), ("meeting", "meetings", "event", "events", "starting soon")),
    "recovery and training": (("health", "training"),
                              ("recovery", "readiness", "body battery", "training", "workout", "workouts")),
    "plan steps": (("plan",), ("plan", "move-in", "movein", "fresh start")),
    "deadlines": (("deadline", "keydate"), ("deadline", "deadlines", "countdown", "key date", "key dates")),
    "birthdays": (("birthday",), ("birthday", "birthdays")),
    "staying in touch": (("touch", "rhythm"), ("stay in touch", "staying in touch", "call mom", "check in with")),
    "packages and mail": (("package", "packages", "arriving", "mail"),
                          ("package", "packages", "delivery", "deliveries", "shipping", "shipment", "mail")),
    "coursework": (("course",), ("course", "coursework", "homework", "class", "assignment", "assignments")),
    "house jobs": (("home", "house"), ("maintenance", "house job", "house jobs", "furnace", "filter")),
    "calendar clashes": (("conflict",), ("conflict", "conflicts", "clash", "clashes", "overlap")),
    "check-ins": (("checkin",), ("check-in", "check-ins", "checkin", "gone quiet")),
    "evening look-ahead": (("evening",), ("evening", "look-ahead", "lookahead", "rundown", "tomorrow preview")),
    "mission status": (("mission",), ("mission status", "status flip", "status flips", "went behind", "at risk")),
}


def topic_for(words: str) -> str | None:
    """The topic the user's words name ('the snow alerts' -> 'weather'), longest phrase wins; None if unclear."""
    low = " " + re.sub(r"[^a-z0-9' -]+", " ", (words or "").lower()) + " "
    best, length = None, 0
    for topic, (_kinds, phrases) in TOPICS.items():
        for p in phrases:
            if re.search(rf"(?<![a-z]){re.escape(p)}(?![a-z])", low) and len(p) > length:
                best, length = topic, len(p)
    return best


def load(db: Any) -> list[dict[str, Any]]:
    try:
        data = json.loads(db.get_setting(SETTING, "[]") or "[]")
    except json.JSONDecodeError:
        return []
    return [m for m in data if isinstance(m, dict) and m.get("id")] if isinstance(data, list) else []


def save(db: Any, mutes: list[dict[str, Any]]) -> None:
    db.set_setting(SETTING, json.dumps(mutes))


def muted_kinds(mutes: list[dict[str, Any]]) -> set[str]:
    return {k for m in mutes if m.get("type") == "kind" for k in m.get("kinds") or []}


def muted_families(mutes: list[dict[str, Any]]) -> set[str]:
    return {str(m["family"]) for m in mutes if m.get("type") == "key" and m.get("family")}


def rule_words(label: str, kind_mute: bool, until: datetime | None = None, anywhere: bool = False) -> str:
    if not kind_mute:
        return f"Don't tell me about \"{label}\" again"
    words = SPOKEN.get(label, label)
    # "anywhere" includes not saying it's being left out ("there are two deadlines I'm not mentioning" still mentions)
    text = f"Don't mention {words} anywhere, not even that it's there," if anywhere else f"Don't tell me about {words}"
    if until is not None:
        text += f" until {until:%A}, {until:%b} {until.day}, {until:%I:%M %p}".replace(" 0", " ")
        text += " (unless I bring it up)"
    return text


# ---------------------------------------------------------------------- time-boxed and strict mutes
SPOKEN = {"coursework": "coursework or homework (classes, assignments, quizzes, exams)"}

# words that mark a sentence as being about a topic, for a strict mute (a plain mute only drops its heads-up kinds)
HUSH_WORDS: dict[str, tuple[str, ...]] = {
    "coursework": (r"home ?work", r"course ?work", r"assignments?", r"quiz(?:zes)?", r"exams?", r"midterms?",
                   r"essays?", r"discussion posts?", r"brightspace", r"d2l", r"syllabus", r"lectures?", r"courses?",
                   r"classes", L(r"acme college"), r"study(?:ing)? for"),
    # "behind" kept reaching the welcome-home line and the brief after the user muted mission status
    "mission status": (r"behind", r"at risk", r"on track", r"mission status", r"status flips?"),
    "plan steps": (r"plan", r"fresh start", r"next step", r"move-?in"),
}
COURSE_CODE = re.compile(r"\b[A-Z]{3,4} ?\d{4}\b")  # "ENGL 1711"


def _until(m: dict[str, Any]) -> datetime | None:
    try:
        return datetime.fromisoformat(str(m["until"])) if m.get("until") else None
    except (TypeError, ValueError):
        return None


def expired(m: dict[str, Any], now: datetime) -> bool:
    until = _until(m)
    if until is None:
        return False
    if until.tzinfo is None:
        until = until.replace(tzinfo=now.tzinfo)
    return now >= until


def strict(mutes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [m for m in mutes if m.get("strict") and m.get("type") == "kind"]


def covers(mutes: list[dict[str, Any]], topic: str) -> bool:
    return any(m.get("label") == topic for m in strict(mutes))


def _patterns(m: dict[str, Any]) -> list[re.Pattern[str]]:
    topic = str(m.get("label") or "")
    words = HUSH_WORDS.get(topic) or tuple(re.escape(p) for p in TOPICS.get(topic, ((), ()))[1])
    out = [re.compile(rf"(?<![a-z]){w}(?![a-z])", re.I) for w in words]
    if topic == "coursework":
        out.append(COURSE_CODE)
    return out


def hush(text: str, mutes: list[dict[str, Any]]) -> str:
    """``text`` without the sentences about a strictly muted topic ("no homework talk until Sunday")."""
    pats = [p for m in strict(mutes) for p in _patterns(m)]
    if not text or not pats or not any(p.search(text) for p in pats):
        return text
    return " ".join(s for s in split_sentences(text) if not any(p.search(s) for p in pats)).strip()


def mentions(text: str, mutes: list[dict[str, Any]]) -> bool:
    """Does ``text`` touch a topic, or the one heads-up, the user said to stop telling them about? For unasked lines that
    don't come through the heads-up row (the welcome-home readout), where a plain mute must reach too."""
    if not text or not mutes:
        return False
    if any(p.search(text) for m in mutes if m.get("type") == "kind" for p in _patterns(m)):
        return True
    low = text.lower()
    return any(str(m["label"]).lower() in low for m in mutes if m.get("type") == "key" and m.get("label"))


def describe(m: dict[str, Any]) -> str:
    """'coursework or homework (...) until Sunday, Nov 29, 8:00 AM' for a staff brief or a status line."""
    words = SPOKEN.get(str(m.get("label")), str(m.get("label")))
    until = _until(m)
    return f"{words} until {until:%A}, {until:%b} {until.day}, {until:%I:%M %p}".replace(" 0", " ") if until else words
