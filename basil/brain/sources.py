"""Where that came from: the sources behind a chat answer.

``answer_source(name, category, args)`` turns one tool call into a small, display-ready source chip
(calendar, email, a remembered fact, the house, a tool from a connected service...) or None. The engine
attaches it to ``brain.tool_end`` next to the answer card, and the HUD shows the deduped chips under the
reply; tapping one opens the HUD page where that data lives.

Only reads count as sources. Actions Basil took (adding a task, drafting an email, setting a light) are
already shown as action cards and didn't inform the answer, so they get no chip. Nothing here calls
anything: it runs on the tool name, its registry category and its arguments.
"""
from __future__ import annotations

import re
from typing import Any

from ..cos._extra import extra

# Writes and side effects: these shaped what Basil did, not what he knew.
WRITE_PREFIXES = ("add_", "create_", "update_", "archive_", "send_", "draft_", "close_", "log_", "mark_",
                  "set_", "save_", "remember", "forget", "snooze_", "dismiss", "cancel_", "remind_", "run_",
                  "start_", "stop_", "turn_", "lock", "unlock", "open_", "confirm", "approve",
                  "track_", "note_", "answer_", "delete_", "remove_", "mindmap_add", "mindmap_archive",
                  "mindmap_link", "mindmap_update", "habit_add", "habit_log", "person_note", "person_update",
                  "key_date_add", "key_date_remove", "package_dismiss", "chain_step_done", "fresh_start_mark",
                  "inbox_decide", "two_minute_start", "github_scout_run", "reflect_now", "curiosity_answer")
WRITE_SUFFIXES = ("_set", "_dismiss")

# kind -> (label, HUD icon, HUD tab that opens it)
KINDS: dict[str, tuple[str, str, str]] = {
    "calendar": ("Calendar", "calendar", "Today"),
    "email": ("Email", "send", "Tasks"),
    "packages": ("Packages", "package", "Today"),
    "weather": ("Weather", "cloud", "Today"),
    "memory": ("Memory", "memory", "Basil"),
    "people": ("People", "memory", "Basil"),
    "house": ("House", "home", "Home"),
    "health": ("Health", "health", "Health"),
    "plan": ("Plan", "walk", "Fresh start"),
    "tasks": ("Tasks", "tasks", "Tasks"),
    "dates": ("Key dates", "calendar", "Today"),
    "headsup": ("Heads-up", "bell", "Today"),
    "map": ("Mind map", "mindmap", "Mind map"),
    "files": ("Files", "memory", ""),
    "system": ("Systems", "shield", "Basil"),
    "briefing": ("Briefing", "sun", "Today"),
}

# Exact tool names first (the category alone is too coarse for these)...
BY_NAME: dict[str, str] = {
    "calendar_events": "calendar", "conflict_radar": "calendar", "coursework_due": "calendar",
    "email_summary": "email", "awaiting_replies": "email", "follow_up_drafts": "email", "handled_for_you": "email", "cold_outreach": "email",
    "inbox_actions": "email", "inbox_scan": "email", "move_in_utilities": "email", "utility_bills": "email", "search_email": "email",
    "read_email": "email", "gmail_search": "email",
    "packages": "packages",
    "local_weather": "weather",
    "recall": "memory", "list_memories": "memory", "list_routines": "memory", "search_conversations": "memory",
    "what_basil_noticed": "memory", "learned_today": "memory", "lessons_learned": "memory", "find_decisions": "memory", "list_guesses": "memory",
    "people_list": "people", "person_get": "people",
    "get_house_state": "house", "list_devices": "house", "list_pending_actions": "house", "house_facts": "house",
    "fresh_start_list": "plan", "missions": "plan", "mission_update": "plan",
    "chain_status": "plan", "launch_list": "plan", "check_home_occupation": "plan",
    "key_dates": "dates", "list_reminders": "dates", "list_place_reminders": "dates",
    "heads_up": "headsup", "rewind_day": "headsup",
    "mindmap_view": "map",
    "list_files": "files", "read_file": "files", "search_files": "files",
    "system_status": "system",
}
BY_NAME.update(extra("sources.by_name", {}))
# ...then the registry category.
BY_CATEGORY: dict[str, str] = {
    "google": "email", "memory": "memory", "house": "house", "health": "health", "tasks": "tasks",
    "reminders": "dates", "info": "headsup", "mindmap": "map", "system": "system", "briefing": "briefing",
    "cos": "plan",
}
DETAIL_KEYS = ("query", "name", "question", "topic", "q", "day", "date")


def is_write(name: str) -> bool:
    return name.startswith(WRITE_PREFIXES) or name.endswith(WRITE_SUFFIXES)


def _detail(args: Any) -> str:
    if not isinstance(args, dict):
        return ""
    for k in DETAIL_KEYS:
        v = args.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()[:60]
    return ""


def _mcp_server(name: str, description: str) -> str:
    """The connected service's name: "[Notion via MCP] ..." / "[Home Assistant MCP] ..." → "Notion"."""
    m = re.match(r"\[([^\]]+?)(?: via MCP| MCP)\b", description or "")
    if m:
        return m.group(1).strip()
    parts = name.split("_")
    return parts[1] if len(parts) > 2 and parts[0] == "mcp" else "Connected tool"


def answer_source(name: str, category: str = "", args: Any = None, origin: str = "builtin",
                  description: str = "") -> dict[str, Any] | None:
    """The source chip for one tool call, or None (writes, and tools that aren't a data source)."""
    if not name:
        return None
    if origin == "mcp" or category in ("mcp", "home_assistant"):
        if "WRITE" in (description or "")[:80]:
            return None
        server = _mcp_server(name, description)
        if category == "home_assistant":
            return {"kind": "house", "label": server[:24], "icon": "home", "tab": "Home", "detail": _detail(args)}
        return {"kind": "tool", "label": server[:24], "icon": "plug", "tab": "Connections", "detail": _detail(args)}
    if is_write(name):
        return None
    kind = BY_NAME.get(name) or BY_CATEGORY.get(category or "")
    if not kind:
        return None
    label, icon, tab = KINDS[kind]
    return {"kind": kind, "label": label, "icon": icon, "tab": tab, "detail": _detail(args)}
