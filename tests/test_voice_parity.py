"""Voice parity: every action the HUD can POST either has a spoken equivalent (a registered tool Basil can call
from a voice turn) or is listed here as screen-only with the reason. A new HUD action that is in neither list
fails the build, so nothing ships that the user can tap but cannot say."""
from __future__ import annotations

import glob
import re
from pathlib import Path

from basil.app import BasilApp
from tests.conftest import FakeAnthropic

ROOT = Path(__file__).resolve().parent.parent

# HUD route (trailing "/" = a family with an id after it) -> tool that does the same by voice.
SPOKEN = {
    "alerts/snooze": "snooze_alerts", "autonomy/ladder": "autonomy_ladder", "bluetooth/radio": "bluetooth_radio",
    "brain": "switch_brain", "braindump/save": "brain_dump", "briefing": "daily_briefing", "chat": "recall",
    "chains/": "chain_step_done", "checkin": "run_checkin", "confirmations/": "confirm_action",
    "coursework/mark": "coursework_mark", "documents/read": "search_documents",
    "feature-of-the-day/dismiss": "set_feature_budget", "focus": "focus", "focus/stop": "focus", "focus/park": "focus", "focus/window": "focus",
    "forget": "forget", "fresh-start/": "fresh_start_mark", "glossary": "glossary_define", "gym/lifts": "log_set", "gym/log": "log_workout", "gym/log/": "log_workout",
    "gym/sessions/": "note_gym_session", "habits": "habit_add", "habits/": "habit_log",
    "headsup/snooze": "snooze_heads_up", "health/export/apply": "import_health_file", "health/recovery": "health_summary",
    "house/facts/": "house_fact_set", "house/maintenance/": "home_maintenance", "house/manual": "house_manual",
    "house/thermostat-photo": "set_thermostat", "inbox/": "inbox_decide", "inbox/scan": "inbox_scan",
    "installplan/": "move_in_utilities", "keep/": "keep_answer", "kpis/target": "kpi_set_target",
    "launch": "launch_list", "launch/": "launch_list", "leading/log": "log_leading_indicator",
    "loops": "add_open_loop", "loops/": "close_open_loop", "memories": "remember", "memories/": "forget",
    "mind/questions/": "curiosity_answer", "mind/reflect": "reflect_now", "mindmap/nodes": "mindmap_add",
    "mindmap/refresh": "mindmap_refresh", "missions/": "mission_update",
    "notifications/": "snooze_alerts", "offer": "offer_update", "onething/start": "doing_now",
    "opmanual": "operating_manual", "packages/": "package_dismiss", "pc": "pc_run", "people": "person_update",
    "people/": "person_update", "people/notes/": "person_note", "protocols/": "run_protocol",
    "review/run": "weekly_review", "roadmap/star": "evolution_log", "rooms/": "set_light", "say": "speak",
    "security/sweep": "security_sweep", "shopping/remove": "shopping_list", "settings": "set_house_mode", "smaller": "make_it_smaller",
    "spotify/control": "spotify", "staff/": "staff_answer", "tasks": "add_task", "today/overwhelm": "overwhelm_mode",
    "two-minute": "two_minute_start", "two-minute/finish": "two_minute_start", "undo": "undo_last",
    "unblock": "make_it_smaller", "watches/": "watch_page", "welcome/here": "mark_home_wifi",
    "alerts/ack": "snooze_alerts", "cameras/": "analyze_camera", "scout/run": "github_scout_run",
    "sunrise-lamp": "set_light", "lightshow/": "set_light", "trials/": "coaching_trials", "pins": "put_on_wall",
    "pins/": "put_on_wall", "skills/": "create_new_skill", "since-left": "what_did_i_miss",
    "since-slept/seen": "what_did_i_miss", "house/walkthrough/save": "house_census", "persona": "how_basil_feels",
    "protocols/mine/": "run_protocol", "protocols/lockdown": "run_protocol", "newsletters/mark": "unopened_newsletters",
    "overnight/dismiss": "night_shift", "missed/seen": "what_did_i_miss", "insights/": "learned_today",
    "review/moves/": "weekly_review", "inbox/cold": "cold_outreach", "scans": "scan_extract",
    "scans/": "scan_extract", "staff/work/": "staff_follow_through", "steptimes": "chain_status",
    "simulate/": "set_house_mode", "voice/speed": "speak", "voice/interrupt": "speak",
}

# Real gaps, found by this test: a tap with no spoken equivalent yet. Move an entry to SPOKEN when its tool ships.
GAPS = {"warcouncil/blocks/": "no tool; \"war council\" walks the bets and their blocks out loud (cos/councilwalk.py)",
        "driving": "turn driving mode off by voice", "discreet": "no tool; \"you can talk now\" does it (cos/discreet.py)",
        "guest": "guest mode on/off by voice"}

