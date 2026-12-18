"""'Basil, show me the plan': the HUD that asked switches to that page, by voice or chat, with no model call.

The answer travels as a ``hud.navigate`` event carrying the asking device's client id, so only that screen
moves (the phone in your hand, not the wall tablet). Pages are the HUD's own tab and section names.
"""
from __future__ import annotations

import re

# words -> (HUD tab or section alias, what Basil says)
PAGES: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"\b(plan|fresh start|my steps|move[- ]in plan)\b"), "Fresh start", "Here's the plan."),
    (re.compile(r"\b(floor ?plan|the house|my house|home)\b"), "Home", "Here's the house."),
    (re.compile(r"\b(upkeep|maintenance)\b"), "Upkeep", "Here's the upkeep list."),
    (re.compile(r"\b(house facts|facts)\b"), "Facts", "Here are the house facts."),
    (re.compile(r"\b(inbox|email|emails|mail)\b"), "Inbox", "Here's your inbox."),
    (re.compile(r"\b(open loops|loops|tasks)\b"), "Tasks", "Here are your tasks."),
    (re.compile(r"\b(roadmap|backlog|what you built|upgrades)\b"), "Roadmap", "Here's the roadmap."),
    (re.compile(r"\b(missions?|mission control)\b"), "Missions", "Here are your missions."),
    (re.compile(r"\b(health|sleep|recovery|readiness|vitals)\b"), "Health", "Here's your health."),
    (re.compile(r"\b(gym|training|lifts?)\b"), "Gym", "Here's the gym."),
    (re.compile(r"\b(mind ?map|the map|my map)\b"), "Mind map", "Here's the map."),
    (re.compile(r"\b(memory|memories|what you('ve)? noticed|what you know)\b"), "Memory", "Here's what I remember."),
    (re.compile(r"\b(activity|notifications|what you said)\b"), "Activity", "Here's the activity."),
    (re.compile(r"\b(systems|diagnostics|services)\b"), "Systems", "Here are my systems."),
    (re.compile(r"\b(rewind|yesterday|last week)\b"), "Rewind", "Here's the rewind."),
    (re.compile(r"\b(us|how you'?re (feeling|doing)|your mood)\b"), "Us", "Here's how I'm doing."),
    (re.compile(r"\b(briefing)\b"), "Briefing", "Here's the briefing."),
    (re.compile(r"\b(cameras?|vision)\b"), "Vision", "Here are the cameras."),
    (re.compile(r"\b(connections|integrations)\b"), "Connections", "Here are the connections."),
    (re.compile(r"\b(today|day|flights?|trip|travel)\b"), "Today", "Here's today."),
]
_ASK = re.compile(r"^(?:can you |could you |please )?(?:show me|pull up|open|bring up|go to|take me to|switch to)\s+"
                  r"(?:the |my |your )?(?P<what>.+?)(?: page| tab| screen| view)?(?: please)?$")


def show_request(text: str) -> tuple[str, str] | None:
    """(page, reply) for 'show me X', or None when it isn't one or X isn't a page."""
    t = re.sub(r"\s+", " ", re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", text.strip().lower())).rstrip("?.! ")
    m = _ASK.match(t)
    if not m:
        return None
    what = m.group("what")
    if len(what.split()) > 5:
        return None  # "show me how to fold a fitted sheet" is a question, not a page
    for pattern, page, reply in PAGES:
        if pattern.search(what):
            return page, reply
    return None
