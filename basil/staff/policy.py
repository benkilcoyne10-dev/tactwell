"""What Basil's staff may touch, decided here and nowhere else.

Three tiers:

* READS: Basil's read-only tools, web search and fetch, the user's approved skills, and notes in the
  workspace. Staff use them freely.
* ASKS: small changes to Basil's own lists (a task, a promise to track, a reminder, a deadline, a
  mind-map item, a curiosity question, a Gmail draft that sends nothing). Each one waits for Basil's
  OK, never the user's: The user's rule is that the staff answer to Basil.
* Everything else is out of reach: sending anything as the user, the house, the PC, money, the user's memories,
  rules and settings, logging the user's own data, other staff and skills. Staff put those in their report
  as a recommendation; Basil takes it from there with his own gates, which are unchanged (the user's yes
  where it's needed today, and never an unlock, an open or a disarm on an automated say-so).

A tool added to Basil later is out of reach until it is listed here on purpose.
"""
from __future__ import annotations

from typing import Any

from ..cos._extra import extra

SERVER_TOOLS: dict[str, dict[str, str]] = {
    "web_search": {"type": "web_search_20260209", "name": "web_search"},
    "web_fetch": {"type": "web_fetch_20260209", "name": "web_fetch"},
}

READS = frozenset({
    # briefing and day
    "how_is_my_day", "unopened_newsletters", "what_did_i_miss", "heads_up", "conflict_radar", "local_weather",
    "rewind_day", "bedtime_target",
    # chief-of-staff records
    "clients", "va_hub",
    "coursework_due", "coursework_plan", "awaiting_replies", "follow_up_drafts",
    "chain_status", "cold_outreach", "find_decisions", "fresh_start_list", "github_scout_report", "inbox_actions",
    "list_open_loops", "list_tasks", "check_home_occupation", "business_compliance", "key_dates",
    "list_place_reminders", "list_reminders", "mindmap_view",
    # mail and calendar (reading only)
    "calendar_events", "email_summary", "move_in_utilities", "packages", "tax_documents",
    # health and training
    "gym_sessions", "habit_list", "health_summary", "lift_history", "lift_next", "pain_patterns", "training_today",
    # the house, looking only
    "get_house_state", "list_devices", "house_facts", "home_maintenance",
    # people and memory, looking only
    "anniversaries", "gift_timing", "list_memories", "list_routines", "people_list", "person_get", "recall",
    "search_conversations", "learned_today", "lessons_learned",
    # this PC, looking only
    "system_status", "security_sweep",
    # the scorecard
    "kpi_scorecard",
    # the workspace: staff keep their deliverables here
    "list_files", "read_file", "search_files", "write_note", "append_to_file",
}) | extra("policy.reads", frozenset())

ASKS = frozenset({
    "add_task", "update_task", "add_open_loop", "make_it_smaller", "set_reminder", "key_date_add",
    "mindmap_add", "mindmap_update", "mindmap_link", "curiosity_ask", "draft_email",
})


# health and people records: a run that can read them gets no web search or fetch, so none of it can end up in a
# search query nobody sees
PRIVATE_READS = frozenset({
    "health_summary", "pain_patterns", "health_long_term", "health_patterns", "lift_history", "lift_next", "gym_sessions",
    "training_today", "how_is_my_day", "people_list", "person_get", "anniversaries", "gift_timing",
})


def skill_uses(tool: Any) -> list[str]:
    """The tools a self-written skill declared in uses_tools (kept on its Tool by the skill manager)."""
    return [str(u) for u in (getattr(tool, "meta", None) or {}).get("uses_tools", [])]


def _plain_read(name: str, registry: Any) -> bool:
    tool = registry.get(name)
    return tool is not None and tool.origin == "builtin" and name in READS


def reaches(names: Any, registry: Any) -> set[str]:
    """The tool names a toolbelt reaches, a skill's own uses_tools included (for the PRIVATE_READS rule)."""
    out: set[str] = set()
    for name in names:
        out.add(name)
        tool = registry.get(name)
        if tool is not None and tool.origin == "skill":
            out.update(skill_uses(tool))
    return out


def tier(name: str, registry: Any) -> str | None:
    """'read', 'ask' or None (out of reach) for one tool name."""
    if name in SERVER_TOOLS:
        return "read"
    tool = registry.get(name)
    if tool is None:
        return None
    if tool.origin == "skill":
        # an approved skill: code the user read and approved, run in its sandbox. Its own tool calls skip the staff
        # tiers (they go straight to the registry), so a skill is a read only when everything it may call is one
        return "read" if all(_plain_read(u, registry) for u in skill_uses(tool)) else None
    if tool.origin != "builtin":
        return None  # MCP tools (Home Assistant and the like) stay with Basil
    if name in READS:
        return "read"
    if name in ASKS:
        return "ask"
    return None


def allowed(registry: Any) -> dict[str, list[str]]:
    """Every tool a new hire could be given right now, by tier (for Basil when he hires)."""
    names = sorted(set(registry.names()) | set(SERVER_TOOLS))
    out: dict[str, list[str]] = {"read": [], "ask": []}
    for name in names:
        t = tier(name, registry)
        if t:
            out[t].append(name)
    return out