# Screen-only on purpose: setup, credentials, plumbing or telemetry that has no spoken meaning.
SCREEN_ONLY = {
    "settings/voice-sample": "a sample of the voice just tapped, played on that screen only",
    "notifications/seen": "read receipts: marking seen is a tap, not a request",
    "autostart": "Windows startup toggle",
    "beside": "the hotkey window's own switch and never-read list", "beside/do": "a press in the hotkey window, on what it showed",
    "beside/hear": "the hotkey window's microphone; the words go on to chat", "brain/local/model": "local model download picker",
    "brain/local/pull": "a download of several GB: it starts only on the owner's click",
    "device": "device registration", "devices/": "device keys (a secret is shown once on screen)",
    "devices/self": "device self-registration", "errors/client": "HUD error reports",
    "local-first": "first-run check of the model on this PC: it starts on the owner's click",
    "local-first/install": "installs Ollama, a download of about 2 GB: it starts only on the owner's click",
    "packs": "first-run pack pick: tick boxes",
    "packs/sample": "first-run try-it card: a sample on made-up data, shown on the owner's click",
    "flags": "feature switches", "governor": "usage governor panel", "localeval": "model benchmark run",
    "automations": "by voice it's the automation tool, which exists only with BASIL_AUTOMATIONS=on",
    "automations/runs/": "taking back one run from its history; the last change by voice is \"undo that\"",
    "senses/": "turning noticing on or off: the card shows plainly what it keeps before the press",
    "senses/answer": "taking an offer over: the person sees the rule and its week's dry run on the card first",
    "senses/settle": "changing a rule that keeps being undone: the narrower rule is read on the card first",
    "senses/sample/take": "the demo house's sample offer, a card-only demo",
    "bill-check": "a bill and the insurer's paper are dropped, chosen or typed on the card and shown side by side",
    "docs-in": "a file is dropped or chosen on the card; there is no file in a spoken sentence",
    "docs-in/": "approving a document's draft: the four fields are read and corrected on the card first",
    "automations/": "the dry run and switching a rule on: shown on the card first",
    "push/subscribe": "browser push permission", "push/test": "browser push test",
    "push/unsubscribe": "browser push permission", "privacy/forget": "wipe: confirmed on screen",
    "selfcheck/run": "diagnostics panel", "setup/draft-entity-map": "Home Assistant setup",
    "spotify/disconnect": "account link", "spotify/login": "account link", "spotify/setup": "account link",
    "stations/heartbeat": "station telemetry", "startupcheck/run": "diagnostics panel",
    "ws-ticket": "socket auth ticket", "reveal/demo/": "demo reel",
    "ai-key": "an API key, typed on screen only", "assistant": "the assistant's name and look: setup",
    "feedback": "the install-count switch, shown with what it sends",
    "garmin": "account link", "garmin/code": "account link: a sign-in code",
    "house-setup": "Home Assistant setup", "house-setup/find": "Home Assistant setup",
    "phone/connect": "phone pairing",
    "updates": "the update-check switch", "user-name": "the user's name: setup",
}


def _hud_posts() -> set[str]:
    found: set[str] = set()
    for f in glob.glob(str(ROOT / "hud" / "src" / "**" / "*.ts*"), recursive=True):
        t = Path(f).read_text(encoding="utf-8")
        pats = (r'\bpost(?:<[^>]*>)?\(\s*[`"\']/api/([A-Za-z0-9_\-/]+)',
                r'["`\']/api/([A-Za-z0-9_\-/]+)["`\'][^;\n]{0,60}method:\s*"POST"')
        for p in pats:
            found.update(m.group(1) for m in re.finditer(p, t))
    return found


def test_every_hud_action_can_be_said_or_is_screen_only() -> None:
    posts = _hud_posts()
    assert len(posts) > 50, "the HUD scan found almost nothing: the pattern broke"
    both = (set(SPOKEN) & set(SCREEN_ONLY)) | (set(GAPS) & (set(SPOKEN) | set(SCREEN_ONLY)))
    assert not both, f"listed as spoken and screen-only: {sorted(both)}"
    missing = sorted(posts - set(SPOKEN) - set(SCREEN_ONLY) - set(GAPS))
    assert not missing, ("HUD actions with no spoken equivalent: give each a tool in SPOKEN, or list it in "
                         f"SCREEN_ONLY with a reason: {missing}")


def test_the_table_has_no_stale_routes() -> None:
    posts = _hud_posts()
    stale = sorted((set(SPOKEN) | set(SCREEN_ONLY) | set(GAPS)) - posts)
    assert not stale, f"in the parity table but no longer in the HUD: {stale}"


async def test_every_spoken_equivalent_is_a_real_tool(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        names = set(basil.registry._tools)
        private_only = {"log_leading_indicator"} if basil.leading is None else set()  # the public build has no leading
        gone = sorted({f"{r} -> {t}" for r, t in SPOKEN.items() if t not in names | private_only})
        assert not gone, f"spoken equivalents that are not registered tools: {gone}"
    finally:
        await basil.stop()
