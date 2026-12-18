"""Which tools ride on every Claude turn, and which wait to be found (Dec 15).

Basil registers about 300 tools, about 37,000 tokens of schemas. The owner, Dec 15: "Trim what it doesn't need, what
doesn't help me or I haven't used. But keep it if you think I should be using it."

* **Always**: sent on every Claude turn, in name order, ahead of everything else, so the cached prefix holds.
* **Dormant**: still registered, still callable. Sent with ``defer_loading: true``, which keeps them out of the
  model's context and out of the cached prefix. Claude finds one with ``search_tools``; the result's
  ``tool_reference`` blocks load it in the same turn (the API's custom tool search).

Nothing is deleted. ``DORMANT`` below is the one list, a reason per group. Any tool not in it is always on, except
self-written skills and MCP tools, which start dormant until the user uses them.

The counter learns from there (``ToolUsage``): every tool call, Claude's and the local mind's, adds to a per-tool,
per-day count in ``tool_uses``. Once a night, in the silent-learning pass, a dormant tool used ``PROMOTE_USES`` or
more times in ``PROMOTE_DAYS`` days goes always-on, and an always-on tool unused for ``DEMOTE_DAYS`` days goes dormant
(never one in ``PINNED``). One line in basil.log per change; nothing shown to the user. The set changes at most once a day.

``BASIL_CLAUDE_TOOL_TRIM=0`` sends every tool in full again.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import date, timedelta
from typing import Any

from ..localpack import L
from . import prune

log = logging.getLogger(__name__)

PROMOTE_USES, PROMOTE_DAYS, DEMOTE_DAYS = 2, 14, 45
SEARCH_K = 5
TIER_DATE = "tools.tier_date"  # the last day the always-on set was re-checked
BACKFILLED = "tools.usage_backfilled"

# group: (why it's dormant, its tools)
DORMANT: dict[str, tuple[str, tuple[str, ...]]] = {
    "coaching_business": (L("Coaching business CRM") + ", trials, offer, content and client gym sessions: never used, and "
                          "not one of the user's goals now", (
        "client_add", "client_checkins", "client_report", "client_update", "clients", "coaching_times",
        "coaching_trials", "content_calendar", "program_builder", "referral_asked", "testimonial_save",
        "testimonials", "training_post_draft", "launch_list", "coaching_offer", "lead_capture", "lead_pipeline",
        "offer_update", "coaching_math", "gym_sessions", "start_gym_session", "end_gym_session", "note_gym_session",
        "job_radar", "program_radar", "vboc_brief")),
    "lacrosse": ("lacrosse season and drills: seasonal, one use", (
        "lacrosse_change", "lacrosse_drill_change", "lacrosse_drills", "lacrosse_season")),
    "school": (L("College coursework") + " and terms: one use in three weeks", (
        "coursework_due", "coursework_mark", "coursework_plan", "coursework_open", "term_checklist", "term_save")),
    "mission_reviews": ("mission strategy and periodic reviews (war council, letters, odds, journals, KPIs): asked "
                        "for weekly at most; missions and moonshots stay on", (
        "milestone_odds", "mission_draft", "monthly_letter", "quarterly_reset", "war_council", "pre_mortem",
        "mission_network", "mission_hour_tradeoff", "mission_journal", "mission_news", "mission_teams",
        "mission_threads", "leading_indicators", "log_leading_indicator", "operating_manual", "how_you_do_things",
        "calendar_defense", "energy_map", "where_the_week_went", "what_if", "kpi_scorecard", "kpi_set_target",
        "capability_map", "reading", "call_notes", "draft_factory", "rewind_day", "life_graph", "lessons",
        "lesson_note", "lesson_delete", "weekly_review", "run_checkin", "pick_mission_for_hours")),
    "staff": ("Basil's staff management: Basil's own internals, the user doesn't run them (staff_answer stays on)", (
        "hire_employee", "let_go", "update_employee", "staff_tools", "staff_roster", "staff_reports", "assign_task",
        "staff_follow_through", "doing_now")),
    "developer": ("developer, admin and self-maintenance: costs, budgets, model grading, network map, security sweep, "
                  "scouting, the admin helper, one-off setup", (
        "claude_code_cancel", "pc_admin", "pc_admin_status", "local_quality_gate", "outbound_map", "security_sweep",
        "github_scout_run", "evolution_log", "basil_report_card", "basil_costs", "set_feature_budget",
        "switch_brain", "list_skills", "night_shift", "price_watch", "green_setup_next", "thermostat_check",
        "autonomy_ladder", "import_health_file", "mark_home_wifi", "send_bridge_questions", "speaker_room",
        "tool_usage")),
    "pc_extras": ("PC windows, keys, screen, wall display and the Bluetooth radio: pc_open, pc_run and Spotify cover "
                  "what the user asks for", (
        "pc_keys", "pc_window", "pc_windows", "look_at_screen", "put_on_wall", "bluetooth_radio")),
    "companion_bookkeeping": ("Basil's own curiosity and pattern bookkeeping: silent learning replaced the questions "
                              "(Dec 11); the answer tools stay on", (
        "curiosity_ask", "curiosity_state", "list_guesses", "what_basil_noticed", "how_basil_feels", "anniversaries",
        "set_wit", "reflect_now", "learned_today", "list_routines")),
    "money_paperwork": ("seasonal paperwork and money reads (taxes, house fund, business filings, move-in): a few "
                        "times a year", (
        "tax_insurance_notices", "tax_documents", "tax_document_expect", "house_fund", "house_fund_log",
        "business_expenses", "business_compliance", "business_compliance_set", "move_in_utilities",
        "check_home_occupation")),
    "mail_extras": ("extra mail digests: the inbox, replies owed and the briefing cover the daily need", (
        "email_promises", "follow_up_drafts", "cold_outreach", "unopened_newsletters")),
    "rare_and_duplicates": ("rare lookups and near-duplicates (house_manual covers house facts, write_note covers "
                            "appends, project files unused)", (
        "flight_status", "local_events_radar", "watch_page", "why_heads_up", "unmute_heads_up", "heads_up",
        "last_undoable", "house_facts", "house_fact_set", "family_rhythm", "gift_timing", "glossary",
        "glossary_define", "project_files", "add_to_project_file", "start_project_file", "move_file",
        "organize_folder", "append_to_file", "overwhelm_mode", "clean_slate")),
    "rare_variants": ("rare variants of tools that stay on (va_hub, set_reminder, mindmap_add and mindmap_update)", (
        "va_add", "va_update", "conditional_reminder", "mindmap_link", "mindmap_refresh")),
    "house_writes": ("lock and garage changes: locks and the garage are read-only for Basil; still reachable, gates "
                     "unchanged", ("set_lock", "set_garage")),
}
DORMANT_ORIGINS = {"skill": "self-written skills (calculators Claude does itself) until the user uses one",
                   "mcp": "MCP tools until the user uses one"}

# never demoted for disuse: the core set, the confirm-gated calls and texts, safety and read-only house tools,
# and the health-patterns tool
PINNED = frozenset({
    *prune.CORE, "list_pending_actions", "phone_call", "phone_text", "phone_texts",
    "get_house_state", "house_status", "camera_events", "analyze_camera", "what_happened_while_out", "list_devices",
    "snooze_alerts", "undo_last",
    "health_patterns", "what_stresses_me", "what_helps_me",
})

DORMANT_NAMES = {name: group for group, (_, names) in DORMANT.items() for name in names}

SEARCH_TOOL: dict[str, Any] = {
    "name": prune.SEARCH,
    "description": ("Find one of Basil's other tools when none of these fits (school, coaching, lacrosse, taxes and "
                    "house fund, mission reviews, staff, PC windows, admin, calculators and more). Say what you need "
                    "in a few words; the tools it finds can be called right away."),
    "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"],
                     "additionalProperties": False},
}


def enabled() -> bool:
    return os.environ.get("BASIL_CLAUDE_TOOL_TRIM", "1").strip().lower() not in ("0", "off", "false", "no")


def static_tier(tool: Any) -> str:
    if tool.name in DORMANT_NAMES or getattr(tool, "origin", "builtin") in DORMANT_ORIGINS:
        return "dormant"
    return "always"


def record(registry: Any, name: str) -> None:
    """Count one call (never fails a turn)."""
    usage = getattr(registry, "usage", None)
    if usage is not None:
        try:
            usage.record(name)
        except Exception:  # noqa: BLE001 - counting must never break a tool call
            log.debug("tool usage: couldn't count %s", name, exc_info=True)


def tiers(registry: Any) -> dict[str, str]:
    """Each active tool's tier right now: what the night pass learned, else the static list."""
    usage = getattr(registry, "usage", None)
    learned = usage.learned() if usage is not None else {}
    return {t.name: learned.get(t.name) or static_tier(t) for t in registry.active()}


