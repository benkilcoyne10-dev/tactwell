"""A new install shows nothing from the life Basil was first built around (a school-board campaign, a coaching
business, a move, a licence, veterans' benefits, classes).

``seed_fresh_store`` marks a brand-new store. A marked store gets those features hidden: no routes, tools, instant
answers, heads-ups, starter staff or seed content. A store without the mark (every install that already has data)
is not touched. ``BASIL_SAMPLE_DATA=1`` shows everything, as the tests do.
"""
from __future__ import annotations

from typing import Any

MARK = "store.generic"
FLAG = "owner"  # listed as "off" on a new install; the HUD hides its cards on it

# switches that are off, and not listed, on a new install
SWITCHES_OFF = ("23-agenda-radar", "23-board-record-tracker", "23-campaign-war-room", "23-client-progress-reports",
                "23-forum-and-debate-prep", "23-lead-pipeline", "23-network-map-for-the-missions",
                "23-offer-builder", "23-strength-targets", "23-va-mission")

ROUTES = ("/api/board-digests", "/api/candidacy", "/api/capabilities", "/api/chains", "/api/clerk", "/api/client",
          "/api/client-report", "/api/crm", "/api/forumprep", "/api/gym", "/api/house/walkthrough", "/api/fresh-start/home-occupation", "/api/installplan", "/api/launch",
          "/api/leading", "/api/movein", "/api/network", "/api/offer", "/api/pipeline", "/api/programradar",
          "/api/records", "/api/roadmap", "/api/supporters", "/api/trials", "/api/unblock", "/api/va", "/api/voter-talks",
          "/api/warroom")

TOOLS = (
    "surround", "thermostat_check",
    "agenda_radar", "anniversaries", "family_rhythm", "mission_news", "training_post_draft", "board_digest", "board_digests", "board_record", "business_compliance",
    "business_compliance_set", "campaign_money", "campaign_war_room", "candidacy_form", "candidacy_kit",
    "capability_map", "chain_status", "chain_step_done", "check_home_occupation", "clerk_answer", "clerk_questions",
    "client_add", "client_checkins", "client_report", "client_update", "clients", "coaching_math", "coaching_offer",
    "coaching_trials", "coursework_due", "coursework_mark", "coursework_open", "coursework_plan", "endorsements",
    "end_gym_session", "evolution_log", "forum_critique", "forum_questions", "green_setup_next", "gym_sessions", "job_radar",
    "lacrosse_change", "lacrosse_season", "launch_list", "lead_capture", "lead_pipeline", "leading_indicators",
    "log_campaign_money", "log_leading_indicator", "mission_network", "move_in_utilities", "note_gym_session",
    "offer_update", "program_radar", "referral_asked", "signature_sheet", "signature_sprint", "start_gym_session",
    "strength_targets", "supporter_add", "supporter_update", "supporters", "term_checklist", "term_save",
    "testimonial_save", "testimonials", "va_add", "va_hub", "va_update", "vboc_brief", "voter_issues",
    "voter_talk_add", "voter_talk_update",
)

# BasilApp attributes whose spoken answers and heads-ups stay quiet
QUIET = ("campaignmoney", "capmap", "chains", "clientcheckins", "evolution", "forumprep", "leading", "network",
         "season", "sigsprint", "surround", "terms", "testimonials", "walkthrough",
         "warroom")
_SPEAKS = ("answer", "instant", "heads_up")

