"""BasilApp: builds every part of Basil from Settings and wires them together.

Tests build it with ``client=`` (a fake Anthropic client) and hardware overrides, so the
whole system runs with no API key, network, microphone, camera or devices.
"""
from __future__ import annotations

from . import paid

import asyncio
import contextvars
import importlib.util
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any

from . import stopcause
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
from .autonomy.leave_arrive import LeaveArrive
from .autonomy.motion_lights import MotionLights
from .integrations.gym import GymMode, GymPresence, register_gym_tools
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
from .cos._extra import extra
from .cos.cameramemory import CameraMemory, register_camera_memory_tool
from .cos.dryrun import instant as dryrun_instant
from .cos.lastturn import LastTurn
from .tools.house import pending_message, register_house_tools, summarize_state
from .tools.memory_tools import register_memory_tools
from .tools.reminders import ReminderService, register_reminder_tools
from .tools.system import register_system_tools
from .usage import UsageLedger
from .vision import SceneChangeDetector, VisionAnalyzer, VisionPipeline
from .voice.allowance import CreditSaver
from .voice.speed import top as top_speed
from .voice import VoicePipeline, build_stt, build_tts
from .voice.wakeword import for_name as wake_for_name

log = logging.getLogger(__name__)
LESSON_FITS: contextvars.ContextVar[bool] = contextvars.ContextVar("lesson_fits", default=False)  # see Corrections.before

# offline mode: said with "is the internet down?" while the line is down and a local mind is set up
OFFLINE_HELP = ("Meanwhile I try the local mind on this PC first, so answers are slower. Mail, the calendar, weather, "
                "Spotify and Garmin wait for the line; timers, reminders, tasks and notes still work.")

# said when no model can answer. Every "can still" here is checked by tests/test_nokey_local.py
NO_MODEL_REPLY = ("I can't answer that without an AI model. Without one I can still set timers and reminders, add "
                  "tasks and tell you the time, and the screens work. For conversation, open Settings and press "
                  "Check under \"Runs on this PC\" to start the free model on this PC, or paste an Anthropic API key "
                  "(paid, from console.anthropic.com) into the API key box there.")
_HELLO = re.compile(r"\W*(?:hello|hi|hey|yo|good (?:morning|afternoon|evening))(?: there)?(?:\W+(?P<name>\w+(?: \w+)?))?\W*", re.I)
NO_MODEL_HELLO = ("Hello! I'm {name}. I can already set timers and reminders, keep your tasks and tell you the time. "
                  "To talk about anything else I need a model. A free one runs on this PC: \"Set up the free model\" "
                  "takes you there.")


def no_model_reply(text: str) -> str:
    """A greeting gets one back, also with no model; anything else hears what still works."""
    said = _HELLO.fullmatch(text)
    named = (said["name"] or "").lower() if said else ""
    hello = said and (not named or named in {"basil", assistant().lower()})  # heard() already put the assistant's name back to its first one
    return NO_MODEL_HELLO.format(name=assistant()) if hello else NO_MODEL_REPLY


# The private build has ``cos/_private.py``; the public export leaves it out (scripts/private_modules.py).
def has_private() -> bool:
    return importlib.util.find_spec(f"{__package__}.cos._private") is not None


has_season = has_private