def payload(registry: Any, eager: bool = True) -> list[dict[str, Any]]:
    """Claude's tool list: the always-on tools (name order), ``search_tools``, then the dormant ones deferred.
    Trim off, or nothing dormant: every active tool in full, as before."""
    tools = registry.api_tools(eager=eager)
    if not enabled():
        return tools
    tier = tiers(registry)
    always = [t for t in tools if tier.get(t["name"]) != "dormant"]
    dormant = [{**t, "defer_loading": True} for t in tools if tier.get(t["name"]) == "dormant"]
    if not dormant:
        return tools
    return [*always, dict(SEARCH_TOOL), *dormant]


def search(registry: Any, query: str, k: int = SEARCH_K) -> list[str]:
    """The dormant tools that best fit ``query`` (prune's BM25, cue words and embedder), best first."""
    tier = tiers(registry)
    catalog = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                 "parameters": t.input_schema}}
               for t in registry.active() if tier.get(t.name) == "dormant"]
    return [n for n, score in prune.rank(catalog, query) if score > 0][:k]


# ------------------------------------------------------------------------------------------------ the counter
SCHEMA = """
CREATE TABLE IF NOT EXISTS tool_uses(
    name TEXT NOT NULL,
    day TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(name, day)
);
CREATE TABLE IF NOT EXISTS tool_tiers(
    name TEXT PRIMARY KEY,
    first_seen TEXT NOT NULL,
    learned TEXT,            -- NULL: the static list decides; 'always' or 'dormant' once the night pass moved it
    changed TEXT
);
"""


