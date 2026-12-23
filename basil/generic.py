"""A new install shows nothing from the life Basil was first built around (a coaching
business, a move, a licence, veterans' benefits, classes).

``seed_fresh_store`` marks a brand-new store. A marked store gets those features hidden: no routes, tools, instant
answers, heads-ups, starter staff or seed content. A store without the mark (every install that already has data)
is not touched. ``BASIL_SAMPLE_DATA=1`` shows everything, as the tests do.
"""
from __future__ import annotations

from typing import Any

from .cos._extra import extra

MARK = "store.generic"
FLAG = "owner"  # listed as "off" on a new install; the HUD hides its cards on it

# switches that are off, and not listed, on a new install
SWITCHES_OFF = ("23-client-progress-reports", "23-lead-pipeline", "23-network-map-for-the-missions",
                "23-offer-builder", "23-strength-targets", "23-va-mission") + extra("generic.switches", ())

ROUTES = ("/api/capabilities", "/api/chains", "/api/client",
          "/api/client-report", "/api/crm", "/api/gym", "/api/house/walkthrough", "/api/fresh-start/home-occupation", "/api/installplan", "/api/launch",
          "/api/movein", "/api/network", "/api/offer", "/api/pipeline", "/api/programradar",
          "/api/records", "/api/roadmap", "/api/trials", "/api/unblock", "/api/va") + extra("generic.routes", ())

TOOLS = (
    "surround", "thermostat_check",
    "anniversaries", "family_rhythm", "mission_news", "training_post_draft", "business_compliance",
    "business_compliance_set",
    "capability_map", "chain_status", "chain_step_done", "check_home_occupation",
    "client_add", "client_checkins", "client_report", "client_update", "clients", "coaching_math", "coaching_offer",
    "coaching_times", "coaching_trials", "content_calendar", "coursework_due", "coursework_mark", "coursework_open",
    "coursework_plan",
    "end_gym_session", "evolution_log", "green_setup_next", "gym_sessions", "job_radar",
    "launch_list", "lead_capture", "lead_pipeline",
    "mission_network", "move_in_utilities", "note_gym_session",
    "offer_update", "program_radar", "referral_asked", "start_gym_session",
    "strength_targets", "term_checklist", "term_save",
    "testimonial_save", "testimonials", "va_add", "va_hub", "va_update", "vboc_brief",
) + extra("generic.tools", ())

# BasilApp attributes whose spoken answers and heads-ups stay quiet
QUIET = ("booking", "capmap", "chains", "clientcheckins", "contentcalendar", "evolution", "jobradar", "network",
         "player_notes", "programs", "season", "surround", "terms", "testimonials", "walkthrough") + extra("generic.quiet", ())
_SPEAKS = ("answer", "instant", "heads_up")

# tool descriptions give examples from the first owner's life; a new install reads neutral ones
REWORD: tuple[tuple[str, str], ...] = (
    ("calendar, coursework and deadlines", "calendar and deadlines"),
    ("the user's Pixel", "the user's phone"),
    ('training and clients, or some mischief from the troublemaker',
     'training'),
    ('gym sessions, ',
     ''),
    ("brief me on MSBC', 'what's the story with the coaching launch?'",
     "brief me on the garden project'"),
    (' offer (coaching offer one-pager), flyer (flyer copy), onboarding (client onboarding packet) or talking_points',
     ' offer, flyer, onboarding or talking_points'),
    ('Fresh Start checklist for the move to your town and launching Acme Coaching',
     'Fresh Start checklist'),
    ('did I do in the gym today',
     'did I lift today'),
    ('on the Green',
     'on the setup list'),
    ("Maple Ave's recurring",
     "The home's recurring"),
    ("The user's Maple Ave house manual",
     "The user's house manual"),
    ('for coaching clients ("how do I usually onboard a client?", "what\'s next for this client?", with each open client\'s next step) and elsewhere, like filing papers',
     'like filing papers'),
    ('habits, clients, coursework, promises, the move and launch list)',
     'habits, promises)'),
    ("Cayenne's spice",
     'dares'),
    ("lesson from the move: booking the truck early worked, packing the kitchen last didn't",
     "lesson from the repaint: taping first worked, painting at night didn't"),
    ("what did I learn last time I moved?', 'any lessons for the repaint?",
     'what did I learn last time I painted?'),
    ('a person, client, mission',
     'a person, mission'),
    ("what's connected to the coaching launch?",
     "what's connected to the garden project?"),
    ('(where coaching clients gather)',
     ''),
    ('go with the ZWA-2',
     'go with the blue one'),
    ('a job and the class it fits around',
     'two plans that share a weekend'),
    ('how\'s coaching been going?" or "what have I decided about coaching?',
     'how\'s the garden been going?" or "what have I decided about it?'),
    ('(Acme Coaching, Maple Ave as home base, strength, and any he adds)',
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
    ('tell Cayenne to tone it down',
     'tell them to keep it short'),
    ('"Acmeco 2nd shift" vs "Gymco plus coaching"',
     '"night shift" vs "day job"'),
    ('(coaching, home, training, work, family, sleep)',
     '(missions, home, training, work, family, sleep)'),
    ('show me the connections for Nia',
     'show me the connections for Alex'),
)

STARTER_STAFF_SKIPPED = ("Cayenne", "Ginger") + extra("generic.staff_skipped", ())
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


# under a hidden prefix, but every install has them: the fitness pack's workout log and training plan
SHOWN = ("/api/gym/log", "/api/gym/plan")


def hidden_route(path: str) -> bool:
    if any(path == p or path.startswith(p + "/") for p in SHOWN):
        return False
    return any(path == p or path.startswith(p + "/") for p in ROUTES)


def strip(app: Any) -> None:
    """Take the hidden features off a freshly built BasilApp: their tools, instant answers and heads-ups."""
    for name in TOOLS:
        app.registry.unregister(name)
    app.kpis.skip = ("clients",) + extra("generic.kpi_skip", ())
    app.waiting.suggestions = ()
    app.privacy.skip = ("recovery",)
    app.pain.offer_buttons = False
    app.keep.skip = ("clients", "papers") + extra("generic.keep_skip", ())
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