class BasilApp:
    _starting: set[asyncio.Task[Any]] = set()  # async starts still running: held so none is dropped mid-way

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
        from .clock import container_time_zone_note

        self.startup_notes: list[str] = []  # what start() tells the user once: a restored database, a config it skipped
        if clock is None and (note := container_time_zone_note(tz)):
            self.startup_notes.append(note)
            log.warning(note)
        self.bus = EventBus()
        from .backup import recover_database

        if note := recover_database(settings.db_path, Path(settings.data_dir) / "backups"):
            self.startup_notes.append(note)
        self.db = Database(settings.db_path)
        if not settings.user_name:  # the name comes from BASIL_USER_NAME, then what they told Basil, then the profile
            settings.user_name = (self.db.get_setting("user.name", "") or "").strip() or user_name(self.profile)
        from . import packs

        picked = packs.chosen(self.db)
        packs.apply_env(picked)  # the packs picked at first run switch their features on
        self.registry = ToolRegistry()
        self.registry.offer = packs.offer(picked)  # and a pack that wasn't picked keeps its tools from the model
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
        from .hal import readback

        self.hardware.home.confirm_fn = lambda: readback.enabled(self.db)  # Settings: check devices after a command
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
        self.brain.after_fn = self._wit_after
        self.brain.guard = paid.Guard(self.db, self.brain.over_budget,  # who may spend money
                                      lambda: float(getattr(settings, "daily_budget_usd", 0) or 0))
        from .brain.backup import BackupBrain

        # the backup brain: a small model on this PC answers when Claude can't be reached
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
            try:
                self.local_mind.use(picked)  # the model the user switched to on Systems (after its test run)
            except ValueError as exc:  # an abliterated or uncensored model: never used
                log.warning("%s", exc)
        elif self.local_mind is not None and getattr(settings, "local_llm_model_defaulted", False):
            self.local_mind.prefer_fast = True  # nobody chose: the installer's tactwell-fast once Ollama has it
        if self.local_mind is not None:  # a change proposed after reading mail or a page waits for a yes
            self.local_mind.confirmations = self.confirmations
        self.brain.local = self.local_mind
        from .brain.localeval import LocalEval, register_localeval_tools

        # the local quality gate: the local mind graded on the user's real questions against Claude's actual replies
        self.localeval = LocalEval(self.db, Path(settings.data_dir), lambda: self.local_mind,
                                   now_fn=lambda: self.clock.now())  # runs itself at 2 AM
        register_localeval_tools(self.registry, self.localeval)
        from .brain.tool_tiers import ToolUsage, register_tool_usage_tool

        # every tool call counted per day; the night pass moves tools between Claude's always-on and dormant sets
        self.registry.usage = ToolUsage(self.db, self.registry, today=lambda: self.clock.now().date())
        register_tool_usage_tool(self.registry)
        from .brain.switch import register_brain_tools, setting as brain_setting

        self.brain.mode_fn = lambda: brain_setting(self.db, "brain.mode", self.clock.now())
        from . import localfirst

        # the owner's own choice when there is one; else BASIL_LOCAL_JOBS decides (on: the model on this PC)
        self.brain.background_fn = lambda: (brain_setting(self.db, "brain.background", self.clock.now())
                                            if self.db.get_setting("brain.background", "")
                                            else localfirst.jobs_default())

        self.brain.claude_fallback_fn = lambda: (self.db.get_setting("brain.claude_fallback", "") or "") == "on"

        async def local_ready() -> bool:
            return self.local_mind is not None and await self.local_mind.ready()

        register_brain_tools(self.registry, self.db, self.clock, self.bus, local_ready)
        self.tts = tts or build_tts(settings)
        if hasattr(getattr(self.tts, "backend", None), "guard"):  # a cloud voice bills by the character
            self.tts.backend.guard = self.brain.guard
        from .voice import speed as voice_speed

        self.tts.speed = voice_speed.get(self.db)  # the user's speaking speed (1.2× unless they've changed it)
        from .voice.latency import LatencyLog

        self.voice_latency = LatencyLog(self.db)  # each phone turn timed: hearing, thinking, talking
        from . import measure

        # opt-in daily counts of how requests go (Basil → Settings; off by default)
        self.measure = measure.Measure(self.db, lambda: self.clock.now().date())
        from .busy import Busy

        self.busy = Busy()  # the user's turns in progress: a planned restart waits for them (supervise.py)
        self.bus.subscribe("brain.text", lambda _: measure.mark(audible=False))
        self.stt = stt or build_stt(settings.stt_backend, settings.whisper_model, settings.whisper_device)
        self.voice = VoicePipeline(self.bus, self.brain, self.stt, self.tts, self.hardware.speakers,
                                   self.confirmations, self.skills, wake_for_name(set_assistant(
                                       self.db.get_setting("assistant.name") or settings.wake_word),
                                       settings.wake_by_name),
                                   settings.pin_hash, settings.follow_up_s)
        self.voice.measure = self.measure
        self.voice.lights_fn = self._lights_on  # "turn off the light" with two on: which one, asked first
        self.voice.busy = self.busy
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
        # test's notice once real time passed it
        self.missed = MissedDigest(self.db, self.notifier, time_fn=lambda: self.clock.now().timestamp(),
                                   fmt=lambda ts: _dt.fromtimestamp(
                                       ts, self.clock.now().tzinfo).strftime("%a %I:%M %p").replace(" 0", " "))
        from .cos.since_left import SinceLeft

        self.since_left = SinceLeft(self.db, self.missed, time_fn=lambda: self.clock.now().timestamp())
        self.board = TaskBoard(self.db, self.bus)
        from .cos.docsin import DocsIn

        # off unless BASIL_DOCS_IN=on (read each time): a dropped file becomes a draft; a task is added only on approve
        self.docs_in = DocsIn(self.db, self.clock, self.brain, self.board, self.bus)
        from .companion.host import Beside

        self.beside = Beside(self)  # the hotkey's small window; off until the person turns it on
        self.loops = OpenLoops(self.db, self.bus)
        from .cos.promises import PromiseCatcher

        self.promises = PromiseCatcher(self.db, self.clock, self.loops, self.bus)
        self.mindmap = MindMapStore(self.db, self.bus, today_fn=lambda: self.clock.now().date())
        from .cos.fresh_start import FreshStart

        self.fresh = FreshStart(settings.fresh_start_plan or Path(settings.data_dir) / "fresh_start.yaml", self.db,
                                self.bus, today_fn=lambda: self.clock.now().date())
        self.reminders = ReminderService(self.db, self.bus, self.clock, self._reminder_fired)
        self.reminders.stop_cause = lambda since: stopcause.cause(since, self.clock.now().tzinfo,
                                                               restarts=stopcause.read_restarts)
        self.google = build_google(settings, self.clock)
        self._optional(self.google, "23-google-workspace")
        self.health = HealthStore(self.db)
        self.gym = GymMode(self.db, self.bus, self.clock, self.google, settings.gym_room,
                           settings.gym_session_keywords, settings.gym_idle_minutes)
        self.gym.presence = GymPresence(self.bus, self.clock, settings.gym_room)  # its door is set at start
        self.checkins = CheckinService(self.db, self.bus, self.clock, self.notifier, self.board, self.loops,
                                       self.reminders, self.google, settings.checkin_times,
                                       settings.gym_session_keywords)
        self.briefing = BriefingService(self.clock, self.bus, self.db, self.hardware.home, self.reminders,
                                        self.google, self.health, self.gym, self.brain, self.voice.say,
                                        settings.briefing_time, settings.display_name, self.board, self.loops,
                                        self.notifier)
        self.briefing.fresh = self.fresh
        # kept so stop() can cancel a mix still waiting for the briefing to finish (it waits up to three minutes)
        self.briefing.after_spoken = lambda text: setattr(self, "_mix_task", self.bus.spawn(self._morning_mix(text),
                                                                                          name="morning-mix"))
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
        from .bridge import Bridge

        self.bridge = Bridge(settings.workspace_dir, self.db, self.clock, self.google if real_gmail else None,
                             self.learning, self.curiosity, os.environ.get("BASIL_BRIDGE_ADDRESS", ""))
        self.bridge.notifier = getattr(self, "notifier", None)
        self.curiosity.bridge = self.bridge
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
        if hasattr(self.google, "lapsed_heads_up"):  # the real Google only: say it before the user asks and finds out
            self.headsup.extras.append(self.google.lapsed_heads_up)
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
        from .cos.inactivity import InactivityCheck

        self.headsup.inactivity = InactivityCheck(self.clock, self.fresh, smaller=self.smaller)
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
        self.headsup.extras.append(self.house_manual.heads_up)  # a warranty about to end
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
        from .cos.expenses import Expenses, register_expense_tools

        # receipts from the vendors the user named as business, totalled by month; read-only
        self.expenses = Expenses(self.db, self.clock, self.google if real_gmail else None)
        register_expense_tools(self.registry, self.expenses)
        from .cos.booking import Booking, register_booking_tools

        # open coaching hours to offer a lead, from the real calendar; drafts only
        self.booking = Booking(self.db, self.clock, self.google if getattr(self.google, "name", "") == "google" else None)
        register_booking_tools(self.registry, self.booking)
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
        from .cos.agenda import Agenda

        self.agenda = Agenda(self.clock, self.google)  # "what's tomorrow look like?": instant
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
        # plays on the speakerphone at the desk); "phone.call" on the bus while one is on
        self.telephony = Telephony(self.db, self.confirmations, bus=self.bus, notify=admin_notice)
        self._optional(self.telephony.driver, "23-phone-link")
        register_phone_tools(self.registry, self.telephony)
        # speak in the gap: a non-urgent notice waits out a call Basil placed or a meeting with other people
        self.notifier.busy = lambda: self.telephony.call_on or self.flight.in_meeting()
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
        from .repeats import RepeatGuard

        # Dec 11, "a broken record": no unasked line is said a third time in a week with nothing changed
        self.repeats = RepeatGuard(self.db, self.clock.now)
        self.notifier.repeats = self.repeats
        from .memory.silent import SilentLearning

        # Dec 11, "intelligent learning within him": what the user does with unasked lines, their rhythms, checked guesses
        self.silent = SilentLearning(self.db, self.clock, self.brain, self.google, settings.quiet_start)
        self.notifier.learner = self.silent
        self.briefing.repeats = self.repeats  # type: ignore[attr-defined]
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

        # part-time coaching jobs near Springfield: one paid web search a week (the user's yes), told only when new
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
        if not settings.api_token:  # one "Connect a phone" made earlier (basil/phone.py); .env's own token wins
            from .phone import saved_token

            settings.api_token = saved_token(self.db)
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

        self.mailwatch = MailWatch(self.db, self.notifier)  # "tell me when the internet bill email comes in"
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

        # Bluetooth on this PC: devices and batteries, the radio (the user only), and their phone in range counts as home
        self.bluetooth = Bluetooth(self.db, self.bus, self.clock)
        self._optional(self.bluetooth, "23-bluetooth-presence")
        register_bluetooth_tools(self.registry, self.bluetooth)
        self.presence.bt_near_fn = self.bluetooth.phone_near

        async def _someone_home() -> bool:  # the gym (its door) or motion in any room in the last ten minutes
            from .presence import recent_motion

            return self.gym.presence.occupied() or recent_motion(
                await self.hardware.home.get_state(), self.clock.now().timestamp(), ignore=self.gym.presence.ignore)

        self.presence.occupied_fn = _someone_home
        self.headsup.extras.append(lambda now: self.bluetooth.heads_up(now))
        if hasattr(self.hardware.speakers, "local_fn"):  # a Bluetooth speaker on this PC (the main speaker): Basil's voice goes there
            self.hardware.speakers.local_fn = self.bluetooth.speaker
        if hasattr(self.hardware.speakers, "stations_fn"):  # which station screens an urgent alert could reach
            self.hardware.speakers.stations_fn = lambda: [
                s["name"] for s in self.stations.status()["stations"] if s["online"]]
        if hasattr(self.hardware.speakers, "conversation_device"):  # answers to the PC mic: its own speakerphone
            self.hardware.speakers.conversation_device = self.settings.conversation_speaker
            from .hal import simulator as _sim

            # which speakers are Bluetooth: a desk answer never goes to one in another room (the main speaker)
            _sim.BLUETOOTH_NAMES = lambda: [d["name"] for d in self.bluetooth.connected() if d.get("kind") == "audio"]
        from .netwatch import NetWatch

        # the internet line: checked every 5 min, every 7 while it's down, a notice when it's back
        self.netwatch = NetWatch(self.db, self.bus, notify=lambda text: self.notifier.notify("network", text))
        # offline mode: while the line is confirmed down, every turn goes to the local mind first (Claude as fallback)
        self.brain.offline_fn = lambda: self.netwatch.online is False and self.flags.is_on("23-offline-mode")
        if hasattr(self.tts, "offline_fn"):  # offline, the cloud voice isn't tried: the local one speaks at once
            self.tts.offline_fn = self.brain.offline_fn
        self.tts.on_quota = self.cloud_voice_quota
        self.tts.saver = CreditSaver(self.tts, self.db)
        self.netwatch.enabled_fn = lambda: self.flags.is_on("23-offline-mode")
        if getattr(self.brain, "local", None) is not None:  # offline, the local mind gets no cloud tools (Dec 7)
            self.brain.local.offline_fn = self.brain.is_offline
        self.netwatch.offline_help = OFFLINE_HELP if getattr(self.brain, "local", None) is not None else ""
        from . import music

        # the user's Spotify (their own sign-in, PKCE): what's playing, and play / pause / skip on their devices when asked
        # (another service takes the same place: basil/music.py)
        self.spotify, register_music_tools = music.pick(settings.music_service, self.db)
        self._optional(self.spotify, "23-spotify")
        self.spotify.speaker_fn = self.bluetooth.speaker  # "on the main speaker" means this PC while the speaker hangs off it
        self.spotify.recent_speaker_fn = self.bluetooth.recent_speaker  # ...and while it reconnects (never the phone)
        self.spotify.music_speaker_fn = self.bluetooth.music_speaker  # ...and when Windows plays through something else
        self.spotify.route_fn = self._music_to_speaker  # then it's made Windows' default, and where it plays is checked
        self.voice.duck = self.spotify  # music on this PC goes down while Basil talks, then back up
        self.voice.music_near = settings.music_near  # ...where the main speaker is (Settings can change it at once)
        if register_music_tools is not None:
            register_music_tools(self.registry, self.spotify)
        from .surround import Surround, register_surround_tools

        # "surround sound on": what the main speaker plays also comes out of every other speaker on this PC, lined up in time
        # (a relay process listening to the main speaker; Spotify itself is never touched). The switch survives restarts.
        self.surround = Surround(self.db, data_dir=settings.data_dir)
        # "homework mode": desk surround and focus music on the main speaker
        self.surround.focus_music = lambda: self.spotify.play("my homework mix", "computer")
        register_surround_tools(self.registry, self.surround)
        # self.notifier is looked up when it's needed, not now
        self.surround.notify = lambda text: self.notifier.notify("note", text)
        # with surround on, the song also plays at this PC (the laptop, the LG): its mic is in the music's room
        self.voice.surround_fn = lambda: bool(self.surround.on)
        from .cos.driving import DrivingMode

        # Basil in the truck: "I'm driving" keeps every answer short and spoken until he's parked or home
        self.driving = DrivingMode(self.db, self.bus)
        self.bus.subscribe("presence.changed", self.driving.on_presence)
        from .cos.discreet import Discreet

        self.discreet = Discreet(self.db, self.bus)  # in public: the phone answers in text only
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
        self.motion_lights = MotionLights(self.bus, self.hardware.home)
        self.leave_arrive = LeaveArrive(self.bus, self.hardware.home, self.notifier)  # on presence home <-> away
        from .cos.lightshow import LightShows

        # "light show 1", "light show 2 [with a song]", "stop light show": lights only, one at a time
        self.light_shows = LightShows(self.hardware.home, self.clock, self.spotify)
        self.notifier.light_show = self.light_shows  # Basil keeps quiet while light show 2 plays
        self.voice.light_show_runner = lambda text: self.light_shows.answer(text, by_voice=True)  # type: ignore[attr-defined]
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
        from .autonomy.snooze import AlertSnoozes, register_snooze_tools

        snoozes = AlertSnoozes(self.db)
        self.reactor.snoozes = self.escalator.snoozes = snoozes
        register_snooze_tools(self.registry, snoozes)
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
        self.undo.board = self.board
        self.undo.google = self.google
        self.undo.after_undo = self.ladder.undone  # two undos of something unasked: ask first from then on
        self.camera_memory = CameraMemory(self.db, self.clock, bool(getattr(self.hardware, "simulated", False)),
                                          Path(self.settings.data_dir) / "camera_thumbs",
                                          lambda cam: self.hardware.cameras.get_frame(cam))
        register_camera_memory_tool(self.registry, self.camera_memory)
        register_house_tools(self.registry, self.hardware, self.confirmations, self.memory,
                             speak=self.voice.say, analyze=self.vision.analyze_now, journal=self.undo)
        register_undo_tools(self.registry, self.undo)
        from .tools.while_out import register_while_out_tools

        register_while_out_tools(self.registry, self.hardware, self.clock)  # "what happened while I was out?"
        self.presence.journal = self.undo  # away mode can be undone
        self.reactor.journal = self.undo  # "I turned on the porch light since … Undo?"
        from .autonomy.liberty import Liberty, register_liberty_tools

        # "I've taken the liberty": a do-and-tell action reported in one line with an Undo (ladder decides)
        self.liberty = Liberty(self.ladder, self.notifier)
        register_liberty_tools(self.registry, self.liberty, self.undo)
        register_file_tools(self.registry, self.workspace)
        from .tools.documents import VaultReader, expiring, register_document_tools

        register_document_tools(self.registry, self.workspace, self.db)  # his house papers, searched by question
        self.headsup.papers = lambda today: expiring(self.workspace, self.db, today)  # type: ignore[attr-defined]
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
        from . import automations

        self.automations: Any = None  # house rules in plain words (off unless BASIL_AUTOMATIONS=on)
        self.automation_model: Any = None
        if automations.enabled():
            from .automations.engine import Automations
            from .automations.sun import location
            from .automations.web import register_automation_tools, sentence_model

            lat, lon = location(self.settings.weather_lat, self.settings.weather_lon)
            self.automations = Automations(self.db, self.bus, self.clock, self.hardware.home, self.notifier, self.undo,
                                           presence=lambda: self.presence.state, lat=lat, lon=lon,
                                           google=self.google, usps=self.usps,
                                           sensor_lights=lambda: self.motion_lights.enabled)
            self.automation_model = sentence_model(self.brain)
            register_automation_tools(self.registry, self.automations, self.automation_model)
        self.senses: Any = None  # notices habits in the house and offers to take one over (off until switched on)
        if self.automations is not None or self.hardware.simulated:
            from .automations.engine import Automations
            from .automations.sun import location
            from .senses.service import Senses

            lat, lon = location(self.settings.weather_lat, self.settings.weather_lon)
            # the demo house shows it without the House rules card, so there it brings its own engine
            engine = self.automations or Automations(
                self.db, self.bus, self.clock, self.hardware.home, self.notifier, self.undo,
                presence=lambda: self.presence.state, lat=lat, lon=lon, google=self.google,
                sensor_lights=lambda: self.motion_lights.enabled)
            self.senses = Senses(self.db, self.bus, self.clock, self.hardware.home, self.notifier, engine,
                                 presence=lambda: self.presence.state,
                                 guests=lambda: bool(getattr(self, "guest", None) and self.guest.status()["on"]),
                                 calendar=lambda: self.google is not None and not self.hardware.simulated,
                                 station=self._last_voice)
            self.notifier.senses = self.senses
            self.notifier.speaker_rooms = lambda: getattr(self.hardware.speakers, "rooms", ())
        from .claude_inbox import ClaudeInbox
        from .tools.claude_code import ClaudeWatch, register_claude_code_tools

        # "Basil, tell Claude to …": the user's confirmed requests queue for Claude Code's overnight builder, ahead of the
        # roadmap, and Basil tells him what changed when a run closes one
        self.claude_inbox = ClaudeInbox(Path(self.settings.data_dir) / "claude_requests",
                                        Path(__file__).resolve().parent.parent / "CHANGELOG_AUTO.md",
                                        now_fn=self.clock.now)
        from .claude_runner import DaytimeRuns, game_running

        # in the daytime Basil starts the run himself, in the configured permission mode (live app only; never bypass)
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
        from .cos.shopping import ShoppingList, register_shopping_tools

        self.shopping = ShoppingList(self.db)
        self.shopping.undo = self.undo
        self.shopping.board = self.board
        register_shopping_tools(self.registry, self.shopping)
        from .cos.namedlists import NamedLists, register_named_list_tools

        self.named_lists = NamedLists(self.db)
        self.named_lists.undo = self.undo
        register_named_list_tools(self.registry, self.named_lists)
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

        async def speaker_room(a: dict[str, Any], c: Any) -> Any:
            from .switchboard import mic_for_room

            room = str(a.get("room") or "")
            mic = mic_for_room(room)
            if mic is None:
                return {"error": f"I can't place '{room}'. Say the kitchen, living room, office or gym."}
            self.switchboard.set("music_near", mic)
            where = {"pc": "the desk mic", "tablet": "the tablet's mic", "none": "no mic"}[mic]
            return {"edifier_room": room, "music_near": mic,
                    "note": f"Saved. Music now dips only when you talk to {where}."
                            + (" Out there it usually plays from the phone, not the PC." if mic == "none" else "")}

        self.registry.register(Tool(
            "speaker_room",
            "The user moved the main Bluetooth speaker to another room (\"I moved the speaker to the kitchen\"). Saves which mic "
            "shares its room, so music dips only when he talks near it. Then do anything else he asked (music, "
            "surround) with their own tools.",
            obj_schema({"room": {"type": "string", "description": "where the speaker is now, in the user's words"}},
                       ["room"]), speaker_room, category="house", skill_callable=False))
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
        from .cos.power import battery_capacity
        from .selfcheck import SelfCheck, pending_restart, signin_after_update_off
        from .servicemap import service_map

        jobs = ("reminders", "gym", "briefing", "checkins", "scout", "wake", "vision", "daily_move", "inbox",
                "curiosity", "vitals", "review", "mindmap_updater", "headsup", "rewind", "backups", "packages",
                "flight", "utilities", "utilitybills", "subscriptions", "awaiting", "lockpin", "lockincl", "habackup",
                # every other loop whose start() is safe to call again (not the voice or audio ones)
                "conditional", "presence", "garmin_sync", "vahub", "taxdocs", "usps", "power", "screens", "milestones",
                "leaveby", "travelcard", "pricewatch", "pagewatch", "missionteams", "programradar",
                "nightshift", "flightwatch", "receipts", "netwatch", "claude_watch", "selfcheck", "letters",
                "quarterly", "reportcard", "jobradar")
        # 4 AM: check himself, restart a crashed loop, repair an unreadable setting, report only if something's off
        self.selfcheck = SelfCheck(self.db, self.clock, Path(cfg.data_dir),
                                   services=lambda: service_map(self, self.beats),
                                   jobs=lambda: [(n, getattr(self, n)) for n in jobs if getattr(self, n, None) is not None],
                                   backups=self.backups, notify=self.notifier.notify,
                                   battery=battery_capacity, restart=pending_restart,
                                   signin_off=signin_after_update_off)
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
        self.milestones = Milestones(self.db, self.clock, self.bus, self.bond, self.fresh, speak=_say_if_home)


        async def _plan_changed(event: Any) -> None:
            await self.milestones.check()

        self.bus.subscribe("freshstart.changed", _plan_changed)
        from .cos.braindump import BrainDump, register_braindump_tools

        self.braindump = BrainDump(self.db, self.clock, self.brain, loops=self.loops, reminders=self.reminders,
                                   workspace=self.workspace, bond=self.bond)
        register_braindump_tools(self.registry, self.braindump)
        self.braindump.undo = self.undo  # a spoken memo can be taken back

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
        from .insights.patterns import register_pattern_tools

        register_pattern_tools(self.registry, self.db, self.google, self.clock)  # reads only the real calendar
        register_gym_tools(self.registry, self.gym)
        register_cos_tools(self.registry, self.board, self.loops, self.checkins, self.learning, journal=self.undo)
        from .cos.projects import ProjectFiles, register_project_tools

        self.projects = ProjectFiles(self.settings.workspace_dir)  # "start a project file on X"
        register_project_tools(self.registry, self.projects)
        from .cos.bedtime import register_bedtime_tools

        register_bedtime_tools(self.registry, self.db, self.clock, self.google, self.morningplan)
        from .cos.wakelight_run import WakeLight, register_wake_light_tools

        # the wake light: off until the user turns it on; only ever the one light or plug they picked. Its motion is
        # senses' history while senses is on, so a restart in the night keeps the evening
        self.wakelight = WakeLight(self.db, self.clock, self.hardware.home, self.bus, self.google, self.morningplan,
                                   away=lambda: getattr(getattr(self, "presence", None), "state", "") == "away",
                                   senses=lambda: getattr(self, "senses", None))
        register_wake_light_tools(self.registry, self.wakelight)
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
        from .integrations.fitlog import WorkoutLog, register_fitness_tools

        # "three sets of ten bench at 185", "ran 5k in 28 minutes": his own words into the lift log and the workouts
        self.workout_log = WorkoutLog(self.db, self.clock, self.lifts, self.health, self.gym.is_client_event)
        register_fitness_tools(self.registry, self.workout_log, self.google, self.board, self.loops)
        from .integrations.voicelog import WorkoutDrafts

        # off unless BASIL_TRAINING_LOG=on (read each time): a spoken workout is held until it is confirmed
        self.workout_drafts = WorkoutDrafts(self.workout_log, self.reminders, self.clock, self.bus)
        self.workout_log.drafts = self.lifts.drafts = self.workout_drafts
        from .cos.trainplan import TrainingPlan, register_plan_tools

        # a plan by week from a goal, with the next session taken from what was lifted; same switch as the voice log
        self.training_plan = self.workout_drafts.plan = TrainingPlan(self.db, self.clock, self.workout_drafts.on)
        register_plan_tools(self.registry, self.training_plan)
        self.briefing.training = self.workout_log  # the morning brief says what he trained yesterday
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
        self.season = None
        if has_season() and not self.generic:
            from .cos.season import Season, register_season_tools

            # a team's practices and games on the key dates; paperwork as open loops
            self.season = Season(self.keydates, self.loops, self.clock)
            register_season_tools(self.registry, self.season)
        drills = None  # the owner's own coaching module, left out of the public build like the season
        if has_season():
            from .cos.drills import Drills, register_drill_tools

            drills = Drills(self.db)
            if not self.generic:  # a coach's drill library: a new install doesn't start as one
                register_drill_tools(self.registry, drills)  # the user's drills, and practice plans built from them
        from .cos.contentcalendar import ContentCalendar, register_content_calendar_tools

        # two post ideas a week from their lifts, gym project and drills; only on ask, never posted
        self.contentcalendar = ContentCalendar(self.clock, self.trainingposts, self.projects, drills)
        register_content_calendar_tools(self.registry, self.contentcalendar)
        from .cos.programs import Programs, register_program_tools

        self.programs = Programs(self.workspace)  # a client's training program, as a page to print
        register_program_tools(self.registry, self.programs)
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

        # the scorecard: the user's KPIs, Basil's own and his staff's, from real data with a target and a status each
        self.kpis = KPIs(self.db, self.clock, health=self.health, habits=self.habits, crm=self.crm,
                         coursework=self.coursework, loops=self.loops, fresh=self.fresh, tasks=self.board,
                         usage=self.usage, budget=lambda: float(getattr(self.settings, "daily_budget_usd", 0) or 0),
                         selfcheck=self.selfcheck, log_path=Path(self.settings.data_dir) / "logs" / "basil.log")
        register_kpi_tools(self.registry, self.kpis)
        from .brain.governor import pace_heads_up

        self.headsup.extras.append(lambda now: pace_heads_up(self.db, now))  # a feature budget running out early
        from .cos.protein import ProteinPace

        # training days only: how far logged protein is from the user's own target while dinner is left
        self.protein = ProteinPace(self.db, self.clock, self.kpis._training_days)
        self.headsup.extras.append(self.protein.heads_up)
        from .cos.missions import Missions, register_mission_tools

        # the user's ambitions as missions, each with a status computed from the same real data as the scorecard
        self.missions = Missions(self.db, self.clock, crm=self.crm, fresh=self.fresh,
                                 kpis=self.kpis, google=self.google,
                                 seeds=None if self.settings.sample_data else [])
        if self.flags.is_on("23-strength-targets"):
            self.missions.strength_targets = self.strength_targets  # lift targets and pace on the Strength card
        if self.flags.is_on("23-va-mission"):
            self.missions.va = self.vahub  # the VA benefits mission, measured from the VA hub
        from .cos.namegrowth import NameGrowth

        self.namegrowth = NameGrowth(self.db, self.clock)
        self.missions.growth = self.namegrowth
        self.headsup.extras.append(self.namegrowth.heads_up)  # a stranger's new issue, on Today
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

        # "10 pages by Sunday": after his yes, the real count the morning after the deadline, no guilt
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

        # The user: as packages come in, the order to install the Black Friday gear in, ready-next first
        self.installplan = InstallPlan(self.db, self.packages, notify=lambda text: self.notifier.notify("package", text))

        # the welcome-home surprise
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
        from .cos.handled import Handled, register_handled_tools

        # work finished before the user asks (replies written, prep notes, follow-ups) and the one thing left; never sends
        self.handled = Handled(self.db, self.clock, bus=self.bus, google=self.google, inbox=self.inbox,
                               watch=self.awaiting, loops=self.loops, prep=self.meetingprep, missions=self.missions,
                               board=self.board, ladder=self.ladder, brain=self.brain, notifier=self.notifier,
                               flags=self.flags, sign=lambda: self.settings.display_name)
        self.briefing.__dict__.setdefault("extra_facts", {})["handled_for_you"] = self.handled.brief_fact
        register_handled_tools(self.registry, self.handled)
        from .cos.people import People, register_people_tools

        self.people = People(self.db, self.clock, seed=SAMPLE_PEOPLE if self.settings.sample_data else ())  # birthdays, gift ideas, last talked; nudges only if asked
        register_people_tools(self.registry, self.people)
        from .cos.whois import WhoIs

        self.inbox.who_fn = WhoIs(self.db)  # "mom", "coaching lead", "VA" beside each email's summary
        from .cos.familyrhythm import FamilyRhythm, register_family_rhythm_tools

        # Sam, Pat and Nia: dates, the last real conversation, a next touch only from the user's own notes
        register_family_rhythm_tools(self.registry, FamilyRhythm(self.people))
        self.headsup.people = self.people
        self.briefing.missions = self.missions  # the morning brief opens with today's one move per mission
        from .cos.network import NetworkMap, register_network_tools

        # who can help each mission, when they last talked, the next ask: from records the user already keeps
        self.network = NetworkMap(self.clock, crm=getattr(self, "crm", None), people=getattr(self, "people", None))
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

        # "coaching threads": mail, upcoming events and people filed under the mission they serve (read-only)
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

        # "local events": public local iCal feeds matched to missions (where clients gather)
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

        # "what can you do for coaching?": shipped features with their Try phrases, grouped by mission
        self.capmap = CapabilityMap(Path(__file__).resolve().parent.parent / "CHANGELOG_AUTO.md")
        register_capability_map_tools(self.registry, self.capmap)
        from .cos.evolution import Evolution, register_evolution_tools

        # "how have you changed?": night by night, before and after (tests, asks, upgrades), from the changelog
        self.evolution = Evolution(Path(__file__).resolve().parent.parent / "CHANGELOG_AUTO.md",
                                   nightly_fn=self.roadmap._nightly)
        register_evolution_tools(self.registry, self.evolution)
        self.leading = None
        extra("app.wire3", lambda app: None)(self)  # features only the private build has
        from .cos.momentum import Momentum

        self.missions.momentum = Momentum(self.db, self.clock, self.leading, self.focus)  # the cards' trend arrows
        from .cos.whatif import WhatIf, register_whatif_tools

        # "Acmeco 2nd shift vs Gymco plus coaching": both options side by side from the user's numbers (facts, no pick)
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
        from .cos.sensorwatch import SensorWatch

        self.headsup.sensors = SensorWatch(self.db, self.settings)  # a quiet motion or door sensor, named once
        from .cos.camerawatch import CameraWatch

        self.headsup.camerawatch = CameraWatch(self.db, self.settings)  # a camera that stopped sending video
        from .memory.glossary import Glossary, register_glossary_tools

        # the user's acronyms and names: meanings in live context, spelled out in summaries, said their way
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
        from .cos.resolve import Resolver, register_resolve_tools

        # "I already have my car": one call closes it on the plan, the chain, loops, questions, map and memories
        self.resolver = Resolver(self.db, self.clock, self.fresh, self.chains, self.loops, self.curiosity,
                                 self.mindmap, self.memory)
        register_resolve_tools(self.registry, self.resolver)
        from .cos.habits import register_habit_tools

        register_habit_tools(self.registry, self.habits)
        from .cos.review import register_review_tools

        register_review_tools(self.registry, self.review)
        self.presence.register_tools(self.registry)
        from . import protocols

        self.protocol_hooks = {"briefing": lambda: self.briefing.run(speak=True),
                               # plugs Goodnight switches off, from the device map ({"plug 4": "office lamp"})
                               "goodnight_plugs": (getattr(self.hardware.home, "map", None) or {}).get("goodnight_off")}
        from .cos.myprotocols import MyProtocols

        # the user's own named protocols: safe steps only (lights, modes, timers, focus, briefing, music), journaled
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

        from .cos.mission_modes import MissionModes

        # Multi-Surface Mission Modes: off until the user turns it on. Lights, speaker policy, HUD and phone only.
        self.mission_modes = MissionModes(
            self.db, self.bus, self.clock, self.hardware.home, self.hardware.speakers,
            notifier=self.notifier, google=self.google, meetingprep=self.meetingprep, focus=self.focus)
        self.notifier.mission_modes = self.mission_modes
        from .cos.alone import Alone
        from .cos.closeness import Closeness, register_closeness_tools
        from .cos.pushes import Pushes

        # personal in private channels (typed, the HUD, the phone app); a voice station only while they're home alone
        self.closeness = Closeness(
            self.db, self.clock, self.bond, self.mood, self.learning,
            Alone(self.clock, self.presence, self.guest, self.hardware.home, self.bluetooth, self.voice, self.google),
            Pushes(self.db, self.clock, self.strength_targets, self.habits, self.loops, self.memory, self.google, self.silent))
        register_closeness_tools(self.registry, self.closeness)
        # the morning judgment: the top three things worth saying, once a day, said only while they're home alone
        from .cos.judgment import MorningJudgment

        self.judgment = MorningJudgment(self.db, self.clock, self.briefing, self.closeness.pushes,
                                        self.closeness.alone, self.voice.say, self.hardware.home, self.bus)
        self.judgment.fits = getattr(self, "fits", None)  # sized tasks due today
        from .insights.patterns import WeeklyPattern

        self.judgment.patterns = WeeklyPattern(self.db, self.google, self.clock)  # one new pattern a week, at most

        from .cos.instant import Instant, uptime_instant

        # the everyday commands (time, timers, reminders, tasks, lights, thermostat) in code, under 300 ms
        self.instant = Instant(self.clock, self.db, self.reminders, self.board, self.hardware.home, self.undo,
                               mode_fn=lambda: self.hardware.mode)
        self.instant.user_name = self.settings.display_name
        self.instant.loops = self.loops
        self.instant.snoozes = self.reactor.snoozes
        self.instant.presence = self.presence
        self.instant.still_rooms = lambda: self.gym.presence.ignore
        self.instant.memory = self.memory
        for part in (self.expenses, self.booking, self.house_manual, self.terms, self.reading, self.waiting,
                     self.testimonials, self.pain, self.protein):
            part.undo = self.undo  # what they save by voice, "undo" takes back
        if self.leading is not None:
            self.leading.journal = self.undo
        from .cos.skillwriter import SkillWriter

        # three days of the same house settings by hand: a pending skill that does them, for the user to approve
        self.skillwriter = SkillWriter(self.db, self.skills, self.notifier,
                                       enabled=lambda: self.flags.is_on("23-skill-writer"))
        self.instant.extras.append(self.people.instant)  # "what's my sister's name?"
        self.instant.extras.append(self.coursework.instant)  # "what homework is due tomorrow?"
        self.instant.extras.append(self.bluetooth.instant)  # "what's on Bluetooth?", "turn Bluetooth off"
        self.instant.extras.append(self.shopping.instant)  # "add milk to the grocery list"
        self.instant.extras.append(self.named_lists.instant)  # "add socks to the packing list"
        # "surround sound on/off", "play the music everywhere": ahead of Spotify, whose "play …" would search for it
        self.instant.extras.append(self.surround.instant)
        self.instant.extras.append(self.spotify.instant)  # "what's playing", "play my lifting playlist", "next song"
        self.instant.extras.append(self.driving.instant)  # "I'm driving", "I'm parked"
        self.instant.extras.append(self.discreet.instant)  # "discreet mode", "you can talk now"
        self.instant.extras.append(self.power.instant)  # "is your laptop plugged in?"
        self.instant.extras.append(self.netwatch.instant)  # "is the internet down?"
        self.selfcheck.netwatch = self.netwatch
        self.instant.extras.append(self.selfcheck.instant)  # "what's your status?"
        self.instant.extras.append(self.focus.instant)  # "focus for 45 minutes", "be quiet for an hour"
        self.instant.extras.append(self.mission_modes.instant)  # "start workshop", "end mission"
        self.instant.extras.append(self.weather.instant)  # "what's the weather", "will it snow tomorrow"
        self.instant.extras.append(self.briefing.instant)  # "what's new since the brief?"
        from .cos.intercom import Intercom

        # "tell the living room dinner's ready": said on that room's speaker, no model call
        self.instant.extras.append(Intercom(self.hardware.home.room_ids, self.voice.say).instant)
        # offline, a cloud ask gets the honest line before anything (Spotify's own instant included) tries the line
        self.instant.extras.insert(0, self.netwatch.offline_instant)
        self.netwatch.saved += [x.offline_line for x in (getattr(self, "spotify", None), getattr(self, "eventsradar", None)) if x]
        self.instant.extras.append(self.waiting.instant)  # "what am I waiting on?"

        async def memo_private() -> bool:  # a shared station only when he's alone; never in discreet mode
            from .cos.closeness import PRIVATE, channel
            from .cos.hold import ASKED_ROOM, REQUEST_SOURCE

            if self.discreet.active:
                return False
            source, room = REQUEST_SOURCE.get(), ASKED_ROOM.get()
            alone = source == "voice" and room != "phone" and (await self.closeness.alone.read(room))["alone"] is True
            return channel(source, room, alone) == PRIVATE

        self.braindump.private = memo_private
        self.lastturn = LastTurn(self.db, self.undo._time)  # "what did you just do?"
        self.lastturn.private = memo_private
        self.workout_log.private = memo_private  # "when did I last work out?"
        self.instant.extras.append(self.workout_log.instant)
        self.instant.extras.append(self.workout_drafts.instant)  # "bench 185 for 3 sets of 5", then "yes"
        self.lastturn.undo, self.lastturn.redo = self.undo, self.instant.answer  # "no, I meant Friday"
        self.instant.extras.append(self.lastturn.instant)
        from .brain import taint
        from .memory.corrections import Corrections, register_correction_tools

        self.corrections = Corrections(self.memory, self.undo, self._real_names, self.bus)  # put right once, stays right
        self.corrections.reads = lambda name: taint.is_safe(name, self.registry.get(name))
        from .cos.checkins import in_quiet_hours as _quiet

        # a lesson is only ever asked about out loud outside quiet hours
        self.corrections.quiet = lambda: _quiet(self.clock.now(), self.settings.quiet_start, self.settings.quiet_end)
        self.corrections.instant_fix = self.lastturn.fixes
        self.corrections.drop_draft = self.workout_drafts.drop_fresh
        self.registry.adjust = self.corrections.fill  # a taught setting goes into the call ("rice timers are 18 minutes")
        if self.brain.local is not None:  # optional: only an embedding model already installed, never fetched
            self.corrections.embed = self.brain.local.embed
        if self.brain.local is not None:  # which lesson a reworded request means: the warm voice model picks a number
            self.corrections.pick = self.brain.local.pick_number
        self.instant.extras.insert(0, self.corrections.instant)  # "what have you learned?", "forget that one"
        register_correction_tools(self.registry, self.corrections)
        self.instant.extras.append(dryrun_instant)  # "what would you do if I said …": names it, runs nothing
        from .cos.figures import Figures  # "where did that number come from?": the source and date, in code

        self.instant.extras.append(Figures(self.db, self.clock, self.missions, self.kpis, self.lastturn).instant)

        async def memo_instant(t: str, person: bool) -> Any:  # "memo, call Dave tomorrow at 9", hands free
            out = await self.braindump.instant(t, person)
            if out and out[1] not in ("memo_read", "note_read"):
                await self.bus.publish("tasks.changed", {"source": "braindump"})
            return out

        self.instant.extras.append(memo_instant)

        async def archive_instant(t: str, person: bool) -> Any:  # "search everything for the ZWA-2"
            return await self.archive.instant(t, person) if self.flags.is_on("23-ask-the-archive") else None

        self.instant.extras.append(archive_instant)

        async def strength_instant(t: str, person: bool) -> Any:  # "how's my bench target?"
            return await self.strength_targets.instant(t, person) if self.flags.is_on("23-strength-targets") else None

        self.instant.extras.append(strength_instant)
        from .cos import barbell, pace

        self.instant.extras.append(barbell.instant)  # "what plates for 225?": barbell math, read-only
        if self.automations is not None:  # "if the garage door is open past 10 PM, notify me": a draft, switched off
            from .automations.web import instant as rule_instant

            self.instant.extras.append(rule_instant(self.automations))
        if self.senses is not None:  # "what have you noticed?", "is the house asleep?"
            from .senses.web import instant as senses_instant

            self.instant.extras.append(senses_instant(self.senses))
        self.instant.extras.append(pace.instant)  # "what pace is a 24 minute 5k?", read-only
        self.instant.extras.append(self.clientcheckins.instant)  # "how are my client check-ins?"
        self.instant.extras.append(self.testimonials.instant)  # "who should I ask for a testimonial?"
        self.instant.extras.append(self.taxwatch.instant)  # "how's my insurance renewal?", "my property taxes"
        self.instant.extras.append(self.headsup.sensors.instant)  # "are any sensors offline?", "batteries low?"
        self.instant.extras.append(self.terms.instant)  # "term checklist", "I got my books"
        if self.season is not None:  # "what's the practice schedule?", "team paperwork"
            self.instant.extras.append(self.season.instant)
        self.instant.extras.append(self.house_manual.instant)  # "the furnace filter is 16x25x1", "where's the shutoff?"
        from .tools.documents import asks_expiry, expiry_answer

        async def expiry_instant(t: str, person: bool) -> tuple[str, str] | None:
            if not person or not asks_expiry(t):  # no thread hop on every other sentence
                return None
            said = await asyncio.to_thread(expiry_answer, self.workspace, self.db, t, self.clock.now().date(),
                                           self.keydates.upcoming(days=366) if person else [])
            return (said, "search_documents") if said else None

        self.instant.extras.append(expiry_instant)  # "when does my insurance card expire?"
        self.instant.extras.append(self.walkthrough.instant)  # "what were the move-in meter readings?"
        self.instant.extras.append(self.contentcalendar.instant)  # "what should I post this week?"
        self.instant.extras.append(self.expenses.instant)  # "Squarespace is a business expense", "business expenses"
        self.instant.extras.append(self.booking.instant)  # "my coaching hours are ...", "what times can I offer?"
        self.instant.extras.append(self.reading.instant)  # "bookmark <link>", "what links did I save about ...?"
        from .cos.playernotes import PlayerNotes

        # private notes per athlete: instant only (no model tool, no card), hidden while guests are over
        self.player_notes = PlayerNotes(self.db, self.clock,
                                        lambda: bool(getattr(self, "guest", None) and self.guest.status()["on"]))
        self.player_notes.undo = self.undo
        self.instant.extras.append(self.player_notes.instant)  # "player note for Jake: ..."
        self.instant.extras.append(self.programs.instant)  # "build a 3 day program for Sam"
        self.instant.extras.append(self.training_plan.instant)  # "what's my workout today?", "swap squats for leg press"
        from .cos.endofday import EndOfDay

        # "shut down my day": what got done, what's first tomorrow; only when asked
        self.instant.extras.append(
            EndOfDay(self.db, self.clock, self.reminders, self.google, self.captainslog).instant)
        self.instant.extras.append(self.pain.instant)  # "log a sauna", "what does sauna do for my sleep?"
        self.instant.extras.append(self.protein.instant)  # "my protein target is 180", "how's my protein?"
        from .cos.housestatus import house_instant

        self.instant.extras.append(house_instant(self.hardware))  # "Basil, house": read-only, one breath, no model
        self.instant.extras.append(uptime_instant(lambda: self.vitals.started))  # "how long have you been running?"
        self.instant.extras.append(self.capmap.instant)  # "what can you do for coaching?": the map, in code
        from .voice.allowance import resets_on

        self.keydates.voice_reset = lambda: resets_on(self.db)
        self.instant.extras.append(self.keydates.instant)  # "what's my next deadline?", "when does it reset?"
        self.instant.extras.append(self.evolution.instant)  # "how have you changed?": before and after, in code
        if self.leading is not None:  # the private build's
            self.instant.extras.append(self.leading.instant)  # "leading indicators", "log 3 doors knocked"
        self.instant.extras.append(self.namegrowth.instant)  # "how's Tactwell doing?": GitHub's last answer
        from .cos.onme import OnMe

        self.onme = OnMe(self.clock, self.confirmations, self.loops, self.promises, self.namegrowth)
        self.onme.private = memo_private
        self.instant.extras.append(self.onme.instant)  # "what's waiting on me?"
        from .cos.putaway import PutAway

        self.putaway = PutAway(self.clock, self.db, self.undo)
        self.putaway.private = memo_private
        self.instant.extras.append(self.putaway.instant)  # "where's my passport?"
        from .cos.ifpcdied import IfPcDied

        self.ifpcdied = IfPcDied(self.backups, Path(__file__).resolve().parent.parent,
                                 house=getattr(self, "habackup", None))
        self.instant.extras.append(self.ifpcdied.instant)  # "what would I lose if this PC died?", "are my backups good?"
        from .cos.restartsafe import RestartSafe

        self.restartsafe = RestartSafe(self.reminders, Path(cfg.data_dir) / "overnight.lock")
        self.instant.extras.append(self.restartsafe.instant)  # "is it safe to restart the PC?"
        from .cos.demos import Demos

        self.instant.extras.append(Demos(self).instant)  # "my operating manual", "my odds": read-only, in code

        from . import measure

        async def protocol_runner(text: str) -> str | None:
            # first: a dictated entry's words ("log 3 doors knocked") must not run as commands
            clog = getattr(self, "captainslog", None)
            if clog is not None and self.flags.is_on("23-captain-s-log"):
                from .cos.hold import PERSON as _log_person, REQUEST_SOURCE as _log_source

                logged = clog.dictate(text, _log_source.get() in _log_person)
                if logged:
                    return logged
            from .cos.hold import PERSON as _show_person, REQUEST_SOURCE as _show_source

            if _show_source.get() in _show_person and _show_source.get() != "voice":  # voice asks on its own path
                shown = await self.light_shows.answer(text)
                if shown:
                    return shown
            if protocols.is_status_request(text):  # "Basil, status": an instant readout, no model call
                measure.note("system")
                return await self.status_report()
            if self.flags.is_on("23-instant-commands") and not LESSON_FITS.get():  # a learned fix goes the full way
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

                if _lead_source.get() in _lead_person:  # "talked to Mike at the gym about coaching, follow up Tuesday"
                    captured = self.pipeline.capture(text)
                    if captured:
                        return self.pipeline.spoken(captured)
            if protocols.is_next_move_request(text) and self.fresh.available:  # "what's next?": instant
                return self.daily_move.text() or "Nothing left on the Fresh Start plan. Enjoy it."
            if protocols.is_acknowledgement(text) and self.escalator.open:
                n = self.escalator.acknowledge()
                return f"Understood. I'll stop chasing {'that alert' if n == 1 else f'those {n} alerts'}."
            snooze_s = protocols.snooze_request(text)
            if snooze_s:  # "snooze that for an hour": what's being chased, or what was said lately (Dec 8)
                from .autonomy.snooze import NEVER as _never_snoozed

                chased = {k: v.get("anomaly") or {} for k, v in self.escalator.open.items()}
                # nothing that happened while the house was away is ever snoozed (snooze-away-alerts)
                keys = [k for k in dict.fromkeys([*chased, *self.rules.recent(3600)])
                        if not (chased.get(k, {}).get("away") or chased.get(k, {}).get("kind") in _never_snoozed
                                or k.startswith(("motion_away:", "door_away:")))]
                if keys:
                    for key in keys:
                        self.escalator.drop(key)
                        self.rules.snooze(key, snooze_s)
                    span = protocols.snooze_span(snooze_s)
                    return f"Okay, I'll leave {'that alert' if len(keys) == 1 else f'those {len(keys)} alerts'} for {span}."
                if "alert" in text.lower():
                    return "There's no alert to snooze right now."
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
            player = getattr(self, "briefing_player", None)
            if player is not None:  # after a spoken briefing: "next", "skip to health", "back"
                from .cos.hold import REQUEST_SOURCE

                chapter = player.answer(text, REQUEST_SOURCE.get())
                if chapter:
                    measure.note("briefing")
                    return chapter
            from .undo import is_undo_request

            if is_undo_request(text):  # "Basil, undo that": instant, offline, never unlocks or opens
                undone = await self.undo.undo()
                measure.note("system", "success" if undone.get("undone") else "")
                return undone["text"]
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
            missions_on = getattr(self, "mission_modes", None)
            if missions_on is not None:  # "start workshop", "end mission": only after the user turns Mission Modes on
                from .cos.hold import REQUEST_SOURCE as _mission_source

                mission_said = await missions_on.answer(text, _mission_source.get())
                if mission_said:
                    return mission_said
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
                    measure.note("pc")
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
                    measure.note("mail_calendar")
                    return styled
            wake_light = getattr(self, "wakelight", None)
            if wake_light is not None:  # "not tomorrow", "let me sleep until 8", "why did you wake me then?"
                from .cos.hold import REQUEST_SOURCE as _wake_source

                woke = await wake_light.answer(text, _wake_source.get())
                if woke:
                    return woke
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
            if missions is not None:  # "how's coaching?", "full report": numbers first, offline, no model call
                from .cos.missions import voice_request
                if voice_request(text) is not None:
                    await missions.refresh_calendar()  # cached; lets a training move name today's free time
                said = missions.answer(text)
                if said:
                    return said
            handled = getattr(self, "handled", None)
            if handled is not None:  # "what did you handle?", "what's left for me?": instant
                handled_said = handled.answer(text)
                if handled_said:
                    return handled_said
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
            if threads is not None and self.flags.is_on("23-inbox-into-missions"):  # "coaching threads"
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
            shift = getattr(self, "nightshift", None)
            if shift is not None:  # "night shift: <job>" queues; "what did the night shift do?": instant, no model
                from .cos.hold import PERSON as _shift_person, REQUEST_SOURCE as _shift_source

                shift_said = shift.answer(text, _shift_source.get() in _shift_person)
                if shift_said:
                    return shift_said
            factory = getattr(self, "draftfactory", None)
            if factory is not None:  # "draft a flyer about …": one model call, saved to the workspace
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
                    measure.note("mail_calendar")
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
            agenda = getattr(self, "agenda", None)
            if agenda is not None:  # "what's tomorrow look like?" / "do I have anything after 5?"
                day_said = await agenda.answer(text)
                if day_said:
                    measure.note("mail_calendar")
                    return day_said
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

                if LESSON_FITS.get():
                    return None  # a learned setting fits: the model takes it with the request
                return await self.scenes.answer(text, REQUEST_SOURCE.get())  # a described scene, else the brain
            before = await self.undo.snapshot()
            result = await protocols.run(found, self.hardware.home, self.clock, source="voice", hooks=self.protocol_hooks)
            await self.undo.record_house(f"{found.key} protocol", before, source="voice")
            await self.bus.publish("protocol.ran", result)
            measure.note("house", "failure" if result.get("failed") else "success")
            return result["text"]

        turns: dict[str, Any] = {}  # per station: a request no instant answer took, on its way to the model

        async def voice_runner(text: str) -> str | None:
            from .cos.hold import ASKED_ROOM

            session = f"voice:{ASKED_ROOM.get()}"
            turn = turns[session] = await self.corrections.before(text, "voice", session)
            if turn.ask or turn.fixed and not turn.text:  # the answer to a lesson question, or a question of ours
                turns.pop(session, None)
                return turn.ask or "Okay."
            fits = LESSON_FITS.set(turn.covered)
            try:
                said = await protocol_runner(turn.text)
            finally:
                LESSON_FITS.reset(fits)
            if said:  # a spoken instant answer publishes no "brain.done": "pin that" still reaches it
                turns.pop(session, None)
                await self.corrections.after(turn, said, session=session)
                said = turn.say(said)
                self.pins.shown(said)
            return said

        async def voice_ask(text: str, session: str, source: str, room: str) -> Any:
            turn = turns.pop(session, None)
            if turn is None or turn.spoken != text:
                turn = await self.corrections.before(text, source, session)
            put = {"heard": text} if turn.text != text else {}
            reply = await self.voice.brain.ask(turn.text, session=session, source=source, room=room, **put)
            await self.corrections.after(turn, reply.text, getattr(reply, "tool_calls", None), session=session)
            return reply

        self.voice.ask_fn = voice_ask  # type: ignore[attr-defined]
        self.voice.protocol_runner = voice_runner  # type: ignore[attr-defined]
        self.voice.alarm_fn = self.instant.alarm  # type: ignore[attr-defined]  # a bare "330 pm": an alarm
        self.voice.take_back_alarm_fn = self.instant.take_back_alarm  # type: ignore[attr-defined]  # "never mind"


        async def wake_up() -> None:
            result = await protocols.run(protocols.PROTOCOLS["morning"], self.hardware.home, self.clock,
                                         source="scheduler", hooks=self.protocol_hooks)
            await self.bus.publish("protocol.ran", result)

        self.wake = protocols.WakeUp(self.clock, self.db, self.settings.wake_time, self.settings.wake_days, wake_up,
                                     is_away=lambda: self.presence.state == "away")
        self.presence.report_fn = lambda: self.status_report(unasked=True)  # the welcome-home line
        from .cos.first_arrival import FirstArrival

        self.first_arrival = FirstArrival(self.db, self.clock, self.hardware.home, self.notifier, self.fresh,
                                          self.utilities)
        self.run_protocol_text = protocol_runner
        register_mindmap_tools(self.registry, self.mindmap, self.mindmap_updater)
        if self.google is not None:
            register_google_tools(self.registry, self.google, self.clock)
            if self.bridge.google is not None:  # real mail only, never the fixture's
                self.bridge.register_tools(self.registry, self._gate_google_write)
            if getattr(self.google, "write", False):
                from .integrations.google import register_google_write_tools

                register_google_write_tools(self.registry, self.google, self._gate_google_write,
                                            tz=self.clock.tz.key if hasattr(self.clock.tz, "key") else "",
                                            at_once=lambda: self.ladder.may_act("calendar_adds")
                                            and not self.confirmations.pin_required,
                                            journal=lambda: getattr(self, "undo", None))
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

    async def _local_tier(self) -> None:
        """This PC's hardware tier (read-only queries), then the router's picks from what Ollama has."""
        from .brain.hwtier import detect

        self.local_mind.hw = await asyncio.to_thread(detect)
        await self.local_mind.plan_routes()

    def _on_wake(self) -> None:
        """The wake word was heard: get the slow parts ready while the user is still talking."""
        self._warm_voice()
        self._warm_local_mind()

    def _warm_voice(self) -> None:
        warm = getattr(self.tts, "warm_up", None)
        if warm is not None:
            self.bus.spawn(warm(), name="voice-warm")

    def _warm_local_mind(self) -> None:
        """The wake word was heard: start loading the local voice model now (brain/warm.py), when it's the one that
        will answer (the Local choice, or offline) and no game needs the memory."""
        from .brain import firstsound

        if self.local_mind is None or self.brain.first_mind("voice") != "local":
            return
        plan = self.local_mind.hw is not None
        if not plan and not firstsound.enabled():
            return
        from .claude_runner import game_running

        async def warm() -> None:
            if not await asyncio.to_thread(game_running):  # it runs tasklist: never on the event loop
                if plan:
                    await self.local_mind.warm_on_wake()
                await self.local_mind.prefill()  # with the faster first sound on: the prompt's start, read ahead

        self.bus.spawn(warm(), name="local-warm")

    async def _gate_google_write(self, kind: str, description: str, params: dict[str, Any], run: Any,
                                 ctx: ToolContext) -> dict[str, Any]:
        action = self.confirmations.request(kind, description, params, run, turn_id=ctx.turn_id, session=ctx.session)
        return pending_message(action.id, description, self.confirmations.pin_required)

    async def _reminder_fired(self, payload: dict[str, Any]) -> None:
        if payload["kind"] == "missed":  # on the screen and phone only; held in quiet hours
            await self.notifier.notify("reminder", payload["text"], speak=False)
            return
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

    async def _wit_line(self, text: str, source: str, room: str | None) -> str:
        """This turn's wit line: the answer is always written with wit off (a remark, if any, is made apart and added
        after it: _wit_after); a person who sounds stressed or rushed gets the kinder plain line."""
        from .brain import wit
        from .brain.persona import wit_level, wit_line

        if wit_level(self.db) == "off" or source not in PERSON_SOURCES:
            return wit_line("off")
        why = wit.mood_of(text)
        return wit.Cue(False, f"they sound {why}" if why else "").line()

    async def _lights_on(self) -> dict[str, bool]:
        """Room -> on, for each room with a light."""
        rooms = (await self.hardware.home.get_state()).get("rooms") or {}
        return {room: bool(r["light"].get("on")) for room, r in rooms.items()
                if isinstance(r, dict) and isinstance(r.get("light"), dict) and not r.get("no_light")}

    async def _wit_after(self, said: str, source: str, room: str | None, reply: Any) -> str:
        """One dry aside after the answer, or "": code picks the moment from what was said, what the tools returned
        and the answer itself (brain/wit.py), and a second short call that sees only the fact writes it."""
        from .brain import wit
        from .brain.persona import wit_level
        from .cos.closeness import SHARED, channel

        level = wit_level(self.db)
        local = getattr(self.brain, "local", None)
        if level == "off" or source not in PERSON_SOURCES or local is None:
            return ""
        calls = list(getattr(reply, "tool_calls", None) or [])
        shared = channel(source, room) == SHARED
        esc = getattr(self, "escalator", None)
        wrong = bool(getattr(esc, "open", None)) or any(c.get("ok") is False for c in calls)
        told = " ".join([reply.text, *(str(c.get("result") or "") for c in calls)])
        log_ = wit.WitLog(self.db)
        cue = wit.choose(said, told, wit.day_facts(self.db, self.clock.now(), personal=not shared), level,
                         wrong=wrong, shared=shared, used=log_.used(), hour=self.clock.now().hour, **log_.state())
        line = ""
        results = " ".join(str(c.get("result") or "") for c in calls)
        if cue.allowed and cue.fact is not None and not wit.answered(reply.text, said, results, cue.fact.text):
            cue = wit.Cue(False, "the answer wasn't said first")  # an aside never stands in for a missing answer
        if cue.allowed and cue.fact is not None:
            try:
                raw = await asyncio.wait_for(local.complete(wit.REMARK_SYSTEM, wit.remark_prompt(cue.fact),
                                                            wit.REMARK_MAX_TOKENS, role="voice"), wit.REMARK_WAIT_S)
            except Exception:  # noqa: BLE001 - no aside is the plain answer, never a failure
                log.debug("wit aside failed", exc_info=True)
                raw = ""
            line = wit.check_remark(raw, cue.fact, said, reply.text, log_.said())
        log_.turn(cue if line else wit.Cue(False, "no aside said"))
        if line:
            log_.aside(line)
        return line

    async def _context(self, text: str, source: str, room: str | None) -> str:
        """Per-turn context sent as a system message (time, house, rules, memories, tasks)."""
        if source == "voice":  # where he is, in his words: the PC mic's room key reads "living_room"
            from .voice.pipeline import heard_at

            where = heard_at(room)
            first = "source: voice" + (f", heard at {where}" if where else "")
        else:
            first = f"source: {source}" + (f", room: {room}" if room else "")
        from .clockline import clock_line

        try:
            mode = str((await self.hardware.home.get_state()).get("mode") or "")
        except Exception:  # noqa: BLE001 - no house: no mode
            mode = ""
        lines = [first,
                 f"now: {self.clock.now().strftime('%A %Y-%m-%d %H:%M %Z').strip()}",
                 # in words, with the part of the day: the model took "night" from old turns at 1 PM (Dec 7)
                 clock_line(self.clock.now(), heard_at(room) if source == "voice" else "", mode),
                 f"hardware: {self.hardware.mode}; autonomy policy: {self.settings.effective_autonomy}"]
        ladder = getattr(self, "ladder", None)
        if ladder is not None:
            lines.append(ladder.context_line())
        driving = getattr(self, "driving", None)
        if driving is not None and driving.active:  # in the truck: short and spoken, nothing to look at
            lines.append(driving.context_line())
        closeness = getattr(self, "closeness", None)
        took_back = close_lines = None
        if closeness is not None:  # the channel (private or a shared station), and in private what knowing them adds
            took_back = closeness.take_back(text, source)  # "forget that" after an answer they gave
            # alongside the rest of this context, so a slow calendar or house never adds to the wait
            close_lines = asyncio.ensure_future(asyncio.wait_for(closeness.context(text, source, room, took_back), 2.0))
        learned = None if took_back else await self.learning.observe(text, source)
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
            # the open front door was restated on every unrelated ask (Dec 7): the alerts say a change once
            lines.append("The house state above is for answering questions about the house. Don't bring up an open "
                         "door, a lock or a light on your own: alerts already told the user once.")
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
        lines.append(await self._wit_line(text, source, room))
        from .brain.persona import closeness_level, closeness_line

        lines.append(closeness_line(closeness_level(self.db)))  # reserved, warm or close: the user's choice
        where = self.presence.describe()
        if where:
            lines.append(f"presence: {where} (from the phone's Tailscale connection)")
        waiting = self.board.needs_you()
        if waiting:
            lines.append(f"tasks waiting on the user: {len(waiting)} (first: {waiting[0]['title']})")
        active = self.gym.active()
        if active:
            lines.append(f"gym session in progress with {active['client']}")
        if self.gym.presence.occupied():
            lines.append("the user is in the gym (from its door sensor)")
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
        rhythms = self.silent.context_block()  # what the silent learning loop knows of their rhythms (capped)
        if rhythms:
            lines.append(rhythms)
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
        if close_lines is not None:
            try:
                lines[1:1] = await close_lines
            except Exception:  # noqa: BLE001 - a timeout included: the turn gets the discreet default
                from .cos.closeness import channel, channel_line

                lines[1:1] = [line for line in [channel_line(channel(source, room))] if line]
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

        text = heard(text)
        started = self.undo._time()
        if source not in PERSON_SOURCES:
            return await self._chat(text, session, source, images, room)
        own = not split_shared(text, bool(images))[1]
        with self.busy.turn():  # a planned restart waits for this reply
            # what corrections taught goes in first; a shared item is never the user talking, so it neither teaches nor changes
            turn = await self.corrections.before(text, source, session) if own else None
            if turn and (turn.ask or turn.fixed and not turn.text):
                # a lesson that may fit is asked about, never acted on; a no to that question does nothing
                return {"text": turn.ask or "Okay.", "protocol": True, "asked": bool(turn.ask), "tool_calls": []}
            fits = LESSON_FITS.set(bool(turn and turn.covered))
            try:
                out = await self._chat(turn.text if turn else text, session, source, images, room,
                                       **({"heard": text} if turn and turn.text != text else {}))
            finally:
                LESSON_FITS.reset(fits)
        if turn:
            self.lastturn.record(text, out, started)  # "what did you just do?"
            await self.corrections.after(turn, str(out.get("text") or ""), out.get("tool_calls"), session=session)
            out["text"] = turn.say(str(out.get("text") or ""))
            if turn.learned:
                out["learned"] = turn.learned
        return out

    async def _real_names(self, where: str) -> list[str]:
        """What things are really called, per part of life: a lesson never points one of these at something else."""
        if where == "house":
            state = await self.hardware.home.get_state()
            return [*state.get("rooms", {}), *state.get("switches", {})]
        if where == "tasks":
            fresh = self.board.clock.now().timestamp() - 86400 if getattr(self.board, "clock", None) else time.time() - 86400
            return [str(t["title"]) for t in self.board.list(include_done=True)
                    if t["state"] != "done" or (t["updated_at"] or 0) > fresh]  # one just ticked off is still real
        if where == "workouts":
            from .integrations.voicelog import LIFTS

            return [*LIFTS, "run", "ride", "row machine"]
        if where == "documents":
            from .tools.documents import _files

            return [Path(name).stem.replace("-", " ") for name, _ in await asyncio.to_thread(_files, self.workspace)]
        return []

    async def _chat(self, text: str, session: str, source: str, images: list[tuple[bytes, str]] | None,
                    room: str | None, heard: str = "") -> dict[str, Any]:
        from . import measure
        from .security import PERSON_SOURCES
        from .share_images import split_shared
        from .undo import is_undo_request

        words, shared = split_shared(text, bool(images))  # a share's content is never the user talking (SR9)
        turn = self.measure.heard(session, text) if source in PERSON_SOURCES and not shared else None
        if shared:
            said = None  # nor a command: no protocol runs off it
        elif source not in PERSON_SOURCES and is_undo_request(text):
            said = None  # only the user can ask for an undo; a background turn falls through to the (refusing) tool
        else:
            from .cos.hold import ASKED_ROOM, REQUEST_SOURCE

            token = REQUEST_SOURCE.set(source)  # fast paths that write (a calendar hold) check who asked
            where = ASKED_ROOM.set(room)
            try:
                said = await self.run_protocol_text(text)
            finally:
                REQUEST_SOURCE.reset(token)
                ASKED_ROOM.reset(where)
        if said:  # protocols are instant and never need the model
            await self.bus.publish("brain.done", {"session": session, "text": said, "protocol": True})
            self.measure.finish(turn)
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
                    reply = no_model_reply(text)
                # "setup": the screen puts one button under it, to the free model on this PC
                out = {"text": reply, "offline": True, **({} if learned else {"setup": "model"})}
                await self.bus.publish("brain.done", {"session": session, **out})
                return out
        try:
            reply = await self.brain.ask(text, session=session, source=source, room=room, images=images,
                                         outside="a shared item" if shared else "", words=words if shared else "",
                                         **({"heard": heard} if heard else {}))
        except Exception as exc:
            measure.note("chat", "failure")
            self.measure.finish(turn, answered=False)
            from .brain.backup import claude_unreachable

            # line down and no mind on this PC: say so, never hand the screen an error
            if source not in PERSON_SOURCES or not self.netwatch.offline() or not claude_unreachable(exc):
                raise
            from .netwatch import NO_MIND_REPLY

            await self.bus.publish("brain.done", {"session": session, "text": NO_MIND_REPLY, "offline": True})
            return {"text": NO_MIND_REPLY, "offline": True}
        measure.note_brain(reply, self.registry)
        self.measure.finish(turn)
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

    async def cloud_voice_quota(self, out: bool) -> None:
        """Tell the user once when the cloud voice's monthly allowance is why Basil sounds different; again only after it
        has worked in between. Recorded and pushed, never spoken."""
        told = self.db.get_setting("cloud_voice_quota_told") == "1"
        if out == told:
            return
        self.db.set_setting("cloud_voice_quota_told", "1" if out else "")
        if out:
            await self.notifier.notify("note", "The ElevenLabs allowance for this month is used up, so I'm speaking in "
                                       "my local voice.", speak=False)

    async def _check_backup_voice(self) -> None:
        """Tell the user once when the local voice that stands in for the cloud one doesn't load; again only after it
        has worked in between."""
        check = getattr(self.tts, "check_backup", None)
        ok = await check() if check is not None else None
        if ok is None:
            return
        told = self.db.get_setting("backup_voice_told") == "1"
        self.db.set_setting("backup_voice_told", "" if ok else "1")
        if not ok and not told:
            await self.notifier.notify("note", "My backup voice didn't load. If the cloud voice runs out, the "
                                       "speakers will stay silent until it's fixed.")


    async def state(self) -> dict[str, Any]:
        house = await self.hardware.home.get_state()
        return {
            "house": house,
            # a house nobody can read shows on the HUD as not connected, whatever mode asked for it
            "hardware": "off" if house.get("connected") is False else self.hardware.mode,
            "brain_available": self.brain.available,
            "brain_local": self.brain.mode() == "local",  # the model on this PC answers: no key is not a fault
            "model": self.settings.model,
            "autonomy": self.settings.effective_autonomy,
            "pin_required": self.confirmations.pin_required,
            "pending": [a.to_dict() for a in self.confirmations.list_pending()],
            "tasks": self.board.list(include_done=False),
            "task_counts": self.board.counts(),
            "loops": self.loops.list(),
            "mindmap_counts": self.mindmap.counts(),
            "gym_active": self.gym.active(),
            "gym_occupied": self.gym.presence.occupied(),
            "quiet_hours": {"start": self.settings.quiet_start, "end": self.settings.quiet_end,
                            "now": self.notifier.quiet()},
            "tts": self.tts.name,
            "voice_speed": min(getattr(self.tts, "speed", 1.0), top_speed(self.tts)),
            "voice_speed_max": top_speed(self.tts),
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
            "mission_modes": self.mission_modes.status() if getattr(self, "mission_modes", None) else {"enabled": False},
        }

    async def status_report(self, unasked: bool = False) -> str:
        """A one-breath status readout (no model call): house, what needs you, what's next. JARVIS-style.

        ``unasked`` is the welcome-home line: past the house itself, each part leaves out what the user muted and what
        the repeat guard has heard twice already with nothing changed (Dec 11: "a broken record")."""
        state = await self.hardware.home.get_state()
        bits: list[str] = []
        unlocked = [info.get("name", d) for d, info in state.get("locks", {}).items() if info.get("locked") is False]
        if unlocked:
            bits.append(f"{' and '.join(unlocked)} {'is' if len(unlocked) == 1 else 'are'} unlocked")
        ajar = [str(i.get("name", d)).lower() for d, i in (state.get("doors") or {}).items() if i.get("open")]
        if ajar:
            bits.append(f"the {' and the '.join(ajar)} {'is' if len(ajar) == 1 else 'are'} open")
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
        elif not bits and not simulated and not state.get("locks") and state.get("doors"):  # sensors, no locks
            bits.append("the doors are closed" if all(i.get("open") is False for i in state["doors"].values())
                        else "I can't read a door sensor")
        elif not bits and not simulated and not state.get("locks"):  # live, with nothing to lock: never "secure"
            bits.append("no locks or doors are connected yet")
        elif not bits:
            bits.append("the simulated house is secure" if simulated else "the house is secure")
        elif simulated:
            bits[0] = f"in the simulator, {bits[0]}"
        temp = state.get("thermostat", {}).get("current_f")
        if temp is not None and not simulated:
            bits.append(f"{round(temp)} degrees inside")
        house = len(bits)  # the house's own state is always said; what follows can repeat
        waiting = self.board.needs_you()
        if waiting:
            bits.append(f"{len(waiting)} thing{'s' if len(waiting) != 1 else ''} need{'s' if len(waiting) == 1 else ''} you, "
                        f"starting with {waiting[0]['title']}")
        if unasked:
            bits = bits[:house] + self._unasked_bits(bits[house:])
            house = len(bits)
        upcoming = self.reminders.upcoming(hours=3) if hasattr(self.reminders, "upcoming") else []
        if upcoming:  # a reminder he set: his own words, never held back
            first = upcoming[0]
            bits.append(f"next reminder: {first['text']}" + (f" at {str(first['due'])[11:16]}" if first.get("due") else ""))
            house = len(bits)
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
        if unasked:
            bits = bits[:house] + self._unasked_bits(bits[house:])
            ahead = self._unasked_bits(ahead)
        if ahead:
            bits.append("and heads up: " + "; ".join(ahead[:2]))
        text = ", ".join(bits)
        text = text[0].upper() + text[1:] + "."
        try:  # and how Basil's doing, last, in a few words (his mood comes from real data, never invented)
            m = await self.mood.now()
            if m.get("feeling") and m.get("why") and (not unasked or self._unasked_bits([str(m["why"])])):
                text += f" I'm feeling {m['feeling']}: {m['why']}."
        except Exception:  # noqa: BLE001
            log.debug("mood for status failed", exc_info=True)
        return text

    def _unasked_bits(self, bits: list[str]) -> list[str]:
        """The parts of an unasked line the user still wants: none on a topic he muted ("stop telling me about X" reaches
        the welcome-home line too), none the repeat guard holds back."""
        from .cos import mutes as _mutes

        held = self.headsup.muted()
        out = []
        for bit in bits:
            if _mutes.mentions(bit, held):
                continue
            try:
                if not self.repeats.allow(bit, where="welcome"):
                    continue
            except Exception:  # noqa: BLE001 - a broken guard never empties the line
                log.debug("repeat guard failed", exc_info=True)
            out.append(bit)
        return out

    def _morning_motion(self, event: Event) -> None:
        """The first motion after quiet hours is the user up and about: today's judgment, in that room."""
        judgment = getattr(self, "judgment", None)
        # the simulator's motion is made up, so it's never their first presence
        if judgment is None or self.briefing.simulated or not event.data.get("active") or not judgment.due():
            return
        self.bus.spawn(judgment.fire(event.data.get("room")), name="morning-judgment")

    async def _music_to_speaker(self, speaker: str) -> dict[str, Any]:
        """Spotify's ``route_fn``: the main speaker as Windows' default for sound and music, and where Spotify really plays."""
        from .audioroute import route

        got = await route(speaker)
        if got.get("set"):  # the default changed: what Basil knows of this PC's sound is old now
            self.bus.spawn(self.bluetooth.scan(), name="bluetooth-rescan")
        return got

    async def _morning_mix(self, text: str, sleep: Any = asyncio.sleep) -> None:
        """The scheduled morning briefing was just handed to the speaker: once it's done talking, the user's Morning Mix
        on the main speaker (Settings → Morning mix). Never in quiet hours; Spotify skips it over music already playing."""
        from .cos.checkins import in_quiet_hours
        from .voice.pipeline import clip_seconds

        if self.switchboard.values()["morning_mix"] != "on":
            return
        began = time.monotonic()
        out = self.voice.speakers
        ends = max(float(getattr(out, "conv_until", 0) or 0), float(getattr(out, "busy_until", 0) or 0))
        # this PC's speakers say when they're done; a screen's own speaker doesn't, so by the words then
        left = ends - began if ends > began else clip_seconds(None, text)
        await sleep(max(0.0, min(left, 180.0)) + 1.0)
        if in_quiet_hours(self.clock.now(), self.settings.quiet_start, self.settings.quiet_end):
            return
        try:
            said = await self.spotify.morning_mix()
        except Exception as exc:  # noqa: BLE001 - no music this morning; never a failed briefing
            log.info("morning mix: not started (%s)", exc if type(exc).__name__ == "SpotifyError" else type(exc).__name__)
            return
        log.info("morning mix: %s", said or "skipped (music already playing, Spotify not connected, or the speaker "
                                            "isn't on this PC's Bluetooth)")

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
        try:  # "10 pages by Sunday": the HUD asks "hold you to it?"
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
        Python, and a long pause is a dropout ("still choppy")."""
        import gc

        if not self.started:
            return
        gc.collect()
        gc.freeze()
        log.info("startup memory frozen for the garbage collector: %d objects", gc.get_freeze_count())

    def _prune_measure(self) -> None:
        """Request counts past 7 days go even while measurement is off: now, then hourly."""
        try:
            self.measure.prune()
        except Exception:  # noqa: BLE001 - never stops Basil; a closed database ends the timer
            log.debug("pruning request counts failed", exc_info=True)
            return
        if self.background:
            asyncio.get_running_loop().call_later(3600.0, self._prune_measure)

    def watches_github(self) -> bool:
        """The owner's own install only: a public install, a demo or a test run never asks GitHub or HN about him."""
        return not self.hardware.simulated and not self.generic

    async def start(self) -> None:
        if self.started:
            return
        from .outbound import install as install_outbound

        install_outbound(self.outbound)  # from here on, every aiohttp session reports the hosts it contacts
        if self.background:
            from .loopwatch import quiet_dropped_sockets

            asyncio.get_running_loop().set_exception_handler(quiet_dropped_sockets)
        if self.background:  # where the event loop is when something holds it up (60-130 ms pauses)
            try:
                from .loopwatch import LoopWatch

                self.loopwatch = LoopWatch(asyncio.get_running_loop())
                self.loopwatch.start()
            except Exception:  # noqa: BLE001 - a diagnostic never stops Basil starting
                log.debug("the loop watchdog didn't start", exc_info=True)
        self._prune_measure()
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
        self.wakelight.attach()  # motion for the wake light when senses is off, whether or not it is on
        rooms = getattr(self.hardware.home, "map", None) or {}
        gym_map = rooms.get("rooms", {}).get(self.settings.gym_room) or {}
        self.gym.presence.door = str(gym_map.get("door") or "")
        self.gym.presence.ignore = set(gym_map.get("ignore_motion") or ())
        self._unsubs.extend(self.gym.presence.attach())
        self._unsubs.extend(self.motion_lights.attach())
        self._unsubs.extend(self.leave_arrive.attach())
        self._unsubs.extend(self.camera_memory.attach(self.bus))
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
        self._unsubs.append(self.bus.subscribe("sensor.motion", self._morning_motion))
        # first_arrival is not subscribed: The user already lives at Maple Ave, so "First time home" would be false
        self._unsubs.append(self.bus.subscribe("presence.changed", self.welcome.on_event))  # the welcome-home surprise
        self._unsubs.append(self.bus.subscribe("bluetooth.changed", self.welcome.on_event))
        from .voice.speaker_watch import SpeakerWatch

        # the main speaker dropping off Bluetooth: Basil says once where sound goes now
        self.speaker_watch = SpeakerWatch(self.notifier.notify)
        self.speaker_watch.on_drop = self.spotify.follow_speaker  # the music follows the speaker to the phone
        _out = self.hardware.speakers  # a voice pinned to the speakerphone never moves with the speaker
        self.speaker_watch.voice_follows = not (getattr(_out, "emeet_only", False)
                                                and getattr(_out, "conversation_device", ""))
        self._unsubs.append(self.bus.subscribe("bluetooth.changed", self.speaker_watch.on_event))
        # ...and surround starts again when it's back (it stayed silent until the next restart before)
        self._unsubs.append(self.bus.subscribe("bluetooth.changed", self.surround.on_bluetooth))
        from .hal import simulator as _sim

        _loop = asyncio.get_running_loop()
        # desk answers moving to another speaker at the desk (the speakerphone off USB): a quiet notice, from the player thread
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
        self._unsubs.append(self.bus.subscribe("presence.changed", self.silent.on_presence))
        self._unsubs.append(self.bus.subscribe("presence.changed", self.reminders.on_presence))
        self._unsubs.append(self.bus.subscribe("freshstart.changed", self.compliance.on_plan))
        if self.senses is not None:  # deleted on "What I keep": the open offer and the room go too
            self._unsubs.append(self.bus.subscribe(
                "keep.deleted", lambda e: self.senses.wipe() if e.data.get("kind") == "senses" else None))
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
        if self.local_mind is not None:
            self.bus.spawn(self._local_tier(), name="local-tier")
        self._unsubs.append(self.bus.subscribe("voice.listening", lambda _: self._on_wake()))
        if self.background:
            self._warm_voice()
            self.bus.spawn(self._check_backup_voice(), name="backup-voice")
            from . import localfirst

            if self.local_mind is not None and localfirst.resume_due(self):  # the last setup was still loading
                self.bus.spawn(localfirst.setup(self, wait_s=localfirst.FINISH_WAIT_S), name="local-setup-resume")
            for engine in (self.stt, getattr(self.tts, "backend", None)):
                warm = getattr(engine, "warm", None)
                if callable(warm):  # load speech models now so the first voice turn isn't slow
                    self.bus.spawn(asyncio.to_thread(warm))
            # a timer, not a task: stopping Basil never waits on it
            asyncio.get_running_loop().call_later(90.0, self._freeze_startup_heap)
            from . import preload

            preload.start()  # first-use imports happen now, on a side thread, not mid-conversation on the loop
            self._begin(self.reminders.start)
            self._begin(self.conditional.start)
            self._begin(self.skills.start_watching)
            self._begin(self.gym.start)
            self._begin(self.briefing.start)
            self._begin(self.checkins.start)
            self._begin(self.pc_admin.resume)  # admin jobs a restart left running
            self._begin(self.scout.start)
            if self.settings.presence_enabled:
                self._begin(self.presence.start)
            self._begin(self.wake.start)
            self._begin(self.wakelight.start)  # looks every 30 s; does nothing while the setting is off
            if self.settings.fresh_start_time:
                self._begin(self.daily_move.start)
            self._begin(self.inbox.start)
            self._begin(self.vitals.start)
            self._begin(self.garmin_sync.start)  # 10 min by day, hourly overnight, 2 min while a new activity's sets post
            self._begin(self.headsup.start)
            self._begin(self.station_health.start)
            self._begin(self.rewind.start)
            self._begin(self.backups.start)
            for note in self.startup_notes:
                await self.notifier.notify("note", note, speak=False)
            self._begin(self.selfcheck.start)
            if self.flags.is_on("23-self-healing"):
                self._begin(self.watchdog.start)
            self._begin(self.letters.start)  # the 1st from 8 AM: last month's letter, once
            self._begin(self.quarterly.start)  # a quarter's last ten days: the reset draft is ready, said once
            self._begin(self.reportcard.start)  # Sunday from 6 PM: Basil's own week, once
            self._begin(self.localeval.start_loop)  # 2 AM: the local mind graded on the user's real questions (free, on this PC)
            # Google, Garmin, voice, Whisper, push, weather: OK or FAIL (cancelled by stop() if still waiting)
            self._startup_task = asyncio.get_running_loop().create_task(self._startup_check(), name="startup-check")
            self._begin(self.packages.start)
            self._begin(self.awaiting.start)
            self._begin(self.handled.start)  # every 10 min: finishes small work, never sends
            self._begin(self.utilities.start)
            self._begin(self.utilitybills.start)
            self._begin(self.subscriptions.start)
            self._begin(self.vahub.start)
            self._begin(self.taxdocs.start)
            self._begin(self.usps.start)
            self._begin(self.flight.start)
            self._begin(self.power.start)
            self._begin(self.skillwriter.start_loop)
            self._begin(self.screens.start)
            self._begin(self.milestones.start)
            self._begin(self.leaveby.start)
            self._begin(self.travelcard.start)
            self._begin(self.staff.start)
            if self.flags.is_on("23-price-watch"):  # polls shopping sites: off in a fresh store
                self._begin(self.pricewatch.start)
            self._begin(self.pagewatch.start)  # checks only while 23-watch-any-page is on
            self._begin(self.missionteams.start)  # Monday from 8 AM: each team's weekly deliverable, inside its budget
            if self.flags.is_on("23-program-radar"):  # polls grant/program sites: off in a fresh store
                self._begin(self.programradar.start)
            if not self.generic:  # the first owner's coaching job search: a new install never pays for it
                self._begin(self.jobradar.start)  # looks hourly; searches once a week, 9 AM-7 PM
            if self.watches_github():
                self._begin(self.namegrowth.start)  # Tactwell's public GitHub numbers, every 3 hours
            self._begin(self.nightshift.start)
            if self.automations is not None:
                await self.automations.start()  # the rules the owner switched on
            if self.senses is not None:
                if self.automations is None:
                    await self.senses.auto.start()
                await self.senses.start()  # nothing at all until it's switched on
            if not self.generic:  # watches the day with no switch yet: the owner's install only
                self._begin(self.silent.start)  # predictions each morning; outcomes, checks and the owner model each night
            self._begin(self.claude_watch.start)  # every minute: tells the user once when Claude closes one of their requests
            self._begin(self.flightwatch.start)
            self._begin(self.bluetooth.start)
            self._begin(self.receipts.start)  # the morning after a deadline: the real count
            if self.flags.is_on("23-connectivity-probe"):  # off in a fresh/demo store: no outbound call at all
                self._begin(self.netwatch.start)  # every 5 min; every 7 while the internet is down
            self._begin(self.surround.start)  # surround was on before the restart: the relay comes back

            async def warm_glance() -> None:  # so the first reply after a restart already knows his day
                try:
                    await self._glance()
                except Exception:  # noqa: BLE001
                    log.debug("warming the glance failed", exc_info=True)

            self._warm_glance_task = asyncio.get_running_loop().create_task(warm_glance())
            self._begin(self.lockpin.start)
            self._begin(self.beside.start)
            self._begin(self.lockincl.start)
            self._begin(self.habackup.start)
            self._begin(self.focus.start_loop)
            self._begin(self.mission_modes.start_loop)
            if self.settings.review_time:
                self._begin(self.review.start)
            if self.settings.reflect_time:
                self._begin(self.curiosity.start)
            if not self.generic:  # reads the owner's own mail for his Claude chat's answers
                self._begin(self.bridge.start)
            self._begin(self.vision.start)
            self._begin(self.mindmap_updater.start)
            if self.settings.local_mic:
                from .voice.audio import EnergyVAD
                from .voice.local_mic import LocalMicListener
                from .voice.turns import build_silero_vad, build_smart_turn, build_wake_gate

                smart_turn = build_smart_turn(self.settings.smart_turn_model)
                silero = build_silero_vad(self.settings.silero_vad_model)  # a voice, not just loudness (Dec 7)
                vad = EnergyVAD(end_of_turn=smart_turn, silence_ms=300 if smart_turn else 700, pre_roll_ms=450,
                                voice_check=silero) if smart_turn or silero else None
                self.mic = LocalMicListener(self.voice, vad=vad,
                                            wake_gate=build_wake_gate(self.settings.wake_model,
                                                                      self.settings.wake_threshold))
                self.mic.arbiter = self.stations  # the tablet heard the same "hey basil" louder: it answers
                self.mic.on_wake = self._on_wake
                # the mic to use whenever it's connected: the conversation speaker's own ("Speakers (desk mic" -> "desk mic")
                self.mic.preferred = self.settings.conversation_speaker.replace("Speakers (", "").strip(" ()")
                # the newest clips it sends Basil, kept on this PC to see what it really heard
                self.mic.clip_dir = Path(self.settings.data_dir) / "voice_tests" / "live"
                # a phone call on the speakerphone: the mic stops listening for "hey basil" until it ends
                self._unsubs.append(self.bus.subscribe("phone.call", self.mic.on_phone_call))

                def mic_notice(text: str) -> None:  # a mic that's gone is shown on the HUD: it can't be heard failing
                    self.bus.spawn(self.notifier.notify("mic", text, speak=False, push=False), name="mic-notice")

                self.mic.notice = mic_notice
                try:
                    self.mic.start()
                except RuntimeError as exc:
                    log.warning("local microphone is off: %s", exc)
                    self.mic = None
                    mic_notice("The desk mic is off: the sound library it needs isn't installed on this PC.")
        await self.run_gate_proof()
        self.started = True
        await self.bus.publish("app.started", {"hardware": self.hardware.mode, "brain": self.brain.available})

    @staticmethod
    def _begin(start: Any) -> None:
        """Start one background service; one that fails is logged and the rest still start. An async start runs
        on the loop (called bare, it would never run at all) and its failure is logged the same way."""
        name = type(getattr(start, "__self__", start)).__name__
        try:
            started = start()
        except Exception:  # noqa: BLE001
            log.exception("starting %s failed", name)
            return
        if asyncio.iscoroutine(started):
            def done(task: asyncio.Task[Any]) -> None:
                if not task.cancelled() and task.exception() is not None:
                    log.error("starting %s failed", name, exc_info=task.exception())
            BasilApp._starting.add(task := asyncio.get_running_loop().create_task(started))
            task.add_done_callback(BasilApp._starting.discard)
            task.add_done_callback(done)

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

    def _last_voice(self) -> tuple[str, float] | None:
        """(room, seconds ago) of the last voice a station heard, when that station is named for a room."""
        heard = [s for s in self.stations.status()["stations"] if s["last_heard"]]
        if not heard:
            return None
        last = max(heard, key=lambda s: s["last_heard"])
        return "_".join(str(last["name"]).lower().split()), max(0.0, time.time() - float(last["last_heard"]))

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
        try:  # a voice answer still being worked out doesn't outlive Basil (D15-6)
            await self.voice.close()
        except Exception:  # noqa: BLE001
            log.exception("stopping voice answers failed")
        if self.senses is not None:
            await self.senses.stop()
            if self.automations is None:
                await self.senses.auto.stop()
        if self.automations is not None:
            await self.automations.stop()
        await self.beside.stop()
        try:  # first, so nothing being stopped gets restarted
            await self.watchdog.stop()
            await self.letters.stop()
            await self.quarterly.stop()
            await self.reportcard.stop()
        except Exception:  # noqa: BLE001
            log.exception("watchdog stop failed")
        for service in (self.reminders, self.skills, self.gym, self.briefing, self.checkins, self.scout, self.presence,
                        self.wake, self.wakelight, self.vision, self.daily_move, self.inbox, self.curiosity, self.bridge, self.vitals, self.review,
                        self.mindmap_updater, self.headsup, self.rewind, self.backups, self.packages, self.flight,
                        self.utilities, self.utilitybills, self.subscriptions, self.vahub, self.taxdocs, self.usps, self.lockpin, self.lockincl, self.habackup, self.awaiting, self.selfcheck,
                        self.station_health, self.power, self.screens, self.milestones, self.leaveby, self.travelcard, self.staff,
                        self.pricewatch, self.pagewatch, self.missionteams, self.programradar, self.namegrowth, self.nightshift, self.flightwatch, self.conditional,
                        self.bluetooth, self.garmin_sync, self.receipts, self.netwatch, self.claude_watch, self.surround,
                        self.localeval, self.jobradar, self.skillwriter, self.silent, self.handled):
            try:
                if service is not None:
                    await service.stop()
            except Exception:  # noqa: BLE001
                log.exception("stopping %s failed", type(service).__name__)
        await self.focus.shutdown()
        await self.mission_modes.shutdown()
        await self.spotify.stop()  # drops a wait for the phone's Spotify, brings dipped music back up
        for name in ("_startup_task", "_warm_glance_task", "_mix_task"):
            task = getattr(self, name, None)
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        await self.mcp.stop()
        await self.hardware.stop()
        await self.bus.drain()
        self.db.close()
        self.started = False