class ToolUsage:
    """Per-tool, per-day call counts and the tiers learned from them, in Basil's database."""

    def __init__(self, db: Any, registry: Any, today: Any = None) -> None:
        self.db, self.registry = db, registry
        self._today = today or date.today
        self.db.conn.executescript(SCHEMA)
        self._learned: dict[str, str] | None = None
        self._backfill()

    def day(self) -> date:
        return self._today()

    def record(self, name: str) -> None:
        self.db.execute("INSERT INTO tool_uses(name, day, count) VALUES(?, ?, 1) "
                        "ON CONFLICT(name, day) DO UPDATE SET count = count + 1", (name, self.day().isoformat()))

    def learned(self) -> dict[str, str]:
        if self._learned is None:
            self._learned = {r["name"]: r["learned"] for r in
                             self.db.query("SELECT name, learned FROM tool_tiers WHERE learned IS NOT NULL")}
        return self._learned

    def counts(self, days: int | None = None) -> dict[str, dict[str, Any]]:
        """name -> {"uses", "last_used"} over the last ``days`` days (all of them when None)."""
        since = (self.day() - timedelta(days=days - 1)).isoformat() if days else ""
        rows = self.db.query("SELECT name, SUM(count) AS uses, MAX(day) AS last_used FROM tool_uses "
                             "WHERE day >= ? GROUP BY name", (since,))
        return {r["name"]: {"uses": int(r["uses"] or 0), "last_used": r["last_used"]} for r in rows}

    def report(self) -> dict[str, Any]:
        """Every active tool's tier, all-time uses and last use, most used first (the ``tool_usage`` tool)."""
        tier = tiers(self.registry)
        allc = self.counts()
        rows = [{"name": n, "tier": tier[n], "uses": allc.get(n, {}).get("uses", 0),
                 "last_used": allc.get(n, {}).get("last_used")} for n in tier]
        rows.sort(key=lambda r: (-r["uses"], r["name"]))
        since = self.db.one("SELECT MIN(first_seen) AS d FROM tool_tiers")
        return {"trim": enabled(), "always": sum(r["tier"] == "always" for r in rows),
                "dormant": sum(r["tier"] == "dormant" for r in rows), "counting_since": (since or {}).get("d"),
                "last_recheck": self.db.get_setting(TIER_DATE, None), "tools": rows}

    def nightly(self) -> list[str]:
        """Re-check the tiers from the counts, at most once a day. Returns the changes, one line each."""
        today = self.day()
        if self.db.get_setting(TIER_DATE, "") == today.isoformat():
            return []
        tools = self.registry.active()
        with self.db.transaction():
            for t in tools:  # a tool's disuse is counted from the first night it was seen
                self.db.execute("INSERT OR IGNORE INTO tool_tiers(name, first_seen) VALUES(?, ?)",
                                (t.name, today.isoformat()))
            seen = {r["name"]: r["first_seen"] for r in self.db.query("SELECT name, first_seen FROM tool_tiers")}
            recent = self.counts(PROMOTE_DAYS)
            lately = self.counts(DEMOTE_DAYS)
            now = tiers(self.registry)
            cutoff = (today - timedelta(days=DEMOTE_DAYS)).isoformat()
            changes = []
            for t in tools:
                if now[t.name] == "dormant" and recent.get(t.name, {}).get("uses", 0) >= PROMOTE_USES:
                    new = "always"
                    why = f"used {recent[t.name]['uses']} times in {PROMOTE_DAYS} days"
                elif (now[t.name] == "always" and t.name not in PINNED and t.name not in lately
                      and seen.get(t.name, today.isoformat()) <= cutoff):
                    new, why = "dormant", f"no use in {DEMOTE_DAYS} days"
                else:
                    continue
                self.db.execute("UPDATE tool_tiers SET learned=?, changed=? WHERE name=?",
                                (new, today.isoformat(), t.name))
                changes.append(f"tool tiers: {t.name} -> {new} ({why})")
            self.db.set_setting(TIER_DATE, today.isoformat())
        self._learned = None
        for line in changes:
            log.info(line)
        return changes

    def _backfill(self) -> None:
        """Once: seed the counts from the turns already logged (each reply's episode lists its tools)."""
        if self.db.get_setting(BACKFILLED, None) is not None:
            return
        self.db.set_setting(BACKFILLED, date.today().isoformat())
        try:
            rows = self.db.query("SELECT ts, meta FROM episodes WHERE role='assistant' AND meta LIKE '%\"tools\"%' "
                                 "AND session NOT LIKE 'zz-test%'")
        except Exception:  # noqa: BLE001 - no episodes table: nothing to seed
            return
        per: dict[tuple[str, str], int] = {}
        for r in rows:
            try:
                names = json.loads(r["meta"] or "{}").get("tools") or []
            except (TypeError, ValueError):
                continue
            day = date.fromtimestamp(float(r["ts"])).isoformat()
            for n in names:
                if isinstance(n, str):
                    per[(n, day)] = per.get((n, day), 0) + 1
        with self.db.transaction():
            for (n, day), c in per.items():
                self.db.execute("INSERT INTO tool_uses(name, day, count) VALUES(?, ?, ?) "
                                "ON CONFLICT(name, day) DO UPDATE SET count = count + excluded.count", (n, day, c))


def register_tool_usage_tool(registry: Any) -> None:
    from ..skills.registry import Tool, obj_schema

    async def handler(args: dict[str, Any], ctx: Any) -> Any:
        usage = getattr(registry, "usage", None)
        if usage is None:
            return {"error": "the usage counter isn't running"}
        out = usage.report()
        if args.get("name"):
            out["tools"] = [r for r in out["tools"] if args["name"] in r["name"]]
        elif not args.get("all"):
            out["tools"] = out["tools"][:40]
        return out

    registry.register(Tool(
        "tool_usage",
        "How often each of Basil's tools has been called (Claude and local turns), its last use, and whether it rides "
        "on every Claude turn (always) or waits for search_tools (dormant). name filters; all=true lists every tool.",
        obj_schema({"name": {"type": "string"}, "all": {"type": "boolean"}}),
        handler, category="system"))

