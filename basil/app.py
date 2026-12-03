"""BasilApp: builds every part of Basil from Settings and wires them together.

Tests build it with ``client=`` (a fake Anthropic client) and hardware overrides, so the
whole system runs with no API key, network, microphone, camera or devices.
"""
from __future__ import annotations

from . import paid

import asyncio

import json
import logging
import time
from pathlib import Path
from typing import Any

from . import generic
from .autonomy import AnomalyRules, Reactor
from .brain import Brain
from .clock import Clock
from .config import Settings
from .cos import CheckinService, Notifier, OpenLoops, TaskBoard, register_cos_tools
from .cos.scout import GitHubScout, register_scout_tools
from .db import Database
from .events import Event, EventBus
from .hal.factory import build_hardware
from .hal.scenarios import ScenarioRunner
from .integrations.google import build_google, register_google_tools
from .integrations.gym import GymMode, register_gym_tools
from .integrations.health import HealthStore, garmin_login_factory, register_health_tools, seed_demo_health
from .integrations.mcp import MCPHub, load_mcp_config
from .memory.home import layout_prompt, load_home_layout
from .memory.learning import LearningMemory
from .brand import assistant, heard, said, set_assistant
from .memory.profile import health_context, load_profile, profile_prompt, timezone, user_name
from .memory.store import MemoryStore
from .security import PERSON_SOURCES, ConfirmationManager
from .skills.manager import SkillManager
from .skills.registry import ToolContext, ToolRegistry
from .tools.briefing import BriefingService, register_briefing_tools
from .mindmap import MindMapStore, MindMapUpdater, import_seed, register_mindmap_tools
from .tools.files import Workspace, register_file_tools
from .tools.house import pending_message, register_house_tools, summarize_state
from .tools.memory_tools import register_memory_tools
from .tools.reminders import ReminderService, register_reminder_tools
from .tools.system import register_system_tools
from .usage import UsageLedger
from .vision import SceneChangeDetector, VisionAnalyzer, VisionPipeline
from .voice import VoicePipeline, WakeWordMatcher, build_stt, build_tts

log = logging.getLogger(__name__)

# offline mode (BACKLOG §23): said with "is the internet down?" while the line is down and a local mind is set up
OFFLINE_HELP = ("Meanwhile I try the local mind on this PC first, so answers are slower. Mail, the calendar, weather, "
                "Spotify and Garmin wait for the line; timers, reminders, tasks and notes still work.")

# said when no model can answer. Every "can still" here is checked by tests/test_nokey_local.py
NO_MODEL_REPLY = ("I can't answer that without an AI model. Without one I can still set timers and reminders, add "
                  "tasks and tell you the time, and the screens work. For conversation, either paste an Anthropic API "
                  "key (paid, from console.anthropic.com) into the API key box under Assistant, then Settings, on this PC, or run a free "
                  "model on this PC with Ollama: see \"Free local chat\" in the README.")