# tool descriptions give examples from the first owner's life; a new install reads neutral ones
REWORD: tuple[tuple[str, str], ...] = (
    ("calendar, coursework and deadlines", "calendar and deadlines"),
    ("'The Edifier' or 'the speaker' means wherever his Edifier is connected",
     "'The speaker' means wherever the Bluetooth speaker is connected"),
    ("DUMMY", "this PC"),
    ("the user's Pixel", "the user's phone"),
    ("EMEET", "desk speaker"),
    ("Edifier", "speaker"),
    ('training and clients, the school board campaign, or some mischief from the troublemaker',
     'training'),
    ('gym sessions, ',
     ''),
    ("brief me on MSBC', 'what's the story with the school board run?'",
     "brief me on the garden project'"),
    (' offer (coaching offer one-pager), flyer (campaign flyer copy), onboarding (client onboarding packet) or talking_points',
     ' offer, flyer, onboarding or talking_points'),
    ('Fresh Start checklist for the move to your town and launching Acme Coaching',
     'Fresh Start checklist'),
    ('did I do in the gym today',
     'did I lift today'),
    ('on the Green',
     'on the setup list'),
    ('50 signatures by Sunday',
     '10 pages by Sunday'),
    ("Maple Ave's recurring",
     "The home's recurring"),
    ("The user's Maple Ave house manual",
     "The user's house manual"),
    ('for coaching clients ("how do I usually onboard a client?", "what\'s next for this client?", with each open client\'s next step) and elsewhere, like filing papers',
     'like filing papers'),
    ('school board filing, election dates, ',
     ''),
    ('habits, signatures, clients, coursework, promises, the move and launch list)',
     'habits, promises)'),
    ("Cayenne's spice",
     'dares'),
    ("lesson from the move: booking the truck early worked, packing the kitchen last didn't",
     "lesson from the repaint: taping first worked, painting at night didn't"),
    ("what did I learn last time I moved?', 'any lessons for collecting signatures?",
     'what did I learn last time I painted?'),
    ('a person, client, mission',
     'a person, mission'),
    ("what's connected to the school board run?",
     "what's connected to the garden project?"),
    ('(where coaching clients or voters gather)',
     ''),
    ('go with the ZWA-2',
     'go with the blue one'),
    ('a job and the class it fits around',
     'two plans that share a weekend'),
    ('how\'s the campaign been going?" or "what have I decided about coaching?',
     'how\'s the garden been going?" or "what have I decided about it?'),
    ('(school-board, coaching, maple-ave, strength)',
     ''),
    ('(the school board seat, Acme Coaching, Maple Ave as home base, strength, and any he adds)',
     '(any he adds)'),
    ('coursework (homework, classes), ',
     ''),
    ('no homework talk until Sunday',
     'no chore talk until Sunday'),
    ('with sauna/cold/ruck tags',
     'with activity tags'),
    ('rucks, sauna, cold',
     'activity tags'),
    ('(Sam, his mom Pat, his sister Nia, friends)',
     '(family and friends)'),
    ('Nia wants a Stanley tumbler',
     'Alex wants a travel mug'),
    ('closing papers, insurance',
     'insurance'),
    ('moved the training block to 4 PM',
     'moved the reading block to 4 PM'),
    ('the clerk call ran long',
     'the last meeting ran long'),
    ('tell Cayenne to tone it down',
     'tell them to keep it short'),
    ('"Greenheck 2nd shift" vs "YMCA plus coaching"',
     '"night shift" vs "day job"'),
    ('(campaign, coaching, home, training, work, family, sleep)',
     '(missions, home, training, work, family, sleep)'),
    ('show me the connections for Nia',
     'show me the connections for Alex'),
)

STARTER_STAFF_SKIPPED = ("Cayenne", "Ginger", "Saffron")
STARTER_SKILLS_SKIPPED = ("lift_trend", "va_combined_rating")


# the hardware the first owner bought: a new install gets the same checklist without the shopping list
SETUP_DROPPED = ("day1_zigbee", "day1_zwave", "day1_wiz", "day1_garage")
SETUP_HOW = {
    "ha_url": "Open Home Assistant at http://homeassistant.local:8123 and finish its onboarding. If it lives at "
              "a different address, set HA_URL in .env.",
    "ha_reach": "Check Home Assistant is on the same network and the token is right.",
    "devices": "Add your devices in Home Assistant.",
    "day1_companion": "Install the Home Assistant app on your phone and sign in; that gives presence and lets "
                      "Home Assistant notify the phone.",
    "cameras": "Set RTSP_CAMERAS=name=rtsp://user:password@camera-address in .env and pip install "
               "opencv-python, or run Frigate.",
}


def setup_steps(steps: list[dict[str, str]]) -> list[dict[str, str]]:
    return [{**s, "how": SETUP_HOW[s["id"]]} if s["id"] in SETUP_HOW and s.get("how") else s
            for s in steps if s["id"] not in SETUP_DROPPED]


def is_generic(db: Any, settings: Any) -> bool:
    return not settings.sample_data and db.get_setting(MARK, "") == "1"


def hidden_route(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in ROUTES)


def strip(app: Any) -> None:
    """Take the hidden features off a freshly built BasilApp: their tools, instant answers and heads-ups."""
    for name in TOOLS:
        app.registry.unregister(name)
    app.kpis.skip = ("signatures", "clients")
    app.waiting.suggestions = ()
    app.privacy.skip = ("recovery",)
    app.pain.offer_buttons = False
    app.keep.skip = ("clients", "papers", "supporters", "voter_talks")
    for tool in app.registry.list():
        for old, new in REWORD:
            tool.description = tool.description.replace(old, new)
    quiet = [obj for obj in (getattr(app, a, None) for a in QUIET) if obj is not None]
    ids = {id(o) for o in quiet}
    for extras in (app.instant.extras, app.headsup.extras):
        extras[:] = [f for f in extras if id(getattr(f, "__self__", None)) not in ids]
    for obj in quiet:  # the ones the app calls by name (and lambdas that look them up later)
        for method in _SPEAKS:
            if hasattr(obj, method):
                quieted = _nothing(method)
                setattr(obj, method, _async(quieted) if _is_async(getattr(obj, method)) else quieted)


def _is_async(fn: Any) -> bool:
    import inspect

    return inspect.iscoroutinefunction(fn)


def _async(quieted: Any) -> Any:
    async def call(*_a: Any, **_k: Any) -> Any:
        return quieted()

    return call


def _nothing(method: str) -> Any:
    empty: Any = [] if method == "heads_up" else None
    return lambda *_a, **_k: empty