class BasilApp:
    def __init__(self, settings: Settings, client: Any = None, *, stt: Any = None, tts: Any = None,
                 mcp_client_factory: Any = None, mcp_config: dict[str, Any] | None = None,
                 vision_client: Any = None, clock: Clock | None = None, background: bool = True,
                 **hardware_overrides: Any) -> None:
        self.settings = settings
        settings.ensure_dirs()
        self.background = background
        self.profile = load_profile(settings.seed_profile)
        tz = settings.timezone or timezone(self.profile)
        self.clock = clock or Clock(tz)
        self.bus = EventBus()
        self.startup_notes: list[str] = []  # what start() tells the user once: a restored database, a config it skipped
        from .backup import recover_database

        if note := recover_database(settings.db_path, Path(settings.data_dir) / "backups"):
            self.startup_notes.append(note)
        self.db = Database(settings.db_path)
        if not settings.user_name:  # the name comes from BASIL_USER_NAME, then what they told Basil, then the profile
            settings.user_name = (self.db.get_setting("user.name", "") or "").strip() or user_name(self.profile)
        self.registry = ToolRegistry()
        self.memory = MemoryStore(self.db)
        self.learning = LearningMemory(self.memory, self.bus)
        self.confirmations = ConfirmationManager(settings.pin_hash, settings.confirm_ttl_s)
        self.confirmations.on_change = self._confirmations_changed
        from .gatelog import GateLog

        self.gatelog = GateLog(self.db)  # gate audit trail: records only, never decides
        self.confirmations.on_audit = self.gatelog.add

        from .hal.render import set_photo_dir

        set_photo_dir(settings.data_dir / "home_photos")  # real house photos make the simulator's cameras look real
        from .flags import Flags, seed_fresh_store
        from .hal.offline import chosen_mode

        seed_fresh_store(self.db)  # before anything else writes a setting
        self.env_hardware_mode = settings.hardware_mode
        # The user's switch: "off" = no simulated house until Home Assistant is live (a live HARDWARE_MODE always wins)
        if not hardware_overrides:
            settings.hardware_mode = chosen_mode(settings.hardware_mode, self.db, settings.hardware_mode_defaulted)
        self.hardware = build_hardware(settings, self.bus, self.clock, **hardware_overrides)
        self.scenarios = ScenarioRunner(self.hardware.home, self.bus) if self.hardware.simulated else None
        self.workspace = Workspace(settings.workspace_dir)
        from .keep import Keep

        self.keep = Keep(self.db, settings.workspace_dir, settings.db_path)  # Basil → Memory → What I keep
        self.generic = generic.is_generic(self.db, settings)  # a new install: the owner's own features hidden
        self.flags = Flags(self.db, self.generic)  # overnight features the user can switch off from the morning reveal
        self._optional(self.hardware.home, "23-house-automations")  # a fresh store makes no call to Home Assistant
        from .cos.thread import Thread

        self.thread = Thread(self.db, self.clock, time_fn=getattr(self.memory, "_time", None))  # one conversation across phone voice, HUD chat and the wall
        self.skills = SkillManager(settings.skills_dir, self.registry, self.bus, settings.skill_timeout_s)

        self.home_layout = load_home_layout(settings.home_layout)
        profile_text = "\n\n".join(t for t in (profile_prompt(self.profile), layout_prompt(self.home_layout)) if t)
        self.profile_text = profile_text
        self.brain = Brain(settings, self.registry, self.bus, self.memory, self._context, client=client,
                           profile_text=profile_text)
        self.usage = UsageLedger(self.db, today_fn=lambda: self.clock.now().date())
        self.brain.ledger = self.usage
        self.brain.guard = paid.Guard(self.db, self.brain.over_budget,  # who may spend money
                                      lambda: float(getattr(settings, "daily_budget_usd", 0) or 0))
        from .brain.backup import BackupBrain

        # the backup brain: a small model on this PC answers when Claude can't be reached (the user, Nov 27)
        self.backup_brain = BackupBrain(self.bus, settings.backup_model) if settings.backup_model else None
        self.brain.backup = self.backup_brain
        if self.backup_brain is not None:  # Basil looks things up for it (read-only), with the math done in code
            self.backup_brain.lookups = self._backup_facts
        from .brain.local_engine import LocalEngine

        # a local mind (Ollama on this PC today, a home box later): the same tools, gates and history as Claude.
        # (``local_brain`` is the small inbox labeler, a different thing.)
        self.local_mind = (LocalEngine(self.bus, self.registry, settings.local_llm_url, settings.local_llm_model,
                                       system_fn=lambda: said(self.brain.system_blocks[0]["text"]))
                           if settings.local_llm_url and settings.local_llm_model else None)
        if self.local_mind is not None and (picked := (self.db.get_setting("brain.local_model", "") or "").strip()):
            self.local_mind.use(picked)  # the model the user switched to on Systems (after its test run)
        self.brain.local = self.local_mind
        from .brain.localeval import LocalEval, register_localeval_tools

        # the local quality gate: the local mind graded on the user's real questions against Claude's actual replies
        self.localeval = LocalEval(self.db, Path(settings.data_dir), lambda: self.local_mind,
                                   now_fn=lambda: self.clock.now())  # runs itself at 2 AM
        register_localeval_tools(self.registry, self.localeval)
        self.brain.mode_fn = lambda: self.db.get_setting("brain.mode", "") or "claude"
        self.brain.background_fn = lambda: self.db.get_setting("brain.background", "") or "claude"
        self.brain.claude_fallback_fn = lambda: (self.db.get_setting("brain.claude_fallback", "") or "") == "on"
        self.tts = tts or build_tts(settings)
        if hasattr(getattr(self.tts, "backend", None), "guard"):  # a cloud voice bills by the character
            self.tts.backend.guard = self.brain.guard
        from .voice import speed as voice_speed

        self.tts.speed = voice_speed.get(self.db)  # The user's speaking speed (1.2× unless he's changed it)
        from .voice.latency import LatencyLog

        self.voice_latency = LatencyLog(self.db)  # each phone turn timed: hearing, thinking, talking
        self.stt = stt or build_stt(settings.stt_backend, settings.whisper_model, settings.whisper_device)
        self.voice = VoicePipeline(self.bus, self.brain, self.stt, self.tts, self.hardware.speakers,
                                   self.confirmations, self.skills, WakeWordMatcher(set_assistant(
                                       self.db.get_setting("assistant.name") or settings.wake_word)),
                                   settings.pin_hash, settings.follow_up_s)
        from .voice.stations import StationArbiter

        self.stations = StationArbiter()  # one wall tablet per floor: the closest one answers

        from .cos.checkins import in_quiet_hours

        # Night voice: replies in quiet hours (from 10 PM by default) play softer and come out shorter.
        self.voice.night_fn = lambda: in_quiet_hours(self.clock.now(), self.settings.quiet_start,
                                                     self.settings.quiet_end)

        self.screens_fn: Any = None  # the web server sets this: how many screens are connected

        async def announce(text: str, room: str | None = None) -> Any:
            # In quiet hours the notifier only speaks what's urgent (the rest is held), so it keeps full volume.
            result = await self.voice.say(text, room, urgent=True)
            # not played by this PC ("local") or a Cast speaker ("url"): only a connected screen could have played it
            if result.get("spoken") and not (result.get("local") or result.get("url")) \
                    and self.screens_fn is not None and not self.screens_fn():
                return {**result, "spoken": False}
            return result

        self.notifier = Notifier(self.db, self.bus, self.clock, announce, settings.quiet_start,
                                 settings.quiet_end)
        self.notifier.fold_window_s = settings.notify_fold_s  # 3+ non-urgent notices together → one line
        from .cos.cooldown import Cooldowns

        self.notifier.cooldowns = Cooldowns(self.db)  # "not useful" twice in a week → that kind waits longer
        from .voice.station_health import StationHealth

        self.station_health = StationHealth(self.db, self.clock, self.notifier, settings.quiet_start,
                                            settings.quiet_end)  # wall tablets' battery and check-ins
        from .memory.insights import InsightEngine

        self.insights = InsightEngine(self.learning, now_fn=self.clock.now)
        self.notifier.insights = self.insights
        from datetime import datetime as _dt

        from .cos.missed import MissedDigest

        # Basil's own clock, like since_left below: on the real clock, the digest's 72 h window dropped a frozen-clock
        # test's notice once real time passed it (Nov 29, 14:59)
        self.missed = MissedDigest(self.db, self.notifier, time_fn=lambda: self.clock.now().timestamp(),
                                   fmt=lambda ts: _dt.fromtimestamp(
                                       ts, self.clock.now().tzinfo).strftime("%a %I:%M %p").replace(" 0", " "))
        from .cos.since_left import SinceLeft

        self.since_left = SinceLeft(self.db, self.missed, time_fn=lambda: self.clock.now().timestamp())
        self.board = TaskBoard(self.db, self.bus)
        self.loops = OpenLoops(self.db, self.bus)
        from .cos.promises import PromiseCatcher

        self.promises = PromiseCatcher(self.db, self.clock, self.loops, self.bus)
        self.mindmap = MindMapStore(self.db, self.bus, today_fn=lambda: self.clock.now().date())
        from .cos.fresh_start import FreshStart

        self.fresh = FreshStart(settings.fresh_start_plan or Path(settings.data_dir) / "fresh_start.yaml", self.db,
                                self.bus, today_fn=lambda: self.clock.now().date())
        self.reminders = ReminderService(self.db, self.bus, self.clock, self._reminder_fired)
        self.google = build_google(settings, self.clock)
        self._optional(self.google, "23-google-workspace")
        self.health = HealthStore(self.db)
        self.gym = GymMode(self.db, self.bus, self.clock, self.google, settings.gym_room,
                           settings.gym_session_keywords, settings.gym_idle_minutes)
        self.checkins = CheckinService(self.db, self.bus, self.clock, self.notifier, self.board, self.loops,
                                       self.reminders, self.google, settings.checkin_times,
                                       settings.gym_session_keywords)
        self.briefing = BriefingService(self.clock, self.bus, self.db, self.hardware.home, self.reminders,
                                        self.google, self.health, self.gym, self.brain, self.voice.say,
                                        settings.briefing_time, settings.display_name, self.board, self.loops,
                                        self.notifier)
        self.briefing.fresh = self.fresh
        from .cos.fresh_start import DailyMove

        self.daily_move = DailyMove(self.fresh, self.notifier, self.clock, self.db, settings.fresh_start_time)
        from .cos.inbox import InboxAgent

        real_gmail = getattr(self.google, "name", "") == "google"
        self.inbox = InboxAgent(self.db, self.bus, self.clock, self.google if real_gmail else None, self.brain,
                                self.fresh, self.loops, self.reminders, self.notifier, model=settings.model,
                                interval_min=settings.inbox_scan_min,
                                enabled=settings.inbox_agent == "on" or (settings.inbox_agent == "auto" and real_gmail))
        self.briefing.inbox = self.inbox
        from .cos.unsubscribe import Newsletters

        self.newsletters = Newsletters(self.db, self.google if real_gmail else None)  # never the fixture's mail
        from .brain.local import LocalBrain

        # small jobs on a local model when BASIL_LOCAL_MODEL is set; otherwise everything stays on Claude
        self.local_brain = LocalBrain.from_env({"BASIL_LOCAL_MODEL": settings.local_model})
        self.inbox.local = self.local_brain
        from .memory.curiosity import Curiosity

        self.curiosity = Curiosity(self.db, self.bus, self.clock, self.brain, self.mindmap, self.learning, self.memory,
                                   self.google if real_gmail else None, self.inbox, self.fresh, self.notifier,
                                   profile_text=self.profile_text, model=settings.model,
                                   reflect_time=settings.reflect_time)
        self.briefing.curiosity = self.curiosity
        from .integrations.weather import Weather

        self.weather = Weather(settings.weather_lat, settings.weather_lon, settings.timezone or "auto")
        self.briefing.weather = self.weather
        self.briefing.simulated = bool(getattr(self.hardware, "simulated", False))
        from .cos.headsup import HeadsUp

        self.headsup = HeadsUp(self.clock, self.db, self.weather, self.google, self.health, self.fresh,
                               self.notifier, simulated=self.briefing.simulated)
        self.briefing.headsup = self.headsup
        self.headsup.is_client = self.gym.is_client_event  # client sessions are never "lightened"
        from .cos.training import register_training_tools

        register_training_tools(self.registry, self.health, self.google, self.clock, self.gym.is_client_event)
        from .integrations.coursecal import CourseCalendar, register_course_tools

        self.courses = CourseCalendar(settings.course_ics_url, self.db, self.clock)
        self.headsup.courses = self.courses
        register_course_tools(self.registry, self.courses)
        from .cos.keydates import KeyDates

        self.keydates = KeyDates(Path(settings.data_dir) / "key_dates.yaml", self.clock,
                                 seed=None if settings.sample_data else [])
        self.headsup.keydates = self.keydates
        self.headsup.evening_time = settings.evening_time
        from .cos.packages import Packages, register_package_tools

        # shipping emails → what's arriving (real Gmail only: the simulator's inbox is made up)
        self.packages = Packages(self.db, self.clock, self.google if real_gmail else None, bus=self.bus)
        from .cos.awaiting import ReplyWatch, register_awaiting_tools

        # emails the user sent that nobody answered → "they owe you" loops (real Gmail only, like packages)
        self.awaiting = ReplyWatch(self.db, self.clock, self.google if real_gmail else None, self.loops, self.bus)
        register_awaiting_tools(self.registry, self.awaiting)
        from .cos.sentpromises import SentPromises, register_sent_promise_tools

        # promises the user made in his own sent mail → "you owe" loops, from the same read of Sent
        self.sent_promises = SentPromises(self.db, self.clock, self.loops, self.bus)
        self.awaiting.sweeper = self.sent_promises
        register_sent_promise_tools(self.registry, self.sent_promises)
        from .cos.followup import register_followup_tools

        register_followup_tools(self.registry, self.loops, self.awaiting, self.clock, lambda: settings.display_name)
        from .cos.smaller import Breakdown, register_smaller_tools

        self.smaller = Breakdown(self.db, self.brain)
        register_smaller_tools(self.registry, self.smaller)
        from .cos.steptimes import StepTimes

        # Start/Done on a step records real minutes; later estimates lean on them
        self.steptimes = StepTimes(self.db, self.clock)
        self.smaller.times = self.steptimes
        from .cos.coursework import Coursework, register_coursework_tools

        # each assignment sized, with the last comfortable day to start and its own make-it-smaller steps
        self.coursework = Coursework(self.db, self.clock, self.courses, self.smaller)
        self.headsup.coursework = self.coursework
        register_coursework_tools(self.registry, self.coursework)
        from .cos.flying import FlightQuiet

        self.flight = FlightQuiet(self.db, self.clock, self.google, self.notifier)
        self.notifier.flight = self.flight
        from .cos.focus import FocusMode, register_focus_tools

        self.focus = FocusMode(self.db, self.clock, self.notifier, self.bus)
        self.notifier.focus = self.focus
        register_focus_tools(self.registry, self.focus)
        from .cos.overwhelm import Overwhelm, register_overwhelm_tools

        self.overwhelm = Overwhelm(self.db, self.clock)
        register_overwhelm_tools(self.registry, self.overwhelm)
        from .cos.launchlist import LaunchList, register_launch_tools

        self.launch = LaunchList(self.db, self.clock, self.brain)
        register_launch_tools(self.registry, self.launch)
        from .cos.clerk import ClerkPrep, register_clerk_tools

        self.clerk = ClerkPrep(self.db, self.clock)
        register_clerk_tools(self.registry, self.clerk)
        from .cos.candidacy import Candidacy, register_candidacy_tools

        self.candidacy = Candidacy(self.db, self.clock, self.clerk)
        register_candidacy_tools(self.registry, self.candidacy)
        from .cos.supporters import Supporters, register_supporter_tools

        self.supporters = Supporters(self.db, self.clock)  # who offered to help the run, and where each stands
        register_supporter_tools(self.registry, self.supporters)
        from .cos.voter_talks import VoterTalks, register_voter_talk_tools

        self.voter_talks = VoterTalks(self.db, self.clock)  # what voters said, rolled up into a top-issues brief
        register_voter_talk_tools(self.registry, self.voter_talks)
        from .cos.boarddigest import BoardDigests, register_board_tools

        self.board_digests = BoardDigests(self.db, self.brain, self.clock)  # agendas/minutes -> what changed, why
        register_board_tools(self.registry, self.board_digests)
        from .cos.boardrecord import BoardRecord, register_board_record_tools

        # board record tracker: members' votes (parsed from the minutes) and attributed statements, with sources
        self.board_record = BoardRecord(self.board_digests)
        register_board_record_tools(self.registry, self.board_record)
        from .cos.agendaradar import AgendaRadar, register_agenda_radar_tools

        # board agenda radar: the agenda items that touch his issues and what voters raised, before the meeting
        self.agenda_radar = AgendaRadar(self.db, self.voter_talks, self.board_digests, self.clock)
        self.agenda_radar.enabled = lambda: self.flags.is_on("23-agenda-radar")
        register_agenda_radar_tools(self.registry, self.agenda_radar)
        self.headsup.extras.append(self.agenda_radar.heads_up)  # the day before and of a meeting that touches his issues
        from .cos.records import Records

        self.records = Records(settings.data_dir, self.clock)  # dated photos of sheets and filed forms
        from .cos.inactivity import InactivityCheck

        self.headsup.inactivity = InactivityCheck(self.clock, self.fresh, self.candidacy, self.smaller)
        from .cos.twominute import TwoMinute, register_two_minute_tools

        self.two_minute = TwoMinute(self.db, self.clock, self.fresh, self.smaller, self.bus)
        register_two_minute_tools(self.registry, self.two_minute)
        from .cos.housefacts import HouseFacts, register_house_fact_tools

        self.house_facts = HouseFacts(self.db, self.clock)
        register_house_fact_tools(self.registry, self.house_facts)
        from .cos.maintenance import Maintenance, register_maintenance_tools

        self.maintenance = Maintenance(self.db, self.clock, self.house_facts)
        self.headsup.maintenance = self.maintenance
        register_maintenance_tools(self.registry, self.maintenance)
        from .cos.housemanual import HouseManual, register_house_manual_tools

        self.house_manual = HouseManual(self.db, self.clock, self.house_facts, self.maintenance)
        register_house_manual_tools(self.registry, self.house_manual)
        from .cos.thermostat import register_thermostat_tools

        register_thermostat_tools(self.registry, self.house_facts)
        from .setup import register_setup_tools

        register_setup_tools(self.registry, self)  # "what's next on the Green?" (day-one playbook, checked live)
        self.packages.keydates = self.keydates
        self.headsup.packages = self.briefing.packages = self.packages
        register_package_tools(self.registry, self.packages)
        from .cos.mailpieces import InformedDelivery

        # USPS Informed Delivery: "mail arriving today" (real Gmail only, like packages)
        self.usps = InformedDelivery(self.db, self.clock, self.google if real_gmail else None)
        self.headsup.usps = self.usps
        from .cos.utilities import MoveInUtilities, register_utility_tools

        # utility and internet confirmations for the move (real Gmail only, like packages)
        self.utilities = MoveInUtilities(self.db, self.clock, self.google if real_gmail else None, bus=self.bus)
        register_utility_tools(self.registry, self.utilities)
        from .cos.bills import UtilityBills, register_bill_tools

        # power, water and trash bills: monthly cost and usage trend (real Gmail only)
        self.utilitybills = UtilityBills(self.db, self.clock, self.google if real_gmail else None)
        register_bill_tools(self.registry, self.utilitybills)
        from .cos.subscriptions import Subscriptions, register_subscription_tools

        # recurring charges from receipt mail, renewals onto key dates (real Gmail only)
        self.subscriptions = Subscriptions(self.db, self.clock, self.google if real_gmail else None, self.keydates)
        register_subscription_tools(self.registry, self.subscriptions)
        from .cos.vahub import VAHub, register_va_tools

        # VA appointments, VR&E counselor tasks, claim/appeal notes (real calendar and Gmail only)
        self.vahub = VAHub(self.db, self.clock, self.google if real_gmail else None,
                           self.google if real_gmail else None, bus=self.bus)
        self.vahub.workspace = self.workspace
        register_va_tools(self.registry, self.vahub)
        from .cos.taxdocs import TaxDocs, register_taxdoc_tools

        # W-2s, 1099s, the 1098 for the house, ticked off as the notices arrive (real Gmail only, in season)
        self.taxdocs = TaxDocs(self.db, self.clock, self.google if real_gmail else None)
        self.headsup.taxdocs = self.taxdocs
        register_taxdoc_tools(self.registry, self.taxdocs)
        from .cos.habits import Habits

        self.habits = Habits(self.db, self.bus, today_fn=lambda: self.clock.now().date(),
                             **({"defaults": []} if self.generic else {}))
        from .cos.review import WeeklyReview

        self.review = WeeklyReview(self.db, self.bus, self.clock, self.brain, self.fresh, self.habits, self.inbox,
                                   self.curiosity, self.loops, self.google if real_gmail else None, self.notifier,
                                   model=settings.model, day=settings.review_day, at=settings.review_time)
        from .vitals import VitalsSampler

        self.vitals = VitalsSampler()
        self.inbox.notes_fn = self.curiosity.told_me  # triage knows what the user has said (e.g. jobs he declined)
        from .presence import Presence
        from .push import PushService

        self.push = PushService(self.db, settings.data_dir)
        from .cos.badge import current as _badge_now

        self.push.badge_fn = lambda: _badge_now(self)["count"]  # type: ignore[attr-defined]  # the app icon's number
        # the landing brief: after the last leg of a trip lands, where, the weather on the ground and what's next
        self.flight.landing_brief = self.headsup.landing_brief
        self.flight.push = self.push
        from .cos.travelcard import TravelCard

        # travel days: one quiet lock-screen card that updates in place (leave by, boarding, connection, landed)
        self.travelcard = TravelCard(self.db, self.clock, self.flight, self.push, quiet=self.notifier.quiet)
        from .cos.power import PowerWatch

        self.power = PowerWatch(self.db, self.clock, self.notifier)  # the laptop Basil lives on: low, or unplugged at 8:45
        from .cos.displays import ScreenWatch

        self.screens = ScreenWatch(self.notifier)  # the curved monitor: Basil's window follows it on and off, full screen
        from .cos.weekend import WeekendPreview

        self.weekend = WeekendPreview(self.clock, self.google, self.weather, self.fresh, self.keydates)
        from .cos.numbers import NumberFinder

        self.numbers = NumberFinder(self.clock, self.google, self.db)  # "what's my AA confirmation?": instant
        from .cos.freetime import FreeTime

        self.freetime = FreeTime(self.clock, self.google)  # "when am I free this weekend?": instant
        from .cos.hold import HoldTime

        self.hold = HoldTime(self.clock, self.google, self.registry, self.fresh)  # "hold Saturday 2 to 4 for…"
        from .cos.fits import WhatFits

        # "I've got 20 minutes": the one thing that fits; "start" begins a focus block that long
        self.fits = WhatFits(self.clock, self.fresh, self.coursework, self.loops, self.board, self.focus)
        from .cos.capacity import WeekCapacity

        self.capacity = WeekCapacity(self.clock, self.google, self.fresh, self.coursework, self.keydates)  # Plan's 7 bars
        from .cos.pins import Pins

        self.pins = Pins(self.db, self.clock, self.bus)  # Pin to Today; "Basil, pin that" pins his last words
        from .pc import PC, register_pc_tools

        # Basil at the controls of this PC: apps, windows, media, lock, PowerShell (changes wait for the user's yes)
        self.pc = PC(self.db, self.confirmations)
        register_pc_tools(self.registry, self.pc)
        from .cos.coursework import register_coursework_open

        self.coursework.pc = self.pc  # "pull up all the webpages": every page due soon, through the PC gate
        register_coursework_open(self.registry, self.coursework)
        from .pcadmin import AdminHelper, register_admin_tools

        # admin changes through the elevated helper (scripts/admin): a fixed list, each after the user's yes, audited
        async def admin_notice(text: str, push: bool = False) -> Any:
            return await self.notifier.notify("note", text, speak=False, manual=not push)

        self.pc_admin = AdminHelper(self.db, self.pc, self.confirmations, notify=admin_notice, bus=self.bus)
        register_admin_tools(self.registry, self.pc_admin)
        from .telephony import Telephony, register_phone_tools

        # calls and texts from the user's own number through Phone Link and his Pixel, each after his yes (the call
        # plays on the EMEET at the desk); "phone.call" on the bus while one is on
        self.telephony = Telephony(self.db, self.confirmations, bus=self.bus, notify=admin_notice)
        self._optional(self.telephony.driver, "23-phone-link")
        register_phone_tools(self.registry, self.telephony)
        from .staff import Staff, register_staff_tools

        # Basil's staff: employees he hires, assigns and approves himself (they answer to him, not the user)
        async def staff_find(text: str) -> Any:  # a hunt's find: to the user's phone, quiet hours and flights apply
            return await self.notifier.notify("deal", text, speak=False)

        self.staff = Staff(self.db, self.clock, self.bus, self.registry, settings, client=lambda: self.brain.client,
                           ledger=self.usage, over_budget=self.brain.over_budget, skills=self.skills,
                           notify=staff_find, month_over=lambda: self.brain.feature_over_budget("staff"))
        self.staff.brain = self.brain  # watch write-ups go local-first under the user's background switch
        from .staff.followthrough import register_follow_through_tools

        # follow-through: each staff report's "Next:" actions, one tap (the user's) from a task
        register_follow_through_tools(self.registry, self.staff, self.board)
        from .cos.cleanslate import CleanSlate, register_clean_slate_tools

        # "Basil, clean slate": overdue tasks re-dated one a working day, quiet ones listed, three to do first
        self.cleanslate = CleanSlate(self.db, self.board, self.clock, self.notifier)  # also clears day-old unread notes
        register_clean_slate_tools(self.registry, self.cleanslate)
        from .cos import mutes as _mutes

        # "Don't mention X anywhere (until Sunday)": a strict mute reaches past the heads-up, into every unasked
        # notice, the briefing, the coursework views and the staff's reports. It lifts on its own at its time.
        def strict_mutes() -> list[dict[str, Any]]:
            return _mutes.strict(self.headsup.muted())

        self.notifier.hush = lambda text: _mutes.hush(text, strict_mutes())
        self.briefing.hush = self.notifier.hush  # type: ignore[attr-defined]
        self.coursework.quiet_fn = lambda: _mutes.covers(strict_mutes(), "coursework")
        self.staff.hush_fn = lambda: [_mutes.describe(m) for m in strict_mutes()]
        register_staff_tools(self.registry, self.staff)
        from .cos.pricewatch import PriceWatch, register_pricewatch_tools

        # the free price watch on Basil's future home brain: plain page checks, no model calls (the user stopped the
        # paid staff hunt for cost); a hit under his bar goes to his phone like a hunt's find
        self.pricewatch = PriceWatch(self.db, self.clock, notify=staff_find)
        register_pricewatch_tools(self.registry, self.pricewatch)
        from .cos.pagewatch import PageWatch, register_pagewatch_tools

        # "watch this page and tell me when X": any public page, plain checks every 3 h, one line when it fires
        async def page_hit(text: str) -> Any:  # to the user's phone, quiet hours and flights apply
            return await self.notifier.notify("watch", text, speak=False)

        self.pagewatch = PageWatch(self.db, self.clock, notify=page_hit,
                                   enabled=lambda: self.flags.is_on("23-watch-any-page"))
        register_pagewatch_tools(self.registry, self.pagewatch)
        from .cos.programradar import ProgramRadar, register_programradar_tools

        # veteran-entrepreneur grants and programs for Acme Coaching: free weekly page checks, no model calls
        self.programradar = ProgramRadar(self.db, self.clock, notify=staff_find)
        self.headsup.programradar = self.programradar
        register_programradar_tools(self.registry, self.programradar)
        from .cos.jobradar import JobRadar, register_jobradar_tools

        # part-time coaching jobs near Springfield: one paid web search a week (the user's yes, Nov 30), told only when new
        self.jobradar = JobRadar(self.db, self.clock, self.brain, notify=staff_find)
        self.headsup.extras.append(self.jobradar.heads_up)
        register_jobradar_tools(self.registry, self.jobradar)
        from .cos.flightwatch import FlightWatch, register_flightwatch_tools

        async def flight_legs_now() -> list[dict[str, Any]]:
            await self.flight.refresh()
            return list(self.flight.legs)

        async def flight_change(text: str) -> Any:  # a gate change at 10:40 PM can't wait for morning
            return await self.notifier.notify("flight_change", text, urgent=True, speak=False)

        # live gate, delay and cancellation for the legs on his calendar (FlightStats, plain code, flight days only)
        self.flightwatch = FlightWatch(self.db, self.clock, legs=flight_legs_now, notify=flight_change)
        register_flightwatch_tools(self.registry, self.flightwatch)
        from .cos.securitywatch import Knocks, SecurityWatch, register_security_tools

        # Garlic's nightly security sweep: plain read-only checks of Basil and this PC, free; the server counts
        # wrong-token knocks into self.knocks. A new "bad" finding reaches the user's phone (quiet hours apply).
        async def security_alert(text: str) -> Any:
            return await self.notifier.notify("security", text, speak=False)

        self.knocks = Knocks()
        from .devicekeys import DeviceKeys

        # each phone or tablet can swap the master token for its own revocable key (SECURITY.md T6)
        self.device_keys = DeviceKeys(self.db)
        self.securitywatch = SecurityWatch(self.db, self.clock, Path(__file__).resolve().parent.parent, settings,
                                           gate_fn=lambda: getattr(self, "gate_proof", None), knocks=self.knocks)
        self.securitywatch.deps_on = lambda: self.flags.is_on("23-package-check")
        register_security_tools(self.registry, self.securitywatch)
        self.securitywatch.admin = self.pc_admin  # Garlic reads the admin helper's audit log every night
        from .outbound import OutboundMap, register_outbound_tools

        # every host Basil's code contacts (hooked into aiohttp sessions on start); Garlic flags a new one
        self.outbound = OutboundMap(self.db)
        self.securitywatch.outbound = self.outbound
        register_outbound_tools(self.registry, self.outbound)
        self.staff.watchers["security"] = self.securitywatch.sweep
        self.staff.alert = security_alert
        from .cos.diagnostics import Diagnostics
        from .servicemap import service_map

        # "Basil, run diagnostics": services, last answer time, spend, uptime, last error, database, backup
        self.diagnostics = Diagnostics(
            self.db, self.clock, Path(settings.data_dir), services=lambda: service_map(self, self.beats),
            spend=lambda: self.usage.summary(1).get("today", {}),
            uptime_min=lambda: (time.time() - self.vitals.started) / 60, backups=lambda: getattr(self, "backups", None))
        from .cos.mailwatch import MailWatch

        self.mailwatch = MailWatch(self.db, self.notifier)  # "tell me when the Frontier email comes in"
        self.inbox.watcher = self.mailwatch  # type: ignore[attr-defined]
        from .cos.waiting import WaitingOn

        # the board of what others owe the user; it sees the same new mail as the watches
        self.waiting = WaitingOn(self.db, self.clock, self.loops, self.notifier)
        self.mailwatch.also = self.waiting
        from .cos.sessionprep import SessionPrep

        self.session_prep = SessionPrep(self.db, self.clock, self.google)  # 30 min before a client session
        from .cos.meetingprep import MeetingPrep

        self.meetingprep = MeetingPrep(self.db, self.clock, self.google)  # an hour before a meeting with someone
        from .cos.focuswindow import FocusWindow

        # today's best stretch for deep work, from when the user actually finishes things
        self.focuswindow = FocusWindow(self.db, self.clock, self.google, self.fresh, self.focus, self.health)
        from .cos.opmanual import OperatingManual, register_opmanual_tools

        # The user's operating manual: how he works best, in his own words plus what his focus history shows
        self.opmanual = OperatingManual(self.db, self.clock, self.focuswindow)
        self.focuswindow.manual = self.opmanual  # the window leans to his best hours and keeps his rules' hours clear
        register_opmanual_tools(self.registry, self.opmanual)
        from .cos.energymap import EnergyMap, register_energy_map_tools

        self.energymap = EnergyMap(self.db, self.clock, self.focuswindow)  # his best hours, from his own history
        register_energy_map_tools(self.registry, self.energymap)
        from .cos.leaveby import LeaveBy

        # "Northside High is 12 minutes away": a leave-by chip for events there, said aloud when he's home
        self.leaveby = LeaveBy(self.db, self.clock, self.google, self.weather, say=lambda t: self.voice.say(t),
                               home=lambda: getattr(self.presence, "state", "") == "home", quiet=self.notifier.quiet)
        self.headsup.leaveby = self.leaveby  # the snow line moves that morning's leave-by earlier
        from .cos.morningplan import MorningPlan

        # "my shower takes 15 minutes": an early first event counted back to wake-up, shown the night before
        self.morningplan = MorningPlan(self.db, self.clock, self.google, self.leaveby)
        self.headsup.morningplan = self.morningplan
        from .cos.mailvoice import MailVoice

        from .cos.mailvoice import set_own_name as set_mail_name
        set_mail_name(self.settings.user_name)
        self.mailvoice = MailVoice(self.db, self.clock, self.google)  # drafts in his voice: style counts only
        from .cos.willfit import WillItFit

        # a heads-up only when what's due won't fit in the free hours before it
        self.headsup.willfit = WillItFit(self.clock, self.google, self.fresh, self.coursework, self.smaller)  # type: ignore[attr-defined]

        async def _remember_shown(event: Any) -> None:
            self.pins.shown(str((event.data or {}).get("text") or ""))

        self.bus.subscribe("brain.done", _remember_shown)
        from .cos.since import Since

        self.since = Since(self.db, self.clock, self.fresh)  # "how long since I trained?": instant, with the date
        from .cos.readmail import MailReader

        self.mailreader = MailReader(self.db, self.clock, self.google)  # "read me the American Airlines email"
        from .cos.inboxwalk import InboxWalk

        # "go through my inbox": Needs you by voice; a bare yes/no defers to a pending confirmation
        self.inbox_walk = InboxWalk(self.inbox, self.mailreader,
                                    busy_fn=lambda: bool(self.confirmations.list_pending()))
        from .cos.briefchapters import BriefingPlayer

        self.briefing_player = BriefingPlayer()  # the spoken briefing by chapter: "next", "skip to health"
        from .servicemap import Heartbeats

        self.beats = Heartbeats(self.db)  # last success / failure of each service, for Systems' service map

        self.presence = Presence(self.bus, self.clock, self.hardware.home, self.notifier, settings.presence_device,
                                 settings.effective_autonomy, db=self.db, home_wifi=settings.home_wifi)
        self.headsup.presence = self.presence  # "snooze until I'm home"
        self.headsup.learning = self.learning  # "stop telling me about X" is kept as a rule
        from .bluetooth import Bluetooth, register_bluetooth_tools

        # Bluetooth on this PC: devices and batteries, the radio (the user only), and his phone in range counts as home
        self.bluetooth = Bluetooth(self.db, self.bus, self.clock)
        self._optional(self.bluetooth, "23-bluetooth-presence")
        register_bluetooth_tools(self.registry, self.bluetooth)
        self.presence.bt_near_fn = self.bluetooth.phone_near
        self.headsup.extras.append(lambda now: self.bluetooth.heads_up(now))
        if hasattr(self.hardware.speakers, "local_fn"):  # a Bluetooth speaker on this PC (the Edifier): Basil's voice goes there
            self.hardware.speakers.local_fn = self.bluetooth.speaker
        if hasattr(self.hardware.speakers, "conversation_device"):  # answers to the PC mic: its own speakerphone
            self.hardware.speakers.conversation_device = self.settings.conversation_speaker
            from .hal import simulator as _sim

            # which speakers are Bluetooth: a desk answer never goes to one in another room (the Edifier, Nov 29)
            _sim.BLUETOOTH_NAMES = lambda: [d["name"] for d in self.bluetooth.connected() if d.get("kind") == "audio"]
        from .netwatch import NetWatch

        # the internet line: checked every 5 min, every 7 while it's down (the user, Nov 28), a notice when it's back
        self.netwatch = NetWatch(self.db, self.bus, notify=lambda text: self.notifier.notify("network", text))
        # offline mode: while the line is confirmed down, every turn goes to the local mind first (Claude as fallback)
        self.brain.offline_fn = lambda: self.netwatch.online is False and self.flags.is_on("23-offline-mode")
        self.netwatch.offline_help = OFFLINE_HELP if getattr(self.brain, "local", None) is not None else ""
        from . import music

        # The user's Spotify (his own sign-in, PKCE): what's playing, and play / pause / skip on his devices when he asks
        # (another service takes the same place: basil/music.py)
        self.spotify, register_music_tools = music.pick(settings.music_service, self.db)
        self._optional(self.spotify, "23-spotify")
        self.spotify.speaker_fn = self.bluetooth.speaker  # "on the Edifier" means this PC while the speaker hangs off it
        self.spotify.recent_speaker_fn = self.bluetooth.recent_speaker  # ...and while it reconnects (never the phone)
        self.voice.duck = self.spotify  # music on this PC goes down while Basil talks, then back up
        self.voice.music_near = settings.music_near  # ...where the Edifier is (Settings can change it at once)
        if register_music_tools is not None:
            register_music_tools(self.registry, self.spotify)
        from .surround import Surround, register_surround_tools

        # "surround sound on": what the Edifier plays also comes out of every other speaker on DUMMY, lined up in time
        # (a relay process listening to the Edifier; Spotify itself is never touched). The switch survives restarts.
        self.surround = Surround(self.db, data_dir=settings.data_dir)
        # "homework mode": desk surround and focus music on the Edifier
        self.surround.focus_music = lambda: self.spotify.play("my homework mix", "computer")
        register_surround_tools(self.registry, self.surround)
        # with surround on, the song also plays at DUMMY (the laptop, the LG): its mic is in the music's room
        self.voice.surround_fn = lambda: bool(self.surround.on)
        from .cos.driving import DrivingMode

        # Basil in the truck: "I'm driving" keeps every answer short and spoken until he's parked or home
        self.driving = DrivingMode(self.db, self.bus)
        self.bus.subscribe("presence.changed", self.driving.on_presence)
        self.scout =GitHubScout(settings, self.db, self.bus, self.clock, self.board, self.notifier, self.brain,
                                 self.registry)
        analyzer = VisionAnalyzer(settings.vision_model, client=vision_client or client)
        analyzer.ledger = self.usage
        analyzer.guard = self.brain.guard
        analyzer.over_budget = self.brain.over_budget
        analyzer.month_over = lambda: self.brain.feature_over_budget("vision")
        from .tools.screen import ScreenLook, register_screen_tools

        register_screen_tools(self.registry, ScreenLook(analyzer))  # "look at my screen": one capture, only on his ask
        from .cos.thermostat import ThermostatReader

        self.thermostat = ThermostatReader(analyzer, self.house_facts)  # photo of the old thermostat's wiring
        from .cos.walkthrough import Walkthrough

        # moving day: photos of appliance labels and meters → the house manual and the day-one readings
        self.walkthrough = Walkthrough(self.db, self.clock, self.house_manual, self.house_facts, analyzer)
        from .cos.scans import ScanReader, ScanStore

        # scan with the tablet: a photo of mail or a receipt → read once, filed in data/scans with its dates
        self.scans = ScanReader(analyzer, ScanStore(settings.data_dir, self.clock), self.keydates)
        from .lockpin import LockPinWatch

        self.lockpin = LockPinWatch(settings, self.db, self.notifier)  # real lock mapped + no PIN: say it once
        from .lockinclusion import LockInclusionCheck

        # a Z-Wave lock that joined without security ignores commands: check each mapped lock once (live only)
        self.lockincl = LockInclusionCheck(self.hardware.home, self.db, self.notifier)
        from .habackup import HABackupWatch
        from .setup import ha_states

        # the Green's own backups: three days without a successful one is said once (live house only)
        self.habackup = HABackupWatch(lambda: ha_states(settings.ha_url, settings.ha_token), self.db, self.notifier,
                                      self.clock, enabled=bool(settings.hardware_mode == "live" and settings.ha_url
                                                               and settings.ha_token))
        self.vision = VisionPipeline(self.hardware.cameras, analyzer, self.bus, self.clock,
                                     SceneChangeDetector(settings.vision_threshold, settings.vision_cooldown_s),
                                     settings.vision_poll_s, self.hardware.home,
                                     auto_analyze=settings.vision_simulated
                                     or not getattr(self.hardware, "simulated", False))
        self.mindmap_updater = MindMapUpdater(self.mindmap, self.bus, self.clock, self.google, self.board,
                                              self.memory, interval_s=settings.mindmap_refresh_s)

        def worth_mapping(mail: dict[str, Any]) -> bool:
            # Only mail the inbox agent triaged as real business (not noise or FYI) goes on the map.
            item = self.inbox.get(str(mail.get("id") or ""))
            return item is not None and item.get("kind") not in ("noise", "fyi", "")

        if real_gmail:
            self.mindmap_updater.mail_filter = worth_mapping
        # 20 minutes between repeats outlasts the 15-minute follow-ups, so "last call" and a repeat never land together
        self.rules = AnomalyRules(self.bus, self.clock, self.hardware.home, cooldown_s=1200)
        self.reactor = Reactor(self.bus, self.hardware.home, self.notifier, settings.effective_autonomy, self.brain)
        from .autonomy.ladder import AutonomyLadder, register_ladder_tools

        # The user's autonomy ladder: per category ask / do-and-tell / just-do; the lock, door, money and send gates
        # never move (security.py keeps them behind his yes)
        self.ladder = AutonomyLadder(self.db, self.clock, settings.effective_autonomy)
        self.reactor.ladder = self.ladder
        self.staff.ladder = self.ladder  # "staff work: just do" skips Basil's paid review on ask-tier steps
        register_ladder_tools(self.registry, self.ladder)
        from .autonomy.escalate import Escalator

        self.escalator = Escalator(self.bus, self.hardware.home, self.notifier)
        self.escalator.on_done = self.rules.mute
        self.reactor.simulated = self.escalator.simulated = bool(getattr(self.hardware, "simulated", False))
        from .switchboard import Switchboard

        self.switchboard = Switchboard(self)  # Basil → Settings: saved overrides laid over the .env defaults
        try:
            self.switchboard.apply_saved()
        except Exception:  # noqa: BLE001
            log.exception("applying saved settings failed; running on the defaults")
        if mcp_config is None:
            try:
                mcp_config = load_mcp_config(settings.mcp_config)
            except Exception as exc:  # noqa: BLE001 - a typo in an optional file never stops Basil starting
                log.error("the MCP config %s can't be read: %s", settings.mcp_config, exc)
                self.startup_notes.append(f"I couldn't read {Path(settings.mcp_config).name}, so I started without "
                                          "the extra tool servers.")
                mcp_config = {}
        self.mcp = MCPHub(self.registry, mcp_config,
                          self._gate_mcp_write, mcp_client_factory, self.bus)
        self.mic: Any = None
        self._register_tools()
        if self.generic:
            generic.strip(self)
        self._unsubs: list[Any] = []
        self.started = False

    # ------------------------------------------------------------------ wiring
    def _register_tools(self) -> None:
        from .undo import UndoJournal, register_undo_tools

        # "undo": every reversible thing Basil does leaves its way back here (never an unlock or an open)
        self.undo = UndoJournal(self.db, self.bus, self.hardware.home, self.reminders, self.loops)
        register_house_tools(self.registry, self.hardware, self.confirmations, self.memory,
                             speak=self.voice.say, analyze=self.vision.analyze_now, journal=self.undo)
        register_undo_tools(self.registry, self.undo)
        self.presence.journal = self.undo  # away mode can be undone
        self.reactor.journal = self.undo  # "I turned on the porch light since … Undo?"
        from .autonomy.liberty import Liberty, register_liberty_tools

        # "I've taken the liberty": a do-and-tell action reported in one line with an Undo (ladder decides)
        self.liberty = Liberty(self.ladder, self.notifier)
        register_liberty_tools(self.registry, self.liberty, self.undo)
        register_file_tools(self.registry, self.workspace)
        from .tools.documents import VaultReader, register_document_tools

        register_document_tools(self.registry, self.workspace, self.db)  # his house papers, searched by question
        self.vault_reader = VaultReader(self.workspace, self.db, self.scans.analyzer)  # scans: only on his tap
        from .cos.draftfactory import DraftFactory, register_draft_tools

        # one ask → a finished deliverable in workspace/drafts (unknown facts left as [brackets]; nothing sent)
        self.draftfactory = DraftFactory(self.workspace, self.brain, lambda: self.clock.now().date())
        register_draft_tools(self.registry, self.draftfactory)
        from .cos.nightshift import NightShift, register_nightshift_tools

        # work queued in the day runs 1-5 AM on the local brain only (free), waiting in the workspace by morning
        self.nightshift = NightShift(self.db, self.clock, self.brain, self.workspace)
        register_nightshift_tools(self.registry, self.nightshift)
        self.headsup.nightshift = self.nightshift  # type: ignore[attr-defined]  # the morning line on Today
        from .claude_inbox import ClaudeInbox
        from .tools.claude_code import ClaudeWatch, register_claude_code_tools

        # "Basil, tell Claude to …": The user's confirmed requests queue for Claude Code's overnight builder, ahead of the
        # roadmap, and Basil tells him what changed when a run closes one
        self.claude_inbox = ClaudeInbox(Path(self.settings.data_dir) / "claude_requests",
                                        Path(__file__).resolve().parent.parent / "CHANGELOG_AUTO.md",
                                        now_fn=self.clock.now)
        from .claude_runner import DaytimeRuns, game_running

        # in the daytime Basil starts the run himself, in the permission mode the user chose (live app only; never bypass)
        self.claude_daytime = DaytimeRuns(self.claude_inbox,
                                          self.settings.claude_daytime_mode if self.background else "",
                                          now_fn=self.clock.now, lock=Path(self.settings.data_dir) / "overnight.lock",
                                          game_fn=game_running)
        self.claude_watch = ClaudeWatch(self.claude_inbox, self.notifier, self.bus, daytime=self.claude_daytime)
        register_claude_code_tools(self.registry, self.claude_inbox, self.confirmations, self.clock, self.bus,
                                   daytime=self.claude_daytime)
        register_system_tools(self.registry)
        from .brain.governor import register_governor_tools

        register_governor_tools(self.registry, self.db, lambda: self.clock.now().date(),
                                lambda: self.brain.local is not None)  # "what are you costing me?"
        from .wall import Wall, register_wall_tools

        self.wall = Wall(self.bus, self.stations)  # "put the floorplan on the wall": The user's requests only
        register_wall_tools(self.registry, self.wall)
        from .cos.conditional import ConditionalReminders, register_conditional_tools

        # "remind me to bring the snow brush if it's below 20 when I leave": checked against real data
        self.conditional = ConditionalReminders(self.db, self.bus, self.clock, self.notifier, self.weather,
                                                self.health, self.board)
        register_conditional_tools(self.registry, self.conditional)
        register_reminder_tools(self.registry, self.reminders, journal=self.undo)
        from .memory.convo_search import ConversationSearch

        self.convo_search = ConversationSearch(self.db, self.memory.embedder)  # "what did we say about X?"
        register_memory_tools(self.registry, self.memory, self.convo_search)
        from .cos.privacy import Privacy

        # Systems → "What Basil keeps": stores, what leaves the PC, forget (a screen button, never a tool)
        self.privacy = Privacy(self.db, self.settings.data_dir, self.outbound, self.convo_search)
        self.privacy.drop_history = self.brain.drop_history
        self.keep.on_conversations = self.privacy.forget_traces
        self.bus.subscribe("memory.forgotten", self.privacy.on_forgotten)
        from .memory.learned_today import register_learned_tools

        register_learned_tools(self.registry, self.db, self.clock)
        from .memory.insights import register_insight_tools

        register_insight_tools(self.registry, self.insights)
        from .skills.registry import Tool, obj_schema

        async def how_is_my_day(a: dict[str, Any], c: Any) -> Any:
            read = await self.day_read(fetch=True)
            return {**read, "note": "Say the text as one natural sentence in your voice; don't add generic advice."}

        self.registry.register(Tool(
            "how_is_my_day",
            "Basil's one-line read on the user's day from real data (calendar load and gaps, recovery, weather, flights "
            "and deadlines, what's arriving): the morning plan, midday 'running tight' or 'free until', the evening "
            "look-ahead. Use for 'how's my day?' or 'how's tomorrow looking?'.",
            obj_schema({}, []), how_is_my_day, category="briefing", skill_callable=False))

        async def what_did_i_miss(a: dict[str, Any], c: Any) -> Any:
            if getattr(c, "source", "") in ("chat", "voice", "hud", "cli", "user"):
                out = self.missed.take()  # The user asked and is hearing it: it's seen
            else:
                out = self.missed.digest()
            out.pop("notice_ids", None)
            return {**out, "note": "Give the text in your voice, grouped; replies and mail first. It's marked seen."}

        self.registry.register(Tool(
            "what_did_i_miss",
            "Everything since the user last looked, grouped and deduped: replies he was waiting on, mail with a step, "
            "notices Basil gave or held, packages that moved, plan changes. Marks it all seen when the user asked.",
            obj_schema({}, []), what_did_i_miss, category="briefing", skill_callable=False))
        register_briefing_tools(self.registry, self.briefing)
        from .cos.headsup import register_headsup_tools
        from .cos.rewind import Rewind, register_rewind_tools

        register_headsup_tools(self.registry, self.headsup)
        from .cos.keydates import register_keydate_tools

        register_keydate_tools(self.registry, self.keydates)
        from .cos.compliance import BusinessCompliance, register_compliance_tools

        # LLC annual report, insurance renewal, estimated tax: worked out from the plan and what the user says
        self.compliance = BusinessCompliance(self.db, self.clock, self.keydates, self.fresh)
        register_compliance_tools(self.registry, self.compliance)
        from .cos.promises import register_promise_tools

        register_promise_tools(self.registry, self.promises)
        self.rewind = Rewind(self.db, self.clock, self.health, self.google, self.fresh, self.brain)
        register_rewind_tools(self.registry, self.rewind)
        from .backup import Backups, backup_files

        cfg = self.settings
        from .roadmap import Roadmap

        self.roadmap = Roadmap(Path(__file__).resolve().parent.parent / "BACKLOG.md", self.db)
        self.briefing.roadmap = self.roadmap  # the morning brief says what the overnight builder shipped
        from .cos.upgrades import UpgradeScout

        # once a week: what the user asked for that nothing handles well -> up to 3 unstarred roadmap suggestions
        self.upgrades = UpgradeScout(self.db, self.clock, self.roadmap.path)
        self.backups = Backups(self.db, Path(cfg.data_dir) / "backups", backup_files(cfg), self.clock)
        from .selfcheck import SelfCheck
        from .servicemap import service_map

        jobs = ("reminders", "gym", "briefing", "checkins", "scout", "wake", "vision", "daily_move", "inbox",
                "curiosity", "vitals", "review", "mindmap_updater", "headsup", "rewind", "backups", "packages",
                "flight", "utilities", "utilitybills", "subscriptions", "awaiting", "lockpin", "lockincl", "habackup",
                # every other loop whose start() is safe to call again (not the voice or audio ones)
                "conditional", "presence", "garmin_sync", "vahub", "taxdocs", "usps", "power", "screens", "milestones",
                "leaveby", "travelcard", "pricewatch", "pagewatch", "missionteams", "programradar", "agenda_radar",
                "nightshift", "flightwatch", "receipts", "netwatch", "claude_watch", "selfcheck", "letters",
                "quarterly", "reportcard", "jobradar")
        # 4 AM: check himself, restart a crashed loop, repair an unreadable setting, report only if something's off
        self.selfcheck = SelfCheck(self.db, self.clock, Path(cfg.data_dir),
                                   services=lambda: service_map(self, self.beats),
                                   jobs=lambda: [(n, getattr(self, n)) for n in jobs if getattr(self, n, None) is not None],
                                   backups=self.backups, notify=self.notifier.notify)
        self.backups.notify = lambda text: self.notifier.notify("note", text, speak=False)
        from .watchdog import Watchdog

        # every 2 min: a crashed loop is restarted and verified; the user hears only about one that couldn't be fixed
        self.watchdog = Watchdog(self.db, self.clock,
                                 lambda: [(n, getattr(self, n)) for n in jobs if getattr(self, n, None) is not None],
                                 notify=self.notifier.notify)
        from .cos.bond import Bond, Mood, register_bond_tools

        self.mood = Mood(self.db, self.clock, self.fresh, self.health, self.headsup)
        self.bond = Bond(self.db, self.clock, self.fresh)
        from .cos.aside import DailyAside

        # one dry line a day on Us, from real data; never with wit off or while something's wrong
        self.aside = DailyAside(self.db, self.clock, self.roadmap, self.fresh, self.mood, self.escalator)
        from .cos.featureday import FeatureOfTheDay

        self.featureday = FeatureOfTheDay(self.db, self.clock, self.roadmap)  # one "Try: …" chip each morning
        from .cos.milestones import Milestones

        async def _say_if_home(text: str) -> None:  # one spoken sentence, only with the user home and outside quiet hours
            if getattr(self.presence, "state", "") == "home" and not self.notifier.quiet():
                await self.voice.say(text)

        # a phase done, the LLC filed, move-in day, a lift PR: marked once on the HUD, in Moments, and out loud
        self.milestones = Milestones(self.db, self.clock, self.bus, self.bond, self.fresh, self.candidacy,
                                     speak=_say_if_home)

        async def _plan_changed(event: Any) -> None:
            await self.milestones.check()

        self.bus.subscribe("freshstart.changed", _plan_changed)
        from .cos.braindump import BrainDump, register_braindump_tools

        self.braindump = BrainDump(self.db, self.clock, self.brain, loops=self.loops, reminders=self.reminders,
                                   workspace=self.workspace, bond=self.bond)
        register_braindump_tools(self.registry, self.braindump)

        async def file_parked(thoughts: list[str]) -> None:  # the focus tunnel's parked thoughts, once it ends
            from .cos.braindump import local_sort

            raw = "\n".join(thoughts)
            out = await self.braindump.save(local_sort(raw) or [{"kind": "note", "text": t} for t in thoughts], raw)
            await self.bus.publish("tasks.changed", {"parked_filed": len(out.get("saved") or [])})

        self.focus.on_parked = file_parked
        self.briefing.mood = self.mood
        self.review.bond, self.review.mood = self.bond, self.mood  # "how we've been" in the Sunday review
        self.briefing.insights = self.insights
        self.briefing.unchecked = self.not_checked
        register_bond_tools(self.registry, self.bond, self.mood)
        from .cos.anniversaries import Anniversaries, register_anniversary_tools

        # a month together, a month at Maple Ave...: said once, on the day, with what actually happened
        self.anniversaries = Anniversaries(self.db, self.clock, self.bond, self.fresh, self.notifier)
        self.bond.anniversaries = self.anniversaries
        self.headsup.anniversaries = self.anniversaries
        register_anniversary_tools(self.registry, self.anniversaries)
        if self.weather.enabled:
            from .integrations.weather import register_weather_tools

            register_weather_tools(self.registry, self.weather)
        def garmin_resolver() -> Any:  # checked per call: a sign-in while Basil is running counts at once
            return garmin_login_factory(self.settings.garmin_email, self.settings.garmin_password,
                                        self.settings.garmin_tokenstore)

        garmin_resolver.resolves = True  # type: ignore[attr-defined]
        register_health_tools(self.registry, self.health, self.workspace, garmin_resolver,
                              garmin_sync=lambda: getattr(self, "garmin_sync", None))
        register_gym_tools(self.registry, self.gym)
        register_cos_tools(self.registry, self.board, self.loops, self.checkins, self.learning, journal=self.undo)
        from .cos.projects import ProjectFiles, register_project_tools

        self.projects = ProjectFiles(self.settings.workspace_dir)  # "start a project file on X"
        register_project_tools(self.registry, self.projects)
        from .cos.bedtime import register_bedtime_tools

        register_bedtime_tools(self.registry, self.db, self.clock, self.google, self.morningplan)
        from .cos.unsubscribe import register_newsletter_tools

        register_newsletter_tools(self.registry, self.newsletters)
        from .cos.decisions import Decisions, register_decision_tools

        self.decisions = Decisions(self.db, self.clock)
        register_decision_tools(self.registry, self.decisions)
        from .cos.lessons import Lessons, register_lesson_tools

        # what worked and what didn't, in the user's words, brought back when a similar situation starts
        self.lessons = Lessons(self.db, self.clock)
        register_lesson_tools(self.registry, self.lessons)
        from .cos.resume import Resume

        # "focus on the LLC" brings back where he stopped: last block, decisions, open loops, next step
        self.focus.resume = Resume(self.db, self.clock, self.decisions, self.loops, self.fresh)
        from .cos.lifts import LiftLog, register_lift_tools

        self.lifts = LiftLog(self.db, self.clock)
        register_lift_tools(self.registry, self.lifts, self._lift_readiness)
        from .cos.strengthtargets import StrengthTargets, register_strength_target_tools

        # strength targets: a one-rep max by a date per lift, with the pace from the lift log
        self.strength_targets = StrengthTargets(self.db, self.clock)
        register_strength_target_tools(self.registry, self.strength_targets)
        from .cos.trainingposts import TrainingPosts, register_trainingpost_tools

        # his real sessions become Acme Coaching post drafts in the workspace; never posted
        self.trainingposts = TrainingPosts(self.lifts, self.workspace)
        register_trainingpost_tools(self.registry, self.trainingposts)
        from .integrations.garmin_strength import GarminStrength, register_garmin_strength_tools
        from .integrations.garmin_sync import GarminSync

        # Garmin's per-set strength data into the lift log ("unlabeled" until the user says the order), and the sync job:
        # every 10 min by day, hourly overnight, every 2 min for 20 min after a new activity, backing off on 429s
        self.garmin_strength = GarminStrength(self.db, self.lifts)
        register_garmin_strength_tools(self.registry, self.garmin_strength)
        self.garmin_sync = GarminSync(db=self.db, health=self.health, strength=self.garmin_strength, clock=self.clock,
                                      login=garmin_resolver, notifier=self.notifier, bus=self.bus,
                                      insights=self.insights, tz=self.settings.timezone or "America/Chicago")
        from .cos.painlog import PainLog, register_pain_tools

        # neck/shoulder ratings and what they tend to follow (sleep, training, rucks, sauna, cold)
        self.pain = PainLog(self.db, self.clock)
        register_pain_tools(self.registry, self.pain)
        from .cos.trials import TrialFunnel, register_trial_tools

        # coaching leads' two-week trials: day 3 check-in, day 10 conversation, on the right days
        self.trials = TrialFunnel(self.db, self.clock)
        self.headsup.trials = self.trials
        register_trial_tools(self.registry, self.trials)
        from .cos.crm import ClientCRM, register_crm_tools

        # coaching clients from lead to alumni, with goals, start dates and the next touchpoint
        self.crm = ClientCRM(self.db, self.clock, self.trials)
        register_crm_tools(self.registry, self.crm)
        from .cos.clientreport import ClientReports, register_client_report_tools

        # a client's month from their gym sessions, as a page the user previews and sends himself
        self.clientreports = ClientReports(self.db, self.clock, self.crm)
        register_client_report_tools(self.registry, self.clientreports)
        from .cos.clientcheckins import ClientCheckins, register_client_checkin_tools

        # The user's Google Form answers (CSV files he downloads) beside the gym log: who to look at this week
        self.clientcheckins = ClientCheckins(Path(self.settings.data_dir) / "checkins", self.clock, self.clientreports)
        register_client_checkin_tools(self.registry, self.clientcheckins)
        from .cos.testimonials import Testimonials, register_testimonial_tools

        # who's at a milestone, the ask drafted for the user to send, and each testimonial with its permission
        self.testimonials = Testimonials(self.db, self.clock, self.clientreports)
        register_testimonial_tools(self.registry, self.testimonials)
        from .cos.season import Season, register_season_tools

        # lacrosse practices and games on the key dates; district paperwork as open loops
        self.season = Season(self.keydates, self.loops, self.clock)
        register_season_tools(self.registry, self.season)
        from .cos.terms import Terms, register_term_tools

        # the coming school term: certification email seen or not, books, the first week's due dates
        real = self.google if getattr(self.google, "name", "") == "google" else None
        self.terms = Terms(self.db, self.clock, self.courses, real)
        self.headsup.terms = self.terms  # type: ignore[attr-defined]
        register_term_tools(self.registry, self.terms)
        from .cos.taxwatch import TaxWatch, register_taxwatch_tools

        # assessment, property tax and insurance renewal amounts from real mail, against the year before
        self.taxwatch = TaxWatch(self.db, self.clock, real)
        self.headsup.taxwatch = self.taxwatch  # type: ignore[attr-defined]
        register_taxwatch_tools(self.registry, self.taxwatch)
        from .cos.howto import register_howto_tools

        # "how do I usually onboard a client?": the steps he repeats, from his own finished tasks
        register_howto_tools(self.registry, self.db)
        from .cos.reportcard import register_reportcard_tools

        # "how did you do this week?": Basil's own counts for seven days, errors included
        register_reportcard_tools(self.registry, self.db, self.clock,
                                  Path(self.settings.data_dir) / "logs" / "basil.log")
        from .cos.pipeline import Pipeline, register_pipeline_tools

        # the lead pipeline: where each conversation came from, trial → client, and the leads going cold
        self.pipeline = Pipeline(self.db, self.clock, self.crm, self.trials)
        register_pipeline_tools(self.registry, self.pipeline)
        from .cos.offer import OfferBuilder, register_offer_tools

        # Acme Coaching's offer page, drafted from the client board, the trial funnel and the user's own words
        self.offer = OfferBuilder(self.db, self.clock, crm=self.crm, trials=self.trials, memory=self.memory,
                                  workspace=self.workspace)
        register_offer_tools(self.registry, self.offer)
        from .cos.vbocbrief import brief as vboc_brief, register_vboc_tools

        register_vboc_tools(self.registry, self.offer)  # one paragraph for Dana; also in that call's meeting prep
        self.meetingprep.vboc = lambda: vboc_brief(self.offer.page())
        from .cos.revenue import CoachingMath, register_revenue_tools

        # coaching revenue math: clients × price − costs, clients each price needs, months to a target (his numbers)
        self.coachingmath = CoachingMath(self.db, crm=self.crm, offer=self.offer)
        register_revenue_tools(self.registry, self.coachingmath)
        from .cos.kpis import KPIs, register_kpi_tools

        # the scorecard: The user's KPIs, Basil's own and his staff's, from real data with a target and a status each
        self.kpis = KPIs(self.db, self.clock, health=self.health, habits=self.habits, candidacy=self.candidacy,
                         crm=self.crm, coursework=self.coursework, loops=self.loops, fresh=self.fresh, tasks=self.board,
                         usage=self.usage, budget=lambda: float(getattr(self.settings, "daily_budget_usd", 0) or 0),
                         selfcheck=self.selfcheck, log_path=Path(self.settings.data_dir) / "logs" / "basil.log")
        register_kpi_tools(self.registry, self.kpis)
        from .cos.protein import ProteinPace

        # training days only: how far logged protein is from the user's own target while dinner is left
        self.protein = ProteinPace(self.db, self.clock, self.kpis._training_days)
        self.headsup.extras.append(self.protein.heads_up)
        from .cos.missions import Missions, register_mission_tools

        # The user's ambitions as missions, each with a status computed from the same real data as the scorecard
        self.missions = Missions(self.db, self.clock, candidacy=self.candidacy, crm=self.crm, fresh=self.fresh,
                                 kpis=self.kpis, google=self.google,
                                 seeds=None if self.settings.sample_data else [])
        if self.flags.is_on("23-strength-targets"):
            self.missions.strength_targets = self.strength_targets  # lift targets and pace on the Strength card
        if self.flags.is_on("23-va-mission"):
            self.missions.va = self.vahub  # the VA benefits mission, measured from the VA hub
        register_mission_tools(self.registry, self.missions)
        from .cos.monthlyletter import MonthlyLetter, register_letter_tools

        # the monthly letter: last month across every mission, from the missions' own daily history
        self.letters = MonthlyLetter(self.db, self.clock, self.missions, notify=self.notifier.notify,
                                     brain=self.brain)  # drafts in his own voice when the local brain is up
        register_letter_tools(self.registry, self.letters)
        from .cos.premortem import PreMortems, register_premortem_tools

        # before a big decision: how it could fail across his missions, dated tripwires, what to check first
        self.premortems = PreMortems(self.db, self.clock, self.missions, getattr(self, "decisions", None),
                                     getattr(self, "opmanual", None), getattr(self, "lessons", None))
        register_premortem_tools(self.registry, self.premortems)
        from .cos.quarterly import QuarterlyReset, register_quarterly_tools

        # the quarter's retro from real data, and next quarter's targets carried from measured pace
        self.quarterly = QuarterlyReset(self.missions, self.clock, getattr(self, "decisions", None),
                                        getattr(self, "lessons", None), self.db, self.notifier.notify)
        register_quarterly_tools(self.registry, self.quarterly)
        from .cos.housefund import HouseFund, register_housefund_tools

        # house repair spending against his set-aside: a running total from his own figures
        register_housefund_tools(self.registry, HouseFund(self.db, self.clock))
        from .cos.endorsements import Endorsements, register_endorsement_tools

        # school board endorsements: who could, who was asked and when, who answered; drafts only
        register_endorsement_tools(self.registry, Endorsements(self.db, self.clock))
        from .cos.reportcard import WeeklyCard

        self.reportcard = WeeklyCard(self.db, self.clock, Path(self.settings.data_dir) / "logs" / "basil.log",
                                     self.notifier.notify)
        from .cos.odds import register_odds_tools

        register_odds_tools(self.registry, self.db, self.clock, self.missions)  # odds per milestone at his pace
        from .cos.statusflips import StatusFlips

        # a mission's status flipping (on track -> behind -> at risk, or back): one heads-up with the numbers
        self.statusflips = StatusFlips(self.db, self.missions)
        self.headsup.extras.append(lambda now: self.statusflips.heads_up(now))
        from .cos.horizon import Horizon

        # the next 90 days on one timeline: mission milestones, key dates, trips (the Plan page)
        self.horizon = Horizon(self.missions, self.keydates, self.google, self.clock)
        from .cos.receipts import Receipts, register_receipt_tools

        # "50 signatures by Sunday": after his yes, the real count the morning after the deadline, no guilt
        self.receipts = Receipts(self.db, self.clock, self.missions,
                                 notify=lambda text: self.notifier.notify("receipt", text), bus=self.bus)
        register_receipt_tools(self.registry, self.receipts)
        from .cos.welcome import WelcomeHome

        def move_in_day() -> Any:  # the "move-in day" milestone on the Maple Ave mission
            from datetime import date as _date

            for m in self.missions.board(include_inactive=True).get("missions", []):
                dates = m.get("dates") or []
                for d in dates if isinstance(dates, list) else [dates]:
                    if isinstance(d, dict) and "move" in str(d.get("what", "")).lower():
                        return _date.fromisoformat(str(d.get("date"))[:10])
            return None

        def built_while_out() -> int:  # changelog entries shipped since he left (the armed state says when)
            import re as _re

            left = str((self.welcome.armed() or {}).get("left_at") or "")
            path = Path(__file__).resolve().parent.parent / "CHANGELOG_AUTO.md"
            if not left or not path.is_file():
                return 0
            stamps = _re.findall(r"^### (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) · BUILD · .* · shipped$",
                                 path.read_text(encoding="utf-8"), _re.M)
            return sum(1 for s in stamps if s.replace(" ", "T") >= left)

        from .cos.installplan import InstallPlan

        # The user (Nov 28): as packages come in, the order to install the Black Friday gear in, ready-next first
        self.installplan = InstallPlan(self.db, self.packages, notify=lambda text: self.notifier.notify("package", text))

        # The user, leaving for Thanksgiving (Nov 28): "Make a surprise in basil for me when I get home"
        self.welcome = WelcomeHome(self.db, self.clock, say=lambda text: self.voice.say(text), spotify=self.spotify,
                                   bus=self.bus, quiet_fn=lambda: self.voice.soft(), move_in=move_in_day,
                                   built=built_while_out)
        from .cos.moonshot import Moonshot, register_moonshot_tools

        self.moonshot = Moonshot(self.db, self.missions, self.brain)  # one sentence → a mission draft for his yes
        register_moonshot_tools(self.registry, self.moonshot)
        from .cos.warcouncil import WarCouncil, register_council_tools

        # the weekly war council: missions reviewed in code, three bets, proposed blocks; one model call a week
        self.warcouncil = WarCouncil(self.db, self.clock, self.missions, brain=self.brain, google=self.google)
        register_council_tools(self.registry, self.warcouncil)
        from .cos.sinceslept import SinceYouSlept

        # "since you slept": a 10 PM baseline of every mission, the morning band of what moved; plain code
        self.sinceslept = SinceYouSlept(self.db, self.clock, self.missions, getattr(self, "nightshift", None))
        self.headsup.sinceslept = self.sinceslept  # type: ignore[attr-defined]  # heads-up rounds take the 10 PM baseline
        from .cos.people import SEED as SAMPLE_PEOPLE
        from .cos.people import People, register_people_tools

        self.people = People(self.db, self.clock, seed=SAMPLE_PEOPLE if self.settings.sample_data else ())  # birthdays, gift ideas, last talked; nudges only if the user asks
        register_people_tools(self.registry, self.people)
        from .cos.whois import WhoIs

        self.inbox.who_fn = WhoIs(self.db)  # "mom", "coaching lead", "VA" beside each email's summary
        from .cos.familyrhythm import FamilyRhythm, register_family_rhythm_tools

        # Sam, Pat and Nia: dates, the last real conversation, a next touch only from the user's own notes
        register_family_rhythm_tools(self.registry, FamilyRhythm(self.people))
        self.headsup.people = self.people
        self.briefing.missions = self.missions  # the morning brief opens with today's one move per mission
        from .cos.sigsprint import SignatureSprint, register_sprint_tools

        register_sprint_tools(self.registry, self.candidacy, self.clock)  # where/when signatures come fastest
        self.sigsprint = SignatureSprint(self.candidacy, self.clock)  # "where should I get signatures?" by voice
        from .cos.warroom import WarRoom, register_warroom_tools

        # the campaign on one readout: filing, signatures, volunteers, issues, dates, the next three moves
        self.warroom = WarRoom(self.candidacy, self.supporters, self.keydates, self.missions,
                               getattr(self, "voter_talks", None))
        register_warroom_tools(self.registry, self.warroom)
        from .cos.forumprep import ForumPrep, register_forum_tools

        # forum and debate prep: likely questions from his voter talks, answers timed and tightened, no model call
        self.forumprep = ForumPrep(self.db, self.clock, getattr(self, "voter_talks", None),
                                   busy_fn=lambda: bool(self.confirmations.list_pending()))
        register_forum_tools(self.registry, self.forumprep)
        from .cos.network import NetworkMap, register_network_tools

        # who can help each mission, when he last talked to them, the next ask: from records he already keeps
        self.network = NetworkMap(self.clock, self.supporters, getattr(self, "voter_talks", None),
                                  getattr(self, "crm", None), getattr(self, "people", None))
        register_network_tools(self.registry, self.network)
        from .cos.scans import register_scan_tools

        register_scan_tools(self.registry)  # a scanned page's kind, dates, due date, amounts and total, in code
        from .cos.doingnow import DoingNow, register_doing_tools

        # "what are you doing right now?": staff, watches, overnight builder, local brain, each with why and cost
        self.doingnow = DoingNow(self, Path(__file__).resolve().parent.parent / "data" / "overnight.lock")
        register_doing_tools(self.registry, self.doingnow)
        from .cos.onething import OneThing

        self.onething = OneThing(self.missions, self.focus)  # "what's the one thing?" + a 25-minute focus start
        from .cos.weekplan import WeekPlan, register_weekplan_tools

        # "Basil, plan my week": missions, training and family holds from the real calendar, each waiting for a yes
        self.weekplan = WeekPlan(self.db, self.clock, self.google, missions=self.missions, people=self.people,
                                 keydates=self.keydates, registry=self.registry)
        self.weekplan.manual = self.opmanual  # type: ignore[attr-defined]  # the plan is checked against his manual
        register_weekplan_tools(self.registry, self.weekplan)
        self.weekplan.council = self.warcouncil  # type: ignore[attr-defined]  # war council bets the user took go first
        if self.flags.is_on("23-recovery-aware-week"):
            from .cos.recoveryweek import RecoveryWeek

            # training holds go on his best-recovery weekdays, from his own readiness history
            self.weekplan.recovery = RecoveryWeek(self.db, self.clock)  # type: ignore[attr-defined]
        # the energy map's hours place the week's training and deep-work holds, and the weekend's step
        self.weekplan.energy = self.weekend.energy = self.energymap  # type: ignore[attr-defined]
        from .cos.councilwalk import CouncilWalk

        # "Basil, war council": the weekly review out loud, one bet at a time (yes / change it / skip)
        self.council_walk = CouncilWalk(self.warcouncil, busy_fn=lambda: bool(self.confirmations.list_pending()))
        from .cos.missionhours import MissionHours

        # "where did my hours go?": focus blocks and past events this week credited to missions, against the plan
        self.missionhours = MissionHours(self.db, self.clock, self.missions, focus=self.focus, google=self.google,
                                         weekplan=self.weekplan)
        from .cos.hourtrade import HourTrade, register_hourtrade_tools

        # "do my missions fit this week?": owed plan hours vs free time left; when two compete, the user picks the winner
        self.hourtrade = HourTrade(self.db, self.clock, self.missions, self.missionhours.week, google=self.google,
                                   decisions=getattr(self, "decisions", None))
        register_hourtrade_tools(self.registry, self.hourtrade)
        from .cos.missionthreads import MissionThreads, register_mission_threads_tools

        # "campaign threads": mail, upcoming events and people filed under the mission they serve (read-only)
        self.missionthreads = MissionThreads(self.inbox, self.clock, self.missionhours._active, google=self.google)
        register_mission_threads_tools(self.registry, self.missionthreads)
        from .cos.missionteams import MissionTeams, register_mission_teams_tools

        # mission teams: a staff lead, a weekly deliverable and a hard monthly budget per mission (spend from the ledger)
        self.missionteams = MissionTeams(self.db, self.clock, self.staff, self.missionhours._active,
                                         enabled=lambda: self.flags.is_on("23-mission-teams"))
        register_mission_teams_tools(self.registry, self.missionteams)
        from .cos.caldefense import CalendarDefense, register_caldefense_tools

        # calendar defense: something landing on an accepted mission block is a heads-up with the next free slot
        self.caldefense = CalendarDefense(self.clock, google=self.google, weekplan=self.weekplan)
        register_caldefense_tools(self.registry, self.caldefense)
        self.headsup.extras.append(
            lambda now: self.caldefense.heads_up(now) if self.flags.is_on("23-calendar-defense") else [])
        from .cos.weekwent import WeekWent, register_weekwent_tools

        # "where did my week go?": hours by area (missions, work, family, sleep) against the plan and his usual night
        self.weekwent = WeekWent(self.db, self.clock, self.missionhours, google=self.google)
        register_weekwent_tools(self.registry, self.weekwent)
        from .cos.eventsradar import EventsRadar, register_events_radar_tools

        # "local events": public local iCal feeds matched to missions (where clients or voters gather)
        self.eventsradar = EventsRadar(self.db, self.clock, google=self.google)
        register_events_radar_tools(self.registry, self.eventsradar)
        self.headsup.extras.append(
            lambda now: self.eventsradar.heads_up(now) if self.flags.is_on("23-local-events-radar") else [])
        from .cos.newsradar import NewsRadar, register_news_radar_tools

        # local stories on schools, fitness and veterans programs that touch a mission, one line a day at most
        self.newsradar = NewsRadar(self.db, self.clock)
        register_news_radar_tools(self.registry, self.newsradar)
        self.headsup.extras.append(
            lambda now: self.newsradar.heads_up(now) if self.flags.is_on("23-news-radar") else [])
        from .cos.reading import Reading, register_reading_tools

        # reading into knowledge: articles the user pastes, summarized from their own sentences and filed by mission
        self.reading = Reading(self.db, self.clock)
        register_reading_tools(self.registry, self.reading)
        from .cos.archive import Archive, register_archive_tools

        # ask the archive: one question across mail, notes, conversations, documents and decisions, with citations
        from .tools.documents import search as vault_search

        self.archive = Archive(self.db, self.memory, self.convo_search, self.reading, self.decisions,
                               vault=lambda q: vault_search(self.workspace, q, 3, self.db)["matches"])
        register_archive_tools(self.registry, self.archive)
        from .cos.callnotes import CallNotes, register_callnotes_tools

        # call notes into missions: a call's summary and action items filed under the mission (loops for each action)
        self.callnotes = CallNotes(self.db, self.clock, self.loops)
        register_callnotes_tools(self.registry, self.callnotes)
        from .cos.housestatus import register_house_status_tools

        # "Basil, house": one read-only sentence, anything unusual first (honest "not connected" until HA is live)
        register_house_status_tools(self.registry, self.hardware)
        from .cos.capmap import CapabilityMap, register_capability_map_tools

        # "what can you do for the campaign?": shipped features with their Try phrases, grouped by mission
        self.capmap = CapabilityMap(Path(__file__).resolve().parent.parent / "CHANGELOG_AUTO.md")
        register_capability_map_tools(self.registry, self.capmap)
        from .cos.evolution import Evolution, register_evolution_tools

        # "how have you changed?": night by night, before and after (tests, asks, upgrades), from the changelog
        self.evolution = Evolution(Path(__file__).resolve().parent.parent / "CHANGELOG_AUTO.md",
                                   nightly_fn=self.roadmap._nightly)
        register_evolution_tools(self.registry, self.evolution)
        from .cos.leading import Leading, register_leading_tools

        # "leading indicators": each mission's inputs (talks, outings, trials, sets) this week vs last, facts only
        # plus meetings per mission from the real calendar, filed like "where did my hours go?"
        self.leading = Leading(self.db, self.clock, google=self.google, missions=self.missionhours._active)
        register_leading_tools(self.registry, self.leading)
        from .cos.momentum import Momentum

        self.missions.momentum = Momentum(self.db, self.clock, self.leading, self.focus)  # the cards' trend arrows
        from .cos.whatif import WhatIf, register_whatif_tools

        # "Greenheck 2nd shift vs YMCA plus coaching": both options side by side from the user's numbers (facts, no pick)
        self.whatif = WhatIf(self.db, self.missionhours, self.clock)  # sleep rows aim at his usual Garmin night
        register_whatif_tools(self.registry, self.whatif)
        from .cos.captainslog import CaptainsLog

        # the captain's log: five lines a day at 10 PM from Basil's own stores, plain templates, searchable
        self.captainslog = CaptainsLog(self.db, self.clock, self.missions, kpis=self.kpis, focus=self.focus,
                                       decisions=self.decisions, nightshift=getattr(self, "nightshift", None))
        self.headsup.captainslog = self.captainslog  # type: ignore[attr-defined]  # written on the 10 PM round
        from .cos.journal import MissionJournal, register_journal_tools

        # each mission's running journal: decisions about it, plus each day's win or setback from the captain's log
        self.journal = MissionJournal(self.captainslog, self.decisions, self.db, self.clock.now().tzinfo)
        self.journal.calls = self.callnotes  # each filed call shows in its mission's journal
        register_journal_tools(self.registry, self.journal)
        from .cos.dossier import Dossier, register_dossier_tools

        # "what do you know about Dana?": everything Basil holds on someone, each part with its source
        self.dossier = Dossier(self.memory, self.people, self.loops, self.board, self.decisions, self.mindmap,
                               self.google, self.clock)
        register_dossier_tools(self.registry, self.dossier)
        from .cos.lifegraph import LifeGraph, register_lifegraph_tools, set_own_name

        # "how is Dana connected?": people, clients, missions, open loops and decisions linked, each link with why
        self.lifegraph = LifeGraph(self.people, self.missions, self.loops, self.decisions, self.crm,
                                   self.projects, self.house_manual)
        register_lifegraph_tools(self.registry, self.lifegraph)
        set_own_name(self.settings.user_name)
        self.dossier.graph = self.lifegraph  # the dossier card's "connected to" row
        from .cos.contradictions import Contradictions

        # key dates, calendar and mission deadlines that disagree: both sources in heads-up, once
        self.headsup.contradictions = Contradictions(self.db, self.keydates, self.missions, self.google)
        from .census import FirstCensus

        self.headsup.census = FirstCensus(self.db, self.settings)  # one line, the day Home Assistant first answers
        from .memory.glossary import Glossary, register_glossary_tools

        # The user's acronyms and names: meanings in live context, spelled out in summaries, said his way
        self.glossary = Glossary(self.db)
        register_glossary_tools(self.registry, self.glossary)
        self.tts.pronounce = self.glossary.pronunciations
        from .cos.giftradar import GiftRadar, register_gift_tools

        # the last day a shipped gift still makes a birthday, from the user's own delivery times
        self.giftradar = GiftRadar(self.people, self.db, self.clock)
        self.headsup.giftradar = self.giftradar
        register_gift_tools(self.registry, self.giftradar)
        from .cos.chains import Chains, register_chain_tools

        self.chains = Chains(self.db, self.clock, self.fresh, self.loops)  # license: JF letter → FR check → DMV
        register_chain_tools(self.registry, self.chains)
        register_scout_tools(self.registry, self.scout)
        from .cos.fresh_start import register_fresh_start_tools

        register_fresh_start_tools(self.registry, self.fresh)
        from .cos.inbox import register_inbox_tools

        register_inbox_tools(self.registry, self.inbox)
        from .memory.curiosity import register_curiosity_tools

        register_curiosity_tools(self.registry, self.curiosity)
        from .cos.habits import register_habit_tools

        register_habit_tools(self.registry, self.habits)
        from .cos.review import register_review_tools

        register_review_tools(self.registry, self.review)
        self.presence.register_tools(self.registry)
        from . import protocols

        self.protocol_hooks = {"briefing": lambda: self.briefing.run(speak=True)}
        from .cos.myprotocols import MyProtocols

        # The user's own named protocols: safe steps only (lights, modes, timers, focus, briefing, music), journaled
        self.myprotocols = MyProtocols(self.db, self.clock, self.hardware.home, self.undo, self.focus, self.reminders,
                                       self.protocol_hooks)
        protocols.register_tools(self.registry, self.hardware.home, self.clock, self.bus, self.protocol_hooks,
                                 journal=self.undo, skip=("training",) if self.generic else ())

        from .cos.scenes import Scenes

        # "make the living room cozy": lights only, never locks or the garage; saved scenes by the user's names
        self.scenes = Scenes(self.db, self.hardware.home, self.undo,
                             simulated=bool(getattr(self.hardware, "simulated", False)))

        from .cos.guest import GuestMode

        # "we have company": the shared screens show only time and weather, company lights on; the user's requests only
        self.guest = GuestMode(self.db, self.bus, self.clock, self.scenes)

        from .cos.instant import Instant

        # the everyday commands (time, timers, reminders, tasks, lights, thermostat) in code, under 300 ms
        self.instant = Instant(self.clock, self.db, self.reminders, self.board, self.hardware.home, self.undo,
                               mode_fn=lambda: self.hardware.mode)
        self.instant.memory = self.memory
        from .cos.skillwriter import SkillWriter

        # three days of the same house settings by hand: a pending skill that does them, for the user to approve
        self.skillwriter = SkillWriter(self.db, self.skills, self.notifier,
                                       enabled=lambda: self.flags.is_on("23-skill-writer"))
        self.instant.extras.append(self.bluetooth.instant)  # "what's on Bluetooth?", "turn Bluetooth off"
        # "surround sound on/off", "play the music everywhere": ahead of Spotify, whose "play …" would search for it
        self.instant.extras.append(self.surround.instant)
        self.instant.extras.append(self.spotify.instant)  # "what's playing", "play my lifting playlist", "next song"
        self.instant.extras.append(self.driving.instant)  # "I'm driving", "I'm parked"
        self.instant.extras.append(self.netwatch.instant)  # "is the internet down?"
        self.instant.extras.append(self.waiting.instant)  # "what am I waiting on?"

        async def archive_instant(t: str, person: bool) -> Any:  # "search everything for the ZWA-2"
            return await self.archive.instant(t, person) if self.flags.is_on("23-ask-the-archive") else None

        self.instant.extras.append(archive_instant)

        async def board_record_instant(t: str, person: bool) -> Any:  # "how did Jones vote on the budget?"
            return await self.board_record.instant(t, person) if self.flags.is_on("23-board-record-tracker") else None

        self.instant.extras.append(board_record_instant)

        async def strength_instant(t: str, person: bool) -> Any:  # "how's my bench target?"
            return await self.strength_targets.instant(t, person) if self.flags.is_on("23-strength-targets") else None

        self.instant.extras.append(strength_instant)
        self.instant.extras.append(self.clientcheckins.instant)  # "how are my client check-ins?"
        self.instant.extras.append(self.testimonials.instant)  # "who should I ask for a testimonial?"
        self.instant.extras.append(self.taxwatch.instant)  # "how's my insurance renewal?", "my property taxes"
        self.instant.extras.append(self.terms.instant)  # "term checklist", "I got my books"
        self.instant.extras.append(self.season.instant)  # "what's the lacrosse schedule?", "lacrosse paperwork"
        self.instant.extras.append(self.house_manual.instant)  # "the furnace filter is 16x25x1", "where's the shutoff?"
        self.instant.extras.append(self.walkthrough.instant)  # "what were the move-in meter readings?"
        from .cos.endofday import EndOfDay

        # "shut down my day": what got done, what's first tomorrow; only when asked
        self.instant.extras.append(
            EndOfDay(self.db, self.clock, self.reminders, self.google, self.captainslog).instant)
        self.instant.extras.append(self.pain.instant)  # "log a sauna", "what does sauna do for my sleep?"
        self.instant.extras.append(self.protein.instant)  # "my protein target is 180", "how's my protein?"
        from .cos.housestatus import house_instant

        self.instant.extras.append(house_instant(self.hardware))  # "Basil, house": read-only, one breath, no model
        self.instant.extras.append(self.capmap.instant)  # "what can you do for the campaign?": the map, in code
        self.instant.extras.append(self.evolution.instant)  # "how have you changed?": before and after, in code
        self.instant.extras.append(self.leading.instant)  # "leading indicators", "log 3 doors knocked"
        from .cos.campaignmoney import CampaignMoney, register_campaign_money_tools

        self.campaignmoney = CampaignMoney(self.db, self.clock)  # the race's money, against the $2,500 exemption
        register_campaign_money_tools(self.registry, self.campaignmoney)
        self.campaignmoney.scans = self.scans.store  # "log that receipt for the campaign"
        self.instant.extras.append(self.campaignmoney.instant)  # "log a $50 campaign donation from Pat"
        self.headsup.extras.append(self.campaignmoney.heads_up)  # one line, only once the total is near it
        from .cos.demos import Demos

        self.instant.extras.append(Demos(self).instant)  # "my operating manual", "my odds": read-only, in code

        async def protocol_runner(text: str) -> str | None:
            if protocols.is_status_request(text):  # "Basil, status": an instant readout, no model call
                return await self.status_report()
            if self.flags.is_on("23-instant-commands"):
                from .cos.hold import PERSON as _instant_person, REQUEST_SOURCE as _instant_source

                quick = await self.instant.answer(text, person=_instant_source.get() in _instant_person)
                if quick:
                    return quick
            if self.flags.is_on("23-call-notes-into-missions"):  # "call notes: talked to Dana, she'll send …"
                from .cos.hold import PERSON as _cn_person, REQUEST_SOURCE as _cn_source

                filed = await self.callnotes.instant(text, _cn_source.get() in _cn_person)
                if filed:
                    return filed[0]
            if self.flags.is_on("23-lead-pipeline"):
                from .cos.hold import PERSON as _lead_person, REQUEST_SOURCE as _lead_source

                if _lead_source.get() in _lead_person:  # "talked to Mike at the YMCA about coaching, follow up Tuesday"
                    captured = self.pipeline.capture(text)
                    if captured:
                        return self.pipeline.spoken(captured)
            if protocols.is_next_move_request(text) and self.fresh.available:  # "what's next?": instant
                return self.daily_move.text() or "Nothing left on the Fresh Start plan. Enjoy it."
            if protocols.is_acknowledgement(text) and self.escalator.open:
                n = self.escalator.acknowledge()
                return f"Understood. I'll stop chasing {'that alert' if n == 1 else f'those {n} alerts'}."
            walk = getattr(self, "inbox_walk", None)
            if walk is not None:  # "go through my inbox": Needs you one step at a time (approve/skip/later/read it)
                from .cos.hold import REQUEST_SOURCE

                walked = await walk.answer(text, REQUEST_SOURCE.get())
                if walked:
                    return walked
            cwalk = getattr(self, "council_walk", None)
            if cwalk is not None and self.flags.is_on("23-war-council-by-voice"):  # the council, one bet at a time
                from .cos.hold import REQUEST_SOURCE as _council_source

                counciled = await cwalk.answer(text, _council_source.get())
                if counciled:
                    return counciled
            prep = getattr(self, "forumprep", None)
            if prep is not None and self.flags.is_on("23-forum-and-debate-prep"):  # "Basil, forum prep": a drill
                from .cos.hold import REQUEST_SOURCE as _prep_source

                drilled = prep.answer(text, _prep_source.get())
                if drilled:
                    return drilled
            player = getattr(self, "briefing_player", None)
            if player is not None:  # after a spoken briefing: "next", "skip to health", "back"
                from .cos.hold import REQUEST_SOURCE

                chapter = player.answer(text, REQUEST_SOURCE.get())
                if chapter:
                    return chapter
            from .undo import is_undo_request

            if is_undo_request(text):  # "Basil, undo that": instant, offline, never unlocks or opens
                return (await self.undo.undo())["text"]
            from .roadmap import is_debrief_request

            if is_debrief_request(text):  # "what did you build last night?": the debrief, straight from the log
                said = self.roadmap.debrief_line(self.clock.now().replace(tzinfo=None),
                                                 name=self.settings.display_name)
                if said:
                    return said
            guest = getattr(self, "guest", None)
            if guest is not None and self.flags.is_on("23-guest-protocol"):  # "we have company" (the user only)
                from .cos.hold import REQUEST_SOURCE as _guest_source

                curtained = await guest.answer(text, _guest_source.get())
                if curtained:
                    return curtained
            wall = getattr(self, "wall", None)
            if wall is not None:  # "put the plan on the wall": the stations show it for five minutes (the user only)
                from .cos.hold import REQUEST_SOURCE

                walled = await wall.answer(text, REQUEST_SOURCE.get())
                if walled:
                    return walled
            dossier = getattr(self, "dossier", None)
            if dossier is not None:  # "what do you know about Dana?": instant, from Basil's own records
                from .cos.dossier import dossier_request, spoken as dossier_spoken

                subject = dossier_request(text)
                if subject:
                    found = dossier.gather(subject)
                    # only someone or something Basil tracks (a people card or a mind-map node); a general question
                    # ("tell me about the Roman empire") or nothing on file goes to the brain
                    if {"people", "mind map"} & set(found["sources"]):
                        return dossier_spoken(found)
            lifegraph = getattr(self, "lifegraph", None)
            if lifegraph is not None:  # "how is Dana connected?": instant, from the life graph
                from .cos.lifegraph import graph_request, spoken as graph_spoken

                subject = graph_request(text)
                if subject:
                    linked = lifegraph.around(subject)
                    if linked["center"] is not None:  # nothing by that name goes to the brain
                        return graph_spoken(linked)
            from .showme import show_request

            shown = show_request(text)
            if shown is not None:  # "show me the plan": only the screen that asked switches
                from .voice.pipeline import CURRENT_CLIENT

                page, reply = shown
                await self.bus.publish("hud.navigate", {"tab": page, "client": CURRENT_CLIENT.get()})
                return reply
            from .voice import speed as voice_speed

            paced = voice_speed.answer(self.db, self.tts, text)  # "talk faster", "slow down", "normal speed"
            if paced:
                return paced
            from .voice.latency import asks_about_speed

            if asks_about_speed(text):  # "why are you so slow?": the measured answer, no model call
                return self.voice_latency.summary()["line"]
            pc = getattr(self, "pc", None)
            if pc is not None:  # "lock my computer", "pause the music", "hands off my computer": instant
                from .cos.hold import REQUEST_SOURCE
                from .pc import fast_path as pc_fast

                done = await pc_fast(pc, text, REQUEST_SOURCE.get())
                if done:
                    return done
            diag = getattr(self, "diagnostics", None)
            if diag is not None:
                from .cos.diagnostics import is_request as is_diagnostics

                if is_diagnostics(text):  # "run diagnostics": the readout, and the asking screen opens Systems
                    from .voice.pipeline import CURRENT_CLIENT

                    await self.bus.publish("hud.navigate", {"tab": "Systems", "client": CURRENT_CLIENT.get()})
                    return diag.spoken()
            watcher = getattr(self, "mailwatch", None)
            if watcher is not None:  # "tell me when Dana replies": a one-shot watch on real mail
                watching = watcher.answer(text)
                if watching:
                    return watching
            mailvoice = getattr(self, "mailvoice", None)
            if mailvoice is not None:  # "learn how I write", "what's my email style?": counted from sent mail
                styled = await mailvoice.answer(text)
                if styled:
                    return styled
            morning = getattr(self, "morningplan", None)
            if morning is not None: # "my shower takes 15 minutes" (before leave-by: "shower" is not a place)
                planned = await morning.answer(text)
                if planned:
                    return planned
            leaveby = getattr(self, "leaveby", None)
            if leaveby is not None:  # "Northside High is 12 minutes away": saved for leave-by times
                taught = await leaveby.answer(text)
                if taught:
                    return taught
            missions = getattr(self, "missions", None)
            if missions is not None:  # "how's the campaign?", "full report": numbers first, offline, no model call
                from .cos.missions import voice_request
                if voice_request(text) is not None:
                    await missions.refresh_calendar()  # cached; lets a training move name today's free time
                said = missions.answer(text)
                if said:
                    return said
            slept = getattr(self, "sinceslept", None)
            if slept is not None and self.flags.is_on("23-since-you-slept"):  # "what moved overnight?": instant
                slept_said = slept.answer(text)
                if slept_said:
                    return slept_said
            hours = getattr(self, "missionhours", None)
            if hours is not None and self.flags.is_on("23-hours-into-missions"):  # "where did my hours go?"
                hours_said = await hours.answer(text)
                if hours_said:
                    return hours_said
            trade = getattr(self, "hourtrade", None)
            if trade is not None and self.flags.is_on("23-missions-compete-for-hours"):  # "which mission wins?"
                trade_said = await trade.answer(text)
                if trade_said:
                    return trade_said
            threads = getattr(self, "missionthreads", None)
            if threads is not None and self.flags.is_on("23-inbox-into-missions"):  # "campaign threads"
                threads_said = await threads.answer(text, self.missions.find)
                if threads_said:
                    return threads_said
            defense = getattr(self, "caldefense", None)
            if defense is not None and self.flags.is_on("23-calendar-defense"):  # "are my mission blocks safe?"
                defense_said = await defense.answer(text)
                if defense_said:
                    return defense_said
            went = getattr(self, "weekwent", None)
            if went is not None and self.flags.is_on("23-where-the-week-went"):  # "where did my week go?"
                went_said = await went.answer(text)
                if went_said:
                    return went_said
            mt = getattr(self, "missionteams", None)
            if mt is not None and self.flags.is_on("23-mission-teams"):  # "Basil, mission teams"
                mt_said = mt.answer(text)
                if mt_said:
                    return mt_said
            pw = getattr(self, "pagewatch", None)
            if pw is not None and self.flags.is_on("23-watch-any-page"):  # "what pages are you watching?"
                pw_said = pw.answer(text)
                if pw_said:
                    return pw_said
            radar = getattr(self, "eventsradar", None)
            if radar is not None and self.flags.is_on("23-local-events-radar"):  # "Basil, local events"
                radar_said = await radar.answer(text)
                if radar_said:
                    return radar_said
            energy = getattr(self, "energymap", None)
            if energy is not None:  # "Basil, energy map" / "when am I at my best?"
                energy_said = energy.answer(text)
                if energy_said:
                    return energy_said
            pain = getattr(self, "pain", None)
            if pain is not None:  # "Basil, injury watch" / "am I overdoing it?"
                pain_said = pain.answer(text)
                if pain_said:
                    return pain_said
            privacy = getattr(self, "privacy", None)
            if privacy is not None:  # "Basil, what do you keep about me?" / "what leaves this PC?"
                privacy_said = privacy.answer(text)
                if privacy_said:
                    return privacy_said
            news = getattr(self, "newsradar", None)
            if news is not None:  # "Basil, mission news"
                news_said = await news.answer(text)
                if news_said:
                    return news_said
            rewind = getattr(self, "rewind", None)
            if rewind is not None:  # "Basil, today's highlights"
                highlights_said = await rewind.answer(text)
                if highlights_said:
                    return highlights_said
            steptimes = getattr(self, "steptimes", None)
            if steptimes is not None:  # "how good are my time estimates?"
                times_said = steptimes.answer(text)
                if times_said:
                    return times_said
            subs = getattr(self, "subscriptions", None)
            if subs is not None:  # "what subscriptions do I have?": from receipt mail
                subs_said = await subs.answer(text)
                if subs_said:
                    return subs_said
            bills = getattr(self, "utilitybills", None)
            if bills is not None:  # "Basil, how are my utility bills?"
                bills_said = bills.answer(text)
                if bills_said:
                    return bills_said
            clog = getattr(self, "captainslog", None)
            if clog is not None and self.flags.is_on("23-captain-s-log"):  # "what did I do last Tuesday?"
                clog_said = clog.answer(text)
                if clog_said:
                    return clog_said
            council = getattr(self, "warcouncil", None)
            if council is not None:  # "Basil, war council": this week's, cached; at most one model call a week
                from .cos.warcouncil import is_council_request
                if is_council_request(text):
                    return council.spoken(await council.hold())
            room = getattr(self, "warroom", None)
            if room is not None and self.flags.is_on("23-campaign-war-room"):  # "Basil, war room": instant, offline
                from .cos.warroom import is_request as _war_room_request

                if _war_room_request(text):
                    return room.spoken()
            net = getattr(self, "network", None)
            if net is not None and self.flags.is_on("23-network-map-for-the-missions"):  # "who can help with coaching?"
                from .cos.network import parse_request as _network_request

                asked_net = _network_request(text)
                if asked_net:
                    return net.spoken(asked_net[1])
                from .cos.hold import PERSON as _ask_person, REQUEST_SOURCE as _ask_source
                from .cos.network import parse_draft as _ask_draft, spoken_draft as _say_draft

                asked_draft = _ask_draft(text)  # "draft the ask for Sam": plain code, nothing sent
                if asked_draft and _ask_source.get() in _ask_person:
                    drafted = _say_draft(net, asked_draft)
                    if drafted:
                        return drafted
            sigsprint = getattr(self, "sigsprint", None)
            if sigsprint is not None:  # "where should I get signatures?": his own log, instant, no model call
                sprint_said = sigsprint.answer(text)
                if sprint_said:
                    return sprint_said
            shift = getattr(self, "nightshift", None)
            if shift is not None:  # "night shift: <job>" queues; "what did the night shift do?": instant, no model
                from .cos.hold import PERSON as _shift_person, REQUEST_SOURCE as _shift_source

                shift_said = shift.answer(text, _shift_source.get() in _shift_person)
                if shift_said:
                    return shift_said
            factory = getattr(self, "draftfactory", None)
            if factory is not None:  # "draft a campaign flyer about …": one model call, saved to the workspace
                from .cos.draftfactory import parse_request as _draft_request, spoken as _draft_spoken
                from .cos.hold import PERSON as _draft_person, REQUEST_SOURCE as _draft_source

                asked = _draft_request(text)
                if asked and _draft_source.get() in _draft_person:
                    return _draft_spoken(await factory.make(*asked))
            ladder = getattr(self, "ladder", None)
            if ladder is not None:  # "reminders: just do it", "what can you do on your own?": instant, no model call
                from .cos.hold import REQUEST_SOURCE as _ladder_source

                ladder_said = ladder.answer(text, str(_ladder_source.get() or ""))
                if ladder_said:
                    return ladder_said
            radar = getattr(self, "programradar", None)
            if radar is not None:  # "any new programs for the business?": last weekly check, instant, no model call
                radar_said = radar.answer(text)
                if radar_said:
                    return radar_said
            jobs_radar = getattr(self, "jobradar", None)
            if jobs_radar is not None:  # "any new coaching jobs?": the last weekly search, instant, no model call
                jobs_said = jobs_radar.answer(text)
                if jobs_said:
                    return jobs_said
            from .cos.vbocbrief import ASK as _vboc_ask

            if _vboc_ask.search(text) and getattr(self, "offer", None) is not None:  # "my VBOC brief": instant
                from .cos.vbocbrief import brief as _vboc_brief

                return _vboc_brief(self.offer.page())
            shot = getattr(self, "moonshot", None)
            if shot is not None:  # "Basil, moonshot: <goal>": one model call drafts the mission; his yes makes it
                from .cos.hold import PERSON, REQUEST_SOURCE
                from .cos.moonshot import goal_from, spoken as moonshot_spoken

                goal = goal_from(text)
                if goal and REQUEST_SOURCE.get() in PERSON:
                    return moonshot_spoken(await shot.draft(goal))
            doing = getattr(self, "doingnow", None)
            if doing is not None:  # "what are you doing right now?": live list, instant, no model call
                doing_said = await doing.answer(text)
                if doing_said:
                    return doing_said
            onething = getattr(self, "onething", None)
            if onething is not None:  # "what's the one thing?" / "start the one thing": instant, no model call
                from .cos.hold import PERSON, REQUEST_SOURCE

                one = await onething.answer(text, person=REQUEST_SOURCE.get() in PERSON)
                if one:
                    return one
            weekplan = getattr(self, "weekplan", None)
            if weekplan is not None:  # "Basil, plan my week": computed in code, holds wait for his yes
                from .cos.weekplan import asked_next_week, asked_target, is_plan_request
                if is_plan_request(text):
                    if (n := asked_target(text)) is not None:  # "...with 3 training sessions"
                        weekplan.set_training_target(n)
                    return weekplan.spoken(await weekplan.plan(refresh=True, ahead=asked_next_week(text)))
            pins = getattr(self, "pins", None)
            if pins is not None:  # "Basil, pin that": his last words stay at the top of Today until morning
                pinned = await pins.answer(text)
                if pinned:
                    return pinned
            reader = getattr(self, "mailreader", None)
            if reader is not None:  # "read me the American Airlines email": who, when, summary, the cleaned body
                read = await reader.answer(text)
                if read:
                    return read
            since = getattr(self, "since", None)
            if since is not None:  # "how long since I trained / heard from Dana / my last sauna?"
                ago = since.answer(text)
                if ago:
                    return ago
            freetime = getattr(self, "freetime", None)
            if freetime is not None:  # "when am I free this weekend?" / "do I have an hour tomorrow afternoon?"
                free = await freetime.answer(text)
                if free:
                    return free
            fits = getattr(self, "fits", None)
            if fits is not None:  # "I've got 20 minutes": the one thing that fits; "start" begins the block
                from .cos.hold import PERSON, REQUEST_SOURCE

                fit = await fits.answer(text, person=REQUEST_SOURCE.get() in PERSON)
                if fit:
                    return fit
            hold = getattr(self, "hold", None)
            if hold is not None:  # "hold Saturday 2 to 4 for the ENGL outline": clash-checked, then gated
                held = await hold.answer(text)
                if held:
                    return held
            numbers = getattr(self, "numbers", None)
            if numbers is not None:  # "what's my AA confirmation?": from the calendar and mail, never a card number
                found = await numbers.answer(text)
                if found:
                    return found
            mine = getattr(self, "myprotocols", None)
            if mine is not None:  # The user's own protocols: "when I say 'game time', …" saves one; "game time" runs it
                from .cos.hold import PERSON, REQUEST_SOURCE

                if REQUEST_SOURCE.get() in PERSON:
                    defined = await mine.define(text)
                    if defined:
                        return defined
                proto = mine.match(text)
                if proto is not None:
                    return await mine.run(proto, source="voice")
            found = protocols.match(text)
            if found is not None and self.generic and found.key == "training":
                found = None  # the coaching client's protocol
            if found is None:
                from .cos.hold import REQUEST_SOURCE

                return await self.scenes.answer(text, REQUEST_SOURCE.get())  # a described scene, else the brain
            before = await self.undo.snapshot()
            result = await protocols.run(found, self.hardware.home, self.clock, source="voice", hooks=self.protocol_hooks)
            await self.undo.record_house(f"{found.key} protocol", before, source="voice")
            await self.bus.publish("protocol.ran", result)
            return result["text"]

        async def voice_runner(text: str) -> str | None:
            said = await protocol_runner(text)
            if said:  # a spoken instant answer publishes no "brain.done": "pin that" still reaches it
                self.pins.shown(said)
            return said

        self.voice.protocol_runner = voice_runner  # type: ignore[attr-defined]

        async def wake_up() -> None:
            result = await protocols.run(protocols.PROTOCOLS["morning"], self.hardware.home, self.clock,
                                         source="scheduler", hooks=self.protocol_hooks)
            await self.bus.publish("protocol.ran", result)

        self.wake = protocols.WakeUp(self.clock, self.db, self.settings.wake_time, self.settings.wake_days, wake_up,
                                     is_away=lambda: self.presence.state == "away")
        self.presence.report_fn = self.status_report
        from .cos.first_arrival import FirstArrival

        self.first_arrival = FirstArrival(self.db, self.clock, self.hardware.home, self.notifier, self.fresh,
                                          self.utilities)
        self.run_protocol_text = protocol_runner
        register_mindmap_tools(self.registry, self.mindmap, self.mindmap_updater)
        if self.google is not None:
            register_google_tools(self.registry, self.google, self.clock)
            if getattr(self.google, "write", False):
                from .integrations.google import register_google_write_tools

                register_google_write_tools(self.registry, self.google, self._gate_google_write,
                                            tz=self.clock.tz.key if hasattr(self.clock.tz, "key") else "")
        self.skills.register_tools()

    def _lift_readiness(self) -> float | None:
        """Today's real readiness score for the next-set tip: None on simulator data, an old watch reading, or with
        the strength-targets flag off (then the tip is the plain progression)."""
        if not self.flags.is_on("23-strength-targets"):
            return None
        today = self.clock.now().date()
        summary = self.health.summary(today) or {}
        if summary.get("demo"):
            return None
        if str((summary.get("latest") or {}).get("date") or "")[:10] != today.isoformat():
            return None
        score = (summary.get("readiness") or {}).get("score")
        return float(score) if score is not None else None

    def _confirmations_changed(self) -> None:
        actions = self.confirmations.list_pending()
        pending = [a.to_dict() for a in actions]
        try:
            self.bus.spawn(self.bus.publish("confirmations.changed", {"pending": pending}))
            self._push_new_confirmations(actions)
        except RuntimeError:  # no running loop (construction in sync code)
            pass

    def _push_new_confirmations(self, actions: list[Any]) -> None:
        """A new pending unlock/open reaches the user's phone with Confirm (opens the HUD's sheet) and Cancel. A
        request made by tapping the HUD itself already has the sheet on screen, so it doesn't buzz, and neither does
        a hand-off to Claude Code: Basil just read it back to him in the conversation he's having."""
        push = getattr(self, "push", None)
        seen = self.__dict__.setdefault("_pushed_confirms", set())
        for a in actions:
            if (a.id in seen or a.session == "hud" or a.kind == "claude_code" or push is None
                    or not push.subscriptions()):
                continue
            seen.add(a.id)
            left = self.confirmations.ttl_s - (self.confirmations._time() - a.created)
            try:
                token = push.tokens.mint("confirm_cancel", a.id, ttl_s=int(left))
            except Exception:  # noqa: BLE001
                token = ""
            self.bus.spawn(push.confirm_request(a.to_dict(), left, token))

    async def _garmin_round(self, client: Any) -> dict[str, Any]:
        """One full Garmin pull with a signed-in client: normally the last 3 days. Once, while the history on file
        is thin, the whole six weeks the watch already has, then a fresh look for patterns, so "What Basil has
        noticed" doesn't sit empty for weeks waiting for nights Garmin could hand over today. The schedule, the
        sign-in and the backoff are the sync job's (integrations/garmin_sync.py)."""
        return await self.garmin_sync.pull(client, mode="full")

    async def _gate_google_write(self, kind: str, description: str, params: dict[str, Any], run: Any,
                                 ctx: ToolContext) -> dict[str, Any]:
        action = self.confirmations.request(kind, description, params, run, turn_id=ctx.turn_id, session=ctx.session)
        return pending_message(action.id, description, self.confirmations.pin_required)

    async def _reminder_fired(self, payload: dict[str, Any]) -> None:
        label = "Timer's done" if payload["kind"] == "timer" else "Reminder"
        # He set it himself, so it speaks even in quiet hours.
        await self.notifier.notify("reminder", f"{label}: {payload['text']}", urgent=True, room=payload.get("room"),
                                   ref={"reminder_id": payload["id"]} if payload.get("id") is not None else None)

    async def _gate_mcp_write(self, server: str, remote: str, args: dict[str, Any], ctx: ToolContext,
                              run: Any) -> dict[str, Any]:
        summary = ", ".join(f"{k}={v}" for k, v in args.items())
        if len(summary) > 2000:  # The user's yes covers what he can see, all of it (security review, SR18)
            return {"status": "refused", "reason": "that call is too long to show the user in full before his yes"}
        action = self.confirmations.request("mcp_write", f"run {remote} on {server} ({summary})",
                                            {"server": server, "tool": remote, "args": args}, run,
                                            turn_id=ctx.turn_id, session=ctx.session)
        return pending_message(action.id, f"run {remote} on {server}", self.confirmations.pin_required)

    async def _context(self, text: str, source: str, room: str | None) -> str:
        """Per-turn context sent as a system message (time, house, rules, memories, tasks)."""
        if source == "voice":  # where he is, in his words: the PC mic's room key reads "living_room" (Nov 29)
            from .voice.pipeline import heard_at

            where = heard_at(room)
            first = "source: voice" + (f", heard at {where}" if where else "")
        else:
            first = f"source: {source}" + (f", room: {room}" if room else "")
        lines = [first,
                 f"now: {self.clock.now().strftime('%A %Y-%m-%d %H:%M %Z').strip()}",
                 f"hardware: {self.hardware.mode}; autonomy policy: {self.settings.effective_autonomy}"]
        ladder = getattr(self, "ladder", None)
        if ladder is not None:
            lines.append(ladder.context_line())
        driving = getattr(self, "driving", None)
        if driving is not None and driving.active:  # in the truck: short and spoken, nothing to look at
            lines.append(driving.context_line())
        learned = await self.learning.observe(text, source)
        if learned and learned["type"] == "rule":
            lines.append(f"You just saved this as a standing rule, in their words: \"{learned['rule']}\". "
                         "Acknowledge it in a few words by saying it back.")
        elif learned and learned["type"] == "forget" and learned.get("held"):
            lines.append(f"the user said to forget \"{learned['forgot']}\". That matches {learned['held']} memories, so "
                         "nothing was deleted yet: ask him in one line whether to forget all of them (then use "
                         "forget_about), naming two or three: " + "; ".join(learned["items"][:3]))
        elif learned and learned["type"] == "forget":
            lines.append(f"You just deleted {learned['deleted']} memor{'y' if learned['deleted'] == 1 else 'ies'} "
                         f"about \"{learned['forgot']}\" and won't relearn it. Confirm in a few words.")
        try:
            house = str(summarize_state(await self.hardware.home.get_state()))
            if getattr(self.hardware, "simulated", False):
                lines.append("house: SIMULATED (Home Assistant isn't connected yet; this isn't the user's real house). "
                             "Don't mention its lights, doors or rooms unless he asks about the house. " + house)
            else:
                lines.append("house: " + house)
        except Exception as exc:  # noqa: BLE001
            lines.append(f"house: unavailable ({exc})")
        if self.notifier.quiet():
            if self.notifier.flying():
                lines.append("the user is on a flight right now (calendar): hold anything unasked and non-urgent; it "
                             "arrives as one summary after landing.")
            elif self.notifier.focusing():
                lines.append(f"the user is in a focus block ({self.focus.status().get('text', '')}): hold anything "
                             "unasked and non-urgent; it arrives as one line when the block ends.")
            elif self.notifier.training():
                lines.append("It's the user's usual training window (a pattern he confirmed): hold anything unasked "
                             "and non-urgent until after.")
            else:
                lines.append("It's quiet hours: keep anything unasked for the morning.")
        if source == "voice" and self.voice.soft():
            lines.append("Night voice: it's late, so answer out loud in one or two short sentences unless the user asks "
                         "for more.")
        from .brain.persona import wit_level, wit_line

        lines.append(wit_line(wit_level(self.db)))
        where = self.presence.describe()
        if where:
            lines.append(f"presence: {where} (from the phone's Tailscale connection)")
        waiting = self.board.needs_you()
        if waiting:
            lines.append(f"tasks waiting on the user: {len(waiting)} (first: {waiting[0]['title']})")
        active = self.gym.active()
        if active:
            lines.append(f"gym session in progress with {active['client']}")
        fresh = self.fresh.context_line()
        if fresh:
            lines.append(fresh)
        if source in PERSON_SOURCES and self.flags.is_on("23-one-conversation-everywhere"):
            try:
                from .brain.engine import TURN_SESSION

                elsewhere = self.thread.context_line(TURN_SESSION.get())
                if elsewhere:
                    lines.append(elsewhere)
            except Exception:  # noqa: BLE001 - the shared thread is a nicety: never fail a turn over it
                log.debug("thread context failed", exc_info=True)
        mailvoice = getattr(self, "mailvoice", None)
        if mailvoice is not None and source in PERSON_SOURCES:
            try:
                style = mailvoice.context_line(text)  # only when he's talking about writing mail
                if style:
                    lines.append(style)
            except Exception:  # noqa: BLE001
                log.debug("mail voice context failed", exc_info=True)
        try:
            terms = self.glossary.context_line(text)
            if terms:
                lines.append(terms)
        except Exception:  # noqa: BLE001
            log.debug("glossary context failed", exc_info=True)
        try:
            who = self.people.context_line()
            if who:
                soon = "; ".join(i["text"] for i in self.people.attention()[:2])
                lines.append(who + (f" Now: {soon}" if soon else ""))
            if source in PERSON_SOURCES:
                gifts = self.people.gift_mentions(text)
                if gifts:  # saved by the turn hook; the model shouldn't save it twice or ask
                    lines.append("Gift idea the user just mentioned, saved to their card automatically (don't call "
                                 "person_note for it; at most a two-word nod): "
                                 + "; ".join(f"{g['name']}: {g['idea']}" for g in gifts))
        except Exception:  # noqa: BLE001
            log.debug("people context failed", exc_info=True)
        mail = self.inbox.one_liner()
        if mail:
            lines.append(f"inbox: {mail} (inbox_actions lists them; inbox_decide only on his explicit yes)")
        curious = self.curiosity.context_block()
        if curious and source in ("chat", "voice"):
            lines.append(curious)
        pending = self.confirmations.list_pending()
        if pending:
            lines.append("pending confirmations: " + "; ".join(f"{a.id}: {a.description}" for a in pending)
                         + (" (By voice only a bare \"confirm\" counts: \"confirm, and ...\" didn't. If their words "
                            "change something, change it first; then ask them to say just \"confirm\".)"
                            if source == "voice" else ""))
        block = self.learning.context_block(text)
        if block:
            lines.append(block)
        noticed = self.insights.context_block()
        if noticed:
            lines.append(noticed)
        health = health_context(self.profile, text)
        if health:
            lines.append(health)
        try:  # the next two days, the weather and what's coming, so "what's next?" needs no tool round trip
            glance = await asyncio.wait_for(self._glance(), 2.5)  # a cold calendar read measured 1.7 s
            if glance:  # reference, not a script: The user asked for conversation, not a calendar recap every reply
                lines.append("Background: you know his plans the way a friend would, so use them naturally (don't ask "
                             "what you already know, like where he's flying). But don't recite times, lists or "
                             "tomorrow's plan unless he asks or something here needs him within the hour, and never "
                             "repeat what you've already told him in this conversation.")
                lines += glance
        except Exception:  # noqa: BLE001 - slow or down: the tools still have it
            log.debug("context glance skipped", exc_info=True)
        try:  # a project he names: its latest notes, decisions, tasks and timeline, so the thread continues
            proj = self.projects.context_for(text)
            if proj:
                lines.append(proj)
        except Exception:  # noqa: BLE001
            log.debug("project context skipped", exc_info=True)
        return "\n".join(lines)

    async def day_read(self, events: list[dict[str, Any]] | None = None, heads_up: list[dict[str, Any]] | None = None,
                       arriving: list[dict[str, Any]] | None = None, fetch: bool = False) -> dict[str, Any]:
        """Basil's one-line read on today. With ``fetch`` it gathers the calendar, heads-up and packages itself."""
        from datetime import timedelta

        from .cos.dayread import read_day

        now = self.clock.now()
        if fetch:
            if self.google is not None:
                start = now.replace(hour=0, minute=0, second=0, microsecond=0)
                try:
                    events = await self.google.events(start, start + timedelta(days=2))
                except Exception:  # noqa: BLE001
                    events = None
            try:
                heads_up = await self.headsup.items()
            except Exception:  # noqa: BLE001
                heads_up = []
            try:
                arriving = self.packages.arriving()
            except Exception:  # noqa: BLE001
                arriving = []
        try:
            health = self.health.summary(now.date())
        except Exception:  # noqa: BLE001
            health = None
        return read_day(now, events, calendar_real=getattr(self.google, "name", "") != "fixture", health=health,
                        heads_up=heads_up, arriving=arriving, acts_on=self.insights.acts_on())

    async def _glance(self) -> list[str]:
        """Calendar (today and tomorrow), weather now, and heads-up, from the caches the HUD keeps warm."""
        from datetime import datetime, timedelta

        from .brain.taint import fence_context
        from .integrations.google import dedupe_events

        out: list[str] = []
        now = self.clock.now()
        if self.google is not None:
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            events = [e for e in dedupe_events(await self.google.events(start, start + timedelta(days=2)))
                      if str(e.get("end", "")) >= now.isoformat()]
            if events:
                def when(e: dict[str, Any]) -> str:
                    if e.get("all_day"):
                        return f"{str(e['start'])[:10]} all day"
                    moment = datetime.fromisoformat(str(e["start"]))
                    return moment.strftime("%a %I:%M %p").replace(" 0", " ")
                out.append("calendar (next 2 days, already fetched; use calendar tools only for more): "
                           + fence_context("; ".join(
                               f"{when(e)} {str(e.get('title', ''))[:80]}"
                               + (f" @ {str(e['location'])[:60]}" if e.get("location") else "")
                               for e in events[:6])))
            else:
                out.append("calendar: nothing else today or tomorrow")
        if self.weather.enabled:
            w = await self.weather.get()
            if w.get("available") and w.get("now"):
                n, d = w["now"], (w.get("days") or [{}])[0]
                out.append(f"weather at home now: {round(n['temp_f'])}°F {n['label'].lower()}, feels {round(n['feels_f'])}°"
                           + (f"; today H {round(d['high_f'])} L {round(d['low_f'])}" if d.get("high_f") is not None else "")
                           + " (local_weather has the hourly and 5-day)")
        ahead = await self.headsup.items()
        if ahead:
            out.append("heads-up: " + fence_context("; ".join(str(i.get("short") or i["text"])[:160]
                                                              for i in ahead[:4])))
        dates = self.keydates.upcoming(60)
        if dates:
            from .cos.keydates import countdown_text

            out.append("key dates ahead (key_dates tool has more): "
                       + fence_context("; ".join(countdown_text(d)[:120] for d in dates[:5])))
        from .cos.bond import context_line

        out.append(context_line(await self.mood.now(), self.bond.snapshot()))
        return out

    # ------------------------------------------------------------------ public API
    async def chat(self, text: str, session: str = "console", source: str = "chat",
                   images: list[tuple[bytes, str]] | None = None, room: str | None = None) -> dict[str, Any]:
        from .security import PERSON_SOURCES
        from .share_images import split_shared
        from .undo import is_undo_request

        text = heard(text)
        words, shared = split_shared(text, bool(images))  # a share's content is never the user talking (SR9)
        if shared:
            said = None  # nor a command: no protocol runs off it
        elif source not in PERSON_SOURCES and is_undo_request(text):
            said = None  # only the user can ask for an undo; a background turn falls through to the (refusing) tool
        else:
            from .cos.hold import REQUEST_SOURCE

            token = REQUEST_SOURCE.set(source)  # fast paths that write (a calendar hold) check who asked
            try:
                said = await self.run_protocol_text(text)
            finally:
                REQUEST_SOURCE.reset(token)
        if said:  # protocols are instant and never need the model
            await self.bus.publish("brain.done", {"session": session, "text": said, "protocol": True})
            return {"text": said, "protocol": True}
        if not self.brain.available:
            learned = await self.learning.observe(words, source)
            # without a Claude key the model on this PC or the backup can still answer (only Claude reads photos)
            local, backup = self.brain.local, self.brain.backup
            if learned or not ((not images and local is not None and await local.ready())
                               or (backup is not None and backup.ready)):
                if learned:
                    reply = (f"Saved as a rule: \"{learned['rule']}\"." if learned["type"] == "rule" else
                             f"Forgotten: {learned['deleted']} item(s) about {learned['forgot']}.")
                else:
                    reply = NO_MODEL_REPLY
                await self.bus.publish("brain.done", {"session": session, "text": reply, "offline": True})
                return {"text": reply, "offline": True}
        reply = await self.brain.ask(text, session=session, source=source, room=room, images=images,
                                     outside="a shared item" if shared else "", words=words if shared else "")
        return reply.to_dict()

    def _optional(self, obj: Any, flag: str) -> None:
        """Tie an optional integration to its switch: while the flag is off it makes no outbound call."""
        if obj is not None:
            obj.enabled = lambda: self.flags.is_on(flag)

    def needs_name(self) -> bool:
        """The first-run "What should I call you?" is still open: no name from the env, the profile or an earlier
        answer, and it was never skipped. Once answered or skipped it is never asked again."""
        return not self.settings.user_name and not self.db.get_setting("user.name_asked", "")

    def set_user_name(self, name: str | None) -> str:
        """The first-run answer. None or blank skips it for good (Basil says "friend"); a name is stored and used at
        once by the greeting, the briefing and mail sign-offs."""
        name = " ".join(str(name or "").split())[:60]
        self.db.set_setting("user.name_asked", "1")
        if name:
            self.db.set_setting("user.name", name)
            self.settings.user_name = name
            self.briefing.user_name = name
            from .cos.lifegraph import set_own_name
            from .cos.mailvoice import set_own_name as set_mail_name

            set_own_name(name)
            set_mail_name(name)
        return self.settings.user_name

    async def state(self) -> dict[str, Any]:
        house = await self.hardware.home.get_state()
        return {
            "house": house,
            # a house nobody can read shows on the HUD as not connected, whatever mode asked for it
            "hardware": "off" if house.get("connected") is False else self.hardware.mode,
            "brain_available": self.brain.available,
            "model": self.settings.model,
            "autonomy": self.settings.effective_autonomy,
            "pin_required": self.confirmations.pin_required,
            "pending": [a.to_dict() for a in self.confirmations.list_pending()],
            "tasks": self.board.list(include_done=False),
            "task_counts": self.board.counts(),
            "loops": self.loops.list(),
            "mindmap_counts": self.mindmap.counts(),
            "gym_active": self.gym.active(),
            "quiet_hours": {"start": self.settings.quiet_start, "end": self.settings.quiet_end,
                            "now": self.notifier.quiet()},
            "tts": self.tts.name,
            "voice_speed": getattr(self.tts, "speed", 1.0),
            "voice": self.settings.kokoro_voice if self.tts.name == "kokoro" else Path(self.settings.piper_voice).stem
            if self.tts.name == "piper" else self.tts.name,
            "stt": getattr(self.stt, "name", type(self.stt).__name__),
            "cameras": len(getattr(self.hardware.cameras, "CAMERAS", ()) or ()),
            "presence": {"state": self.presence.state, "since": self.presence.since},
            "fresh_start": {"progress": self.fresh.progress(), "next": self.fresh.next()}
            if self.fresh.available else None,
            "mcp": self.mcp.servers(),
            "profile_loaded": bool(self.profile),
            "user_name": self.settings.user_name,
            "needs_name": self.needs_name(),
            "assistant_name": assistant(),
            "pc_mic": self.mic is not None,  # this PC's own listener owns its mic: a HUD here stays off it
        }

    async def status_report(self) -> str:
        """A one-breath status readout (no model call): house, what needs you, what's next. JARVIS-style."""
        state = await self.hardware.home.get_state()
        bits: list[str] = []
        unlocked = [info.get("name", d) for d, info in state.get("locks", {}).items() if info.get("locked") is False]
        if unlocked:
            bits.append(f"{' and '.join(unlocked)} {'is' if len(unlocked) == 1 else 'are'} unlocked")
        if state.get("garage", {}).get("open"):
            bits.append("the garage is open")
        unread = [f"the {str(i.get('name', d)).lower()}" for d, i in state.get("locks", {}).items()
                  if i.get("locked") is None]
        garage = state.get("garage", {})
        if garage.get("available", True) and "open" in garage and garage["open"] is None:
            unread.append("the garage")
        if unread:
            bits.append(f"I can't read {' or '.join(unread)}")
        simulated = bool(getattr(self.hardware, "simulated", False))
        if state.get("connected") is False:  # nothing to read: never "secure"
            bits.append("the house isn't connected")
        elif not bits and not simulated and not state.get("locks"):  # live, with nothing to lock: never "secure"
            bits.append("no locks or doors are connected yet")
        elif not bits:
            bits.append("the simulated house is secure" if simulated else "the house is secure")
        elif simulated:
            bits[0] = f"in the simulator, {bits[0]}"
        temp = state.get("thermostat", {}).get("current_f")
        if temp is not None and not simulated:
            bits.append(f"{round(temp)} degrees inside")
        waiting = self.board.needs_you()
        if waiting:
            bits.append(f"{len(waiting)} thing{'s' if len(waiting) != 1 else ''} need{'s' if len(waiting) == 1 else ''} you, "
                        f"starting with {waiting[0]['title']}")
        upcoming = self.reminders.upcoming(hours=3) if hasattr(self.reminders, "upcoming") else []
        if upcoming:
            first = upcoming[0]
            bits.append(f"next reminder: {first['text']}" + (f" at {str(first['due'])[11:16]}" if first.get("due") else ""))
        mail = self.inbox.one_liner()
        if mail:
            bits.append(mail)
        fresh = self.fresh.one_liner()
        if fresh:
            bits.append(fresh)
        try:  # what Basil sees coming, the JARVIS part: "...and heads up, AA 4482 tomorrow at 5:33 PM"
            ahead = [i.get("short") or i["text"].replace(" · ", " at ") for i in await self.headsup.items()
                     if i.get("kind") in ("flight", "event", "weather", "route_weather", "deadline", "birthday",
                                          "conflict")]
        except Exception:  # noqa: BLE001
            ahead = []
        if ahead:
            bits.append("and heads up: " + "; ".join(ahead[:2]))
        text = ", ".join(bits)
        text = text[0].upper() + text[1:] + "."
        try:  # and how Basil's doing, last, in a few words (his mood comes from real data, never invented)
            m = await self.mood.now()
            if m.get("feeling") and m.get("why"):
                text += f" I'm feeling {m['feeling']}: {m['why']}."
        except Exception:  # noqa: BLE001
            log.debug("mood for status failed", exc_info=True)
        return text

    def _briefing_ready(self, event: Event) -> None:
        """The briefing is spoken right after this returns, so the episode, suggestions and push follow behind."""
        text = str(event.data.get("text") or "").strip()
        if text and event.data.get("spoken"):
            self.briefing_player.start(text)  # here, so "next" and "skip" count from when he starts talking
        self.bus.spawn(self._on_briefing(event), name="briefing-episode")

    async def _on_briefing(self, event: Event) -> None:
        """Save each briefing as an audio episode (Lewis reading it) you can play later, e.g. on your phone."""
        text = str(event.data.get("text") or "").strip()
        if not text:
            return
        # Render the episode first, so the morning push can carry a Play button that streams Basil's own voice
        # (Kokoro) from this PC to the phone. If the voice can't render, the push still goes out, just without it.
        episode = ""
        try:
            speech = await self.tts.render(text)
        except Exception:  # noqa: BLE001
            log.exception("rendering the briefing episode failed")
            speech = None
        if speech is not None and speech.audio is not None:
            folder = self.settings.data_dir / "briefings"
            folder.mkdir(parents=True, exist_ok=True)
            day = self.clock.now().date().isoformat()
            ext = "mp3" if "mpeg" in speech.mime else "wav"
            episode = f"{day}.{ext}"
            (folder / episode).write_bytes(speech.audio)
            (folder / f"{day}.txt").write_text(speech.text, encoding="utf-8")
            for stale in folder.glob(f"{day}.*"):  # a refresh that switched voices leaves no second file for today
                if stale.suffix in (".wav", ".mp3") and stale.name != episode:
                    stale.unlink(missing_ok=True)
            for old in sorted(folder.glob("*.*"))[:-14]:  # a week of episodes (audio + text)
                old.unlink(missing_ok=True)
            await self.bus.publish("briefing.audio", {"date": day, "file": episode, "bytes": len(speech.audio)})
        if event.data.get("scheduled"):
            try:  # the first morning briefing of the week: Basil's own upgrade suggestions onto the roadmap
                added = await self.upgrades.weekly()
                if added:
                    await self.bus.publish("roadmap.suggested", {"count": len(added)})
            except Exception:  # noqa: BLE001
                log.debug("upgrade suggestions failed", exc_info=True)
            # the morning briefing also lands on the phone; a tap opens the episode, Play starts it straight away
            try:
                if episode:
                    await self.push.send("Good morning", text, tag="basil-briefing", url="/?tab=Briefing",
                                         play_url=f"/?tab=Briefing&play={episode}")
                else:
                    await self.push.send("Good morning", text, tag="basil-briefing", url="/?tab=Briefing")
            except Exception:  # noqa: BLE001
                log.exception("pushing the briefing failed")

    def glossary_view(self) -> dict[str, Any]:
        """The user's terms, plus unknown acronyms from Needs you and the task board raised as questions (once each)."""
        texts: list[tuple[str, str]] = []
        try:
            for i in self.inbox.pending()[:30]:
                texts.append((f"{i.get('subject')} {i.get('summary')}", f"mail from {i.get('sender')}"))
        except Exception:  # noqa: BLE001
            log.debug("glossary: inbox read failed", exc_info=True)
        try:
            for t in self.board.list(include_done=False)[:50]:
                texts.append((str(t.get("title") or ""), "a task"))
        except Exception:  # noqa: BLE001
            log.debug("glossary: board read failed", exc_info=True)
        self.glossary.discover(texts)
        return {"terms": self.glossary.all("known"), "questions": self.glossary.all("asked")}

    def briefing_episodes(self) -> list[dict[str, Any]]:
        folder = self.settings.data_dir / "briefings"
        if not folder.is_dir():
            return []
        out = []
        for audio in sorted([*folder.glob("*.wav"), *folder.glob("*.mp3")], reverse=True):
            txt = audio.with_suffix(".txt")
            from .cos.briefchapters import split

            body = txt.read_text(encoding="utf-8") if txt.exists() else ""
            out.append({"date": audio.stem, "file": audio.name, "bytes": audio.stat().st_size, "text": body,
                        "chapters": [{k: c[k] for k in ("key", "label", "share")} for c in split(body)]})
        return out

    async def _on_turn(self, event: Event) -> None:
        """Every turn the user starts: catch a promise in his words so the HUD can ask "track that?"."""
        data = event.data or {}
        try:
            await self.promises.observe(str(data.get("text") or ""), str(data.get("source") or ""),
                                        str(data.get("session") or "console"))
        except Exception:  # noqa: BLE001
            log.debug("promise check failed", exc_info=True)
        try:  # "50 signatures by Sunday": the HUD asks "hold you to it?"
            await self.receipts.observe(str(data.get("text") or ""), str(data.get("source") or ""),
                                        str(data.get("session") or "console"))
        except Exception:  # noqa: BLE001
            log.debug("receipt check failed", exc_info=True)
        try:  # "VBOC stands for the Veterans Business Outreach Center": onto the user's glossary
            learned = self.glossary.observe(str(data.get("text") or ""), str(data.get("source") or ""))
            if learned:
                await self.bus.publish("glossary.changed", {"terms": [r["term"] for r in learned]})
        except Exception:  # noqa: BLE001
            log.debug("glossary check failed", exc_info=True)
        try:  # "Nia has surgery on Friday": onto Nia's card, to show when the day comes
            kept = self.people.observe_moments(str(data.get("text") or ""), str(data.get("source") or ""),
                                               str(data.get("session") or "console"))
            if kept:
                await self.bus.publish("people.moment_saved", {"moments": kept})
        except Exception:  # noqa: BLE001
            log.debug("moment check failed", exc_info=True)
        try:  # "Nia wants the Stanley tumbler": quietly onto Nia's card
            saved = self.people.observe_gifts(str(data.get("text") or ""), str(data.get("source") or ""),
                                              str(data.get("session") or "console"))
            if saved:
                await self.bus.publish("people.gift_saved", {"gifts": saved})
        except Exception:  # noqa: BLE001
            log.debug("gift idea check failed", exc_info=True)

    async def _on_budget(self, event: Event) -> None:
        """Say once a day that background thinking paused, instead of failing silently."""
        today = self.clock.now().date().isoformat()
        if self.db.get_setting("budget.notified", "") == today:
            return
        self.db.set_setting("budget.notified", today)
        await self.notifier.notify(
            "budget", f"Today's API budget of ${self.settings.daily_budget_usd:.2f} is used up, so I've paused "
                      "thinking on my own until midnight. I'll still answer you, and safety rules still run.",
            speak=False)

    async def _on_gym(self, event: Event) -> None:
        data = event.data.get("session") or {}
        if event.topic == "gym.session_started":
            await self.notifier.notify("gym", f"Session started with {data.get('client', 'your client')}.",
                                       speak=False)
        elif event.topic == "gym.session_ended":
            minutes = data.get("duration_min")
            await self.notifier.notify("gym", f"Session with {data.get('client', 'your client')} logged"
                                              + (f", {minutes:.0f} minutes." if minutes else "."), speak=False)

    def garmin_configured(self) -> bool:
        """Signed in to Garmin (a password or a saved token), without touching the network."""
        try:
            return garmin_login_factory(self.settings.garmin_email, self.settings.garmin_password,
                                        self.settings.garmin_tokenstore) is not None
        except Exception:  # noqa: BLE001
            return False

    async def _startup_check(self, delay_s: float = 20.0) -> None:
        """Once per boot, after the speech models have had a head start: is each outside piece really working?"""
        await asyncio.sleep(delay_s)
        from .startupcheck import run_startup_check

        try:
            await run_startup_check(self)
        except Exception:  # noqa: BLE001
            log.exception("startup self-check failed")

    async def _backup_facts(self, question: str) -> str:
        """What the backup brain needs for this question: Basil's own read-only lookups, never the model's."""
        from .brain.backup import facts_for

        return await facts_for(question, self.registry, self._trip_facts)

    async def _trip_facts(self) -> str:
        """Today's flights as plain facts, layovers and dates worked out in code."""
        from datetime import timedelta

        from .brain.backup import trip_text
        from .integrations.airports import trip_legs
        from .integrations.google import dedupe_events

        if self.google is None or getattr(self.google, "name", "") == "fixture":
            return ""
        now = self.clock.now()
        events = dedupe_events(await self.google.events(now - timedelta(hours=12), now + timedelta(hours=36)))
        return trip_text(trip_legs(events))

    def _freeze_startup_heap(self) -> None:
        """90 s after Basil is up (speech models loaded, the startup check done), everything in memory then is kept for
        good, and Python's garbage collector stops walking it, so its pauses stay short. Basil's voice is fed from
        Python, and a long pause is a dropout (the user, Nov 29: "still choppy")."""
        import gc

        if not self.started:
            return
        gc.collect()
        gc.freeze()
        log.info("startup memory frozen for the garbage collector: %d objects", gc.get_freeze_count())

    async def start(self) -> None:
        if self.started:
            return
        from .outbound import install as install_outbound

        install_outbound(self.outbound)  # from here on, every aiohttp session reports the hosts it contacts
        if self.background:
            from .loopwatch import quiet_dropped_sockets

            asyncio.get_running_loop().set_exception_handler(quiet_dropped_sockets)
        if self.background:  # where the event loop is when something holds it up (Nov 29: 60-130 ms pauses)
            try:
                from .loopwatch import LoopWatch

                self.loopwatch = LoopWatch(asyncio.get_running_loop())
                self.loopwatch.start()
            except Exception:  # noqa: BLE001 - a diagnostic never stops Basil starting
                log.debug("the loop watchdog didn't start", exc_info=True)
        await self.hardware.start()
        if self.hardware.simulated and self.health.is_empty():
            seed_demo_health(self.health, self.clock.now().date())
        try:  # the starter skills: each offered once, and pending until the user approves it
            from .skillpack import offer as offer_starter_skills

            offer_starter_skills(self.settings.skills_dir, self.db,
                                 skip=generic.STARTER_SKILLS_SKIPPED if self.generic else ())
        except Exception:  # noqa: BLE001
            log.exception("offering the starter skills failed")
        self.skills.scan()
        try:  # the first team, hired once (anyone let go later stays gone)
            hired = self.staff.roster.hire_starters(now=self.clock.now().timestamp(),
                                                    skip=generic.STARTER_STAFF_SKIPPED if self.generic else (),
                                                    reword=generic.REWORD if self.generic else ())
            if hired:
                log.info("Basil hired his starter staff: %s", ", ".join(hired))
            added = self.staff.roster.hire_added(now=self.clock.now().timestamp() + 60)  # Garlic, and later hires
            if added:
                log.info("New on Basil's staff: %s", ", ".join(added))
        except Exception:  # noqa: BLE001
            log.exception("hiring the starter staff failed")
        await self.mcp.start()
        if self.settings.hardware_mode == "live" and self.settings.ha_mcp and self.settings.ha_url:
            await self._start_ha_mcp()
        self.gym.attach()
        if self.mindmap.is_empty():
            seeded = await import_seed(self.mindmap, self.settings.mindmap_seed, self.profile,
                                       year=self.clock.now().year)
            log.info("mind map seeded: %s", {k: v for k, v in seeded.items() if k != "loose"})
        self.mindmap_updater.attach()
        real_house = not getattr(self.hardware, "simulated", False)
        self.rules.start(every_s=60.0 if self.background and real_house else None)
        self.reactor.start()
        if self.background:
            self.escalator.start()
        self._unsubs.append(self.bus.subscribe("gym.session_*", self._on_gym))
        self._unsubs.append(self.bus.subscribe("brain.budget", self._on_budget))
        self._unsubs.append(self.bus.subscribe("brain.turn_start", self._on_turn))
        self._unsubs.append(self.bus.subscribe("briefing.ready", self._briefing_ready))
        # first_arrival is not subscribed: The user already lives at Maple Ave, so "First time home" would be false
        self._unsubs.append(self.bus.subscribe("presence.changed", self.welcome.on_event))  # the welcome-home surprise
        self._unsubs.append(self.bus.subscribe("bluetooth.changed", self.welcome.on_event))
        from .voice.speaker_watch import SpeakerWatch

        # the Edifier dropping off Bluetooth (it's in the kitchen since Nov 29): Basil says once where sound goes now
        self.speaker_watch = SpeakerWatch(self.notifier.notify)
        self._unsubs.append(self.bus.subscribe("bluetooth.changed", self.speaker_watch.on_event))
        # ...and surround starts again when it's back (it stayed silent until the next restart before)
        self._unsubs.append(self.bus.subscribe("bluetooth.changed", self.surround.on_bluetooth))
        from .hal import simulator as _sim

        _loop = asyncio.get_running_loop()
        # desk answers moving to another speaker at the desk (the EMEET off USB): a quiet notice, from the player thread
        _sim.DESK_NOTE = lambda text: asyncio.run_coroutine_threadsafe(
            self.notifier.notify("speaker", text, speak=False), _loop)

        async def install_order(_: Any) -> None:  # a delivery may make the next thing ready to install
            try:
                await self.installplan.on_packages()
            except Exception:  # noqa: BLE001
                log.debug("install plan check failed", exc_info=True)

        self._unsubs.append(self.bus.subscribe("packages.updated", install_order))

        async def injury_watch(_: Any) -> None:  # a new workout can push training load up while pain is rising
            try:
                await self.pain.alert(self.notifier)
            except Exception:  # noqa: BLE001
                log.debug("injury watch failed", exc_info=True)

        self._unsubs.append(self.bus.subscribe("health.synced", injury_watch))
        self._unsubs.append(self.bus.subscribe("presence.changed", self.conditional.on_presence))
        self._unsubs.append(self.bus.subscribe("freshstart.changed", self.compliance.on_plan))
        try:  # dates roll forward (next year's report, next quarter's tax) each start
            self.compliance.sync()
        except Exception:  # noqa: BLE001
            log.debug("business compliance sync failed", exc_info=True)
        self._unsubs.append(self.bus.subscribe("notification", self.push.on_notification))
        # offline mode: phone notices are held while the line is down and sent when it's back (23-offline-mode)
        self.push.offline_fn = lambda: self.netwatch.online is False and self.flags.is_on("23-offline-mode")
        self.netwatch.pending_fn = self.push.held_line
        self._unsubs.append(self.bus.subscribe("net.back", self.push.on_net_back))
        self.push.quiet_fn = self.notifier.quiet  # deals and page-watch hits found at night go out afterwards
        self.netwatch.on_up = self.push.send_waiting  # and on any later good check, for what a restart left
        self._unsubs.extend(self.beats.attach(self.bus, simulated_house=bool(getattr(self.hardware, "simulated", False))))
        if self.background:
            for engine in (self.stt, getattr(self.tts, "backend", None)):
                warm = getattr(engine, "warm", None)
                if callable(warm):  # load speech models now so the first voice turn isn't slow
                    self.bus.spawn(asyncio.to_thread(warm))
            # a timer, not a task: stopping Basil never waits on it
            asyncio.get_running_loop().call_later(90.0, self._freeze_startup_heap)
            from . import preload

            preload.start()  # first-use imports happen now, on a side thread, not mid-conversation on the loop
            self.reminders.start()
            self.conditional.start()
            self.skills.start_watching()
            self.gym.start()
            self.briefing.start()
            self.checkins.start()
            self.pc_admin.resume()  # admin jobs a restart left running
            self.scout.start()
            if self.settings.presence_enabled:
                self.presence.start()
            self.wake.start()
            if self.settings.fresh_start_time:
                self.daily_move.start()
            self.inbox.start()
            self.vitals.start()
            self.garmin_sync.start()  # 10 min by day, hourly overnight, 2 min while a new activity's sets post
            self.headsup.start()
            self.station_health.start()
            self.rewind.start()
            self.backups.start()
            for note in self.startup_notes:
                await self.notifier.notify("note", note, speak=False)
            self.selfcheck.start()
            if self.flags.is_on("23-self-healing"):
                self.watchdog.start()
            self.letters.start()  # the 1st from 8 AM: last month's letter, once
            self.quarterly.start()  # a quarter's last ten days: the reset draft is ready, said once
            self.reportcard.start()  # Sunday from 6 PM: Basil's own week, once
            self.localeval.start_loop()  # 2 AM: the local mind graded on the user's real questions (free, on this PC)
            # Google, Garmin, voice, Whisper, push, weather: OK or FAIL (cancelled by stop() if still waiting)
            self._startup_task = asyncio.get_running_loop().create_task(self._startup_check(), name="startup-check")
            self.packages.start()
            self.awaiting.start()
            self.utilities.start()
            self.utilitybills.start()
            self.subscriptions.start()
            self.vahub.start()
            self.taxdocs.start()
            self.usps.start()
            self.flight.start()
            self.power.start()
            self.skillwriter.start_loop()
            self.screens.start()
            self.milestones.start()
            self.leaveby.start()
            self.travelcard.start()
            self.staff.start()
            if self.flags.is_on("23-price-watch"):  # polls shopping sites: off in a fresh store
                self.pricewatch.start()
            self.pagewatch.start()  # checks only while 23-watch-any-page is on
            self.missionteams.start()  # Monday from 8 AM: each team's weekly deliverable, inside its budget
            if self.flags.is_on("23-program-radar"):  # polls grant/program sites: off in a fresh store
                self.programradar.start()
            self.jobradar.start()  # looks hourly; searches once a week, 9 AM-7 PM
            self.agenda_radar.start()  # reads BoardBook's public meeting list every 6 h (not midnight-5 AM)
            self.nightshift.start()
            self.claude_watch.start()  # every minute: tells the user once when Claude closes one of his requests
            self.flightwatch.start()
            self.bluetooth.start()
            self.receipts.start()  # the morning after a deadline: the real count
            if self.flags.is_on("23-connectivity-probe"):  # off in a fresh/demo store: no outbound call at all
                self.netwatch.start()  # every 5 min; every 7 while the internet is down
            self.surround.start()  # surround was on before the restart: the relay comes back

            async def warm_glance() -> None:  # so the first reply after a restart already knows his day
                try:
                    await self._glance()
                except Exception:  # noqa: BLE001
                    log.debug("warming the glance failed", exc_info=True)

            self._warm_glance_task = asyncio.get_running_loop().create_task(warm_glance())
            self.lockpin.start()
            self.lockincl.start()
            self.habackup.start()
            self.focus.start_loop()
            if self.settings.review_time:
                self.review.start()
            if self.settings.reflect_time:
                self.curiosity.start()
            self.vision.start()
            self.mindmap_updater.start()
            if self.settings.local_mic:
                from .voice.audio import EnergyVAD
                from .voice.local_mic import LocalMicListener
                from .voice.turns import build_smart_turn, build_wake_gate

                smart_turn = build_smart_turn(self.settings.smart_turn_model)
                vad = EnergyVAD(end_of_turn=smart_turn, silence_ms=300, pre_roll_ms=450) if smart_turn else None
                self.mic = LocalMicListener(self.voice, vad=vad,
                                            wake_gate=build_wake_gate(self.settings.wake_model,
                                                                      self.settings.wake_threshold))
                self.mic.arbiter = self.stations  # the tablet heard the same "hey basil" louder: it answers
                # the mic to use whenever it's connected: the conversation speaker's own ("Speakers (EMEET" -> "EMEET")
                self.mic.preferred = self.settings.conversation_speaker.replace("Speakers (", "").strip(" ()")
                # the newest clips it sends Basil, kept on this PC to see what it really heard (Nov 29)
                self.mic.clip_dir = Path(self.settings.data_dir) / "voice_tests" / "live"
                # a phone call on the EMEET: the mic stops listening for "hey basil" until it ends
                self._unsubs.append(self.bus.subscribe("phone.call", self.mic.on_phone_call))
                try:
                    self.mic.start()
                except RuntimeError as exc:
                    log.warning("local microphone is off: %s", exc)
                    self.mic = None
        await self.run_gate_proof()
        self.started = True
        await self.bus.publish("app.started", {"hardware": self.hardware.mode, "brain": self.brain.available})

    async def run_gate_proof(self) -> list[dict[str, Any]]:
        """Prove each mapped lock and the garage waits for the user's yes (dry run, no network). Says a failure once."""
        from .gateproof import load_map, prove_gate, summary

        try:
            self.gate_proof = await prove_gate(load_map(self.settings.ha_entity_map))
        except Exception:  # noqa: BLE001
            log.exception("gate proof failed to run")
            self.gate_proof = [{"device": "gate proof", "entity": "", "gated": False,
                                "failures": ["the proof itself didn't run"]}]
        s = summary(self.gate_proof)
        if not s["ok"] and self.db.get_setting("gateproof.warned") != s["text"]:
            self.db.set_setting("gateproof.warned", s["text"])
            await self.notifier.notify("security", s["text"], urgent=True)
        elif s["ok"] and self.db.get_setting("gateproof.warned"):
            self.db.set_setting("gateproof.warned", "")  # fixed: the same failure coming back is said again
        return self.gate_proof

    def not_checked(self) -> list[dict[str, Any]]:
        """Proactive checks whose source was set up and is now failing or stale (Systems and the brief)."""
        from .servicemap import service_map
        from .unchecked import not_checked

        now = time.time()
        return not_checked(service_map(self, self.beats, now), now)

    async def _start_ha_mcp(self) -> None:
        from .hal.ha_mcp import MCPClient, register_mcp_tools

        client = MCPClient(self.settings.ha_url + self.settings.ha_mcp_path, self.settings.ha_token)

        async def confirm(remote: str, args: dict[str, Any], ctx: ToolContext, run: Any) -> Any:
            if ctx.source not in PERSON_SOURCES:
                return {"status": "refused", "reason": "unlocking or opening needs the user"}
            action = self.confirmations.request("ha_mcp", f"{remote} {args}", {"tool": remote, "args": args}, run,
                                                turn_id=ctx.turn_id, session=ctx.session)
            return pending_message(action.id, f"run {remote}", self.confirmations.pin_required)

        async def connect() -> list[str]:
            await client.initialize()
            return await register_mcp_tools(client, self.registry, confirm=confirm)

        async def attempt() -> bool:
            try:  # a Green that isn't answering never holds up Basil's start
                names = await asyncio.wait_for(connect(), 8)
            except Exception as exc:  # noqa: BLE001
                log.warning("Home Assistant MCP unavailable: %s", str(exc) or type(exc).__name__)
                return False
            log.info("Home Assistant MCP: %d tools", len(names))
            return True

        async def keep_trying() -> None:  # the network or the Green may come up after Basil does
            wait = 30.0
            while True:
                await asyncio.sleep(wait)
                if await attempt():
                    return
                wait = min(wait * 2, 600.0)

        if not await attempt():
            self._ha_mcp_retry = asyncio.get_running_loop().create_task(keep_trying(), name="ha-mcp-retry")

    async def stop(self) -> None:
        if (retry := getattr(self, "_ha_mcp_retry", None)) is not None:
            retry.cancel()
        watch = getattr(self, "loopwatch", None)
        if watch is not None:
            watch.stop()
        try:
            from .outbound import _installed, uninstall as uninstall_outbound

            if _installed.get("map") is self.outbound:
                self.outbound.save()
                uninstall_outbound()
        except Exception:  # noqa: BLE001
            log.debug("unhooking the outbound map failed", exc_info=True)
        try:  # anything still gathered goes out before the push subscription is dropped
            await self.notifier.stop_folding()
        except Exception:  # noqa: BLE001
            log.debug("flushing gathered notices on stop failed", exc_info=True)
        for unsub in self._unsubs:
            unsub()
        self.rules.stop()
        self.reactor.stop()
        await self.escalator.stop()
        if self.mic is not None:
            await self.mic.stop()
        try:  # first, so nothing being stopped gets restarted
            await self.watchdog.stop()
            await self.letters.stop()
            await self.quarterly.stop()
            await self.reportcard.stop()
        except Exception:  # noqa: BLE001
            log.exception("watchdog stop failed")
        for service in (self.reminders, self.skills, self.gym, self.briefing, self.checkins, self.scout, self.presence,
                        self.wake, self.vision, self.daily_move, self.inbox, self.curiosity, self.vitals, self.review,
                        self.mindmap_updater, self.headsup, self.rewind, self.backups, self.packages, self.flight,
                        self.utilities, self.utilitybills, self.subscriptions, self.vahub, self.taxdocs, self.usps, self.lockpin, self.lockincl, self.habackup, self.awaiting, self.selfcheck,
                        self.station_health, self.power, self.screens, self.milestones, self.leaveby, self.travelcard, self.staff,
                        self.pricewatch, self.pagewatch, self.missionteams, self.programradar, self.agenda_radar, self.nightshift, self.flightwatch, self.conditional,
                        self.bluetooth, self.garmin_sync, self.receipts, self.netwatch, self.claude_watch, self.surround,
                        self.localeval, self.jobradar, self.skillwriter):
            try:
                await service.stop()
            except Exception:  # noqa: BLE001
                log.exception("stopping %s failed", type(service).__name__)
        await self.focus.shutdown()
        self.spotify.stop()  # a request still waiting for the phone's Spotify to wake
        for name in ("_startup_task",):
            task = getattr(self, name, None)
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        await self.mcp.stop()
        await self.hardware.stop()
        await self.bus.drain()
        self.db.close()
        self.started = False
