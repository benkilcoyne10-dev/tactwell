"""Settings loaded from the environment and an optional .env file."""
from __future__ import annotations

import os

from .brand import IDENT
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

TRUE_VALUES = {"1", "true", "yes", "on"}

# The hands-free mic's models. The one-click zip carries Silero VAD and Smart Turn in runtime/mic; the installer can
# download the Vosk wake-word model into voices/. Used when the .env setting is empty and the file is there.
APP_ROOT = Path(__file__).resolve().parent.parent
MIC_DEFAULTS = {
    "silero_vad": "runtime/mic/silero_vad.onnx",
    "smart_turn": "runtime/mic/smart-turn-v3.2-cpu.onnx",
    "wake": "voices/vosk-model-small-en-us-0.15",
}


def mic_default(kind: str, root: Path = APP_ROOT) -> str:
    """The shipped or downloaded model for ``kind`` when it is on this PC, else "" (that extra stays off)."""
    path = root / MIC_DEFAULTS[kind]
    return str(path) if path.exists() else ""


def load_dotenv(path: str | os.PathLike[str], environ: dict[str, str] | None = None) -> dict[str, str]:
    """Parse KEY=VALUE lines from a .env file into ``environ`` without overriding existing keys.

    Returns the pairs that were read from the file.
    """
    target = os.environ if environ is None else environ
    file = Path(path)
    parsed: dict[str, str] = {}
    if not file.is_file():
        return parsed
    for raw in file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):]
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        else:
            # strip trailing inline comments for unquoted values
            if " #" in value:
                value = value.split(" #", 1)[0].rstrip()
        parsed[key] = value
        target.setdefault(key, value)
    return parsed


def _bool(env: Mapping[str, str], key: str, default: bool) -> bool:
    value = env.get(key)
    if value is None or value == "":
        return default
    return value.strip().lower() in TRUE_VALUES


def _int(env: Mapping[str, str], key: str, default: int) -> int:
    value = env.get(key)
    if value is None or value.strip() == "":
        return default
    try:
        return int(value)
    except ValueError:
        raise ValueError(f"{key.removeprefix('BASIL_')} in .env must be a whole number, got {value.strip()[:40]!r}") from None


def _float(env: Mapping[str, str], key: str, default: float) -> float:
    value = env.get(key)
    if value is None or value.strip() == "":
        return default
    try:
        return float(value)
    except ValueError:
        raise ValueError(f"{key.removeprefix('BASIL_')} in .env must be a number, got {value.strip()[:40]!r}") from None


def _pairs(value: str) -> dict[str, str]:
    """Parse ``a=1,b=2`` into a dict. Values may contain '=' (RTSP URLs do)."""
    result: dict[str, str] = {}
    for item in (value or "").split(","):
        item = item.strip()
        if not item or "=" not in item:
            continue
        key, val = item.split("=", 1)
        result[key.strip()] = val.strip()
    return result


@dataclass
class Settings:
    hardware_mode: str = "simulator"
    hardware_mode_defaulted: bool = False  # HARDWARE_MODE absent: the first-run house answer applies
    model: str = "claude-opus-5-5"
    vision_model: str = "claude-opus-5-5"
    effort_default: str = "low"  # fast first words; writing steps up to medium, planning to high
    effort_voice: str = "low"
    effort_complex: str = "high"
    max_tokens: int = 32000
    fallbacks: str = "default"
    cache_ttl: str = "1h"  # "5m" or "1h" for the cached system prompt + tools
    daily_budget_usd: float = 2.0  # 0 = no cap; otherwise Basil stops thinking on its own past this estimate
    web_search: bool = True
    max_history_messages: int = 120

    data_dir: Path = field(default_factory=lambda: Path("data"))
    workspace_dir: Path = field(default_factory=lambda: Path("data/workspace"))
    skills_dir: Path = field(default_factory=lambda: Path("data/skills"))

    host: str = "127.0.0.1"
    port: int = 8765
    public_base_url: str = ""
    local_model: str = ""  # an onnxruntime-genai model folder for small jobs (off when empty)
    api_token: str = ""
    timezone: str = ""
    sample_data: bool = False  # BASIL_SAMPLE_DATA=1: show every feature, as the tests do
    user_name: str = ""  # empty until the first-run "What should I call you?" (or BASIL_USER_NAME / the profile) sets it

    briefing_time: str = "07:30"
    wake_time: str = ""  # e.g. "06:45": run the Morning protocol (sunrise lights, then the briefing)
    wake_days: str = "mon-fri"
    checkin_times: tuple[str, ...] = ("12:00", "16:00", "20:00")
    quiet_start: str = "22:00"
    quiet_end: str = "08:00"
    seed_profile: str = "data/seed_profile.yaml"
    mindmap_seed: str = "data/mindmap_seed.json"
    home_layout: str = "data/home_layout.json"
    fresh_start_plan: str = ""  # blank: <data_dir>/fresh_start.yaml
    fresh_start_time: str = "10:00"  # daily "next step" nudge; blank turns it off
    reflect_time: str = "21:30"  # nightly curiosity reflection; blank turns it off
    evening_time: str = "20:30"  # spoken look-ahead at tomorrow (events, flight, forecast); blank turns it off
    notify_fold_s: float = 20.0  # gather non-urgent notices this long; 3+ together go out as one line (0 = off)
    review_day: str = "sun"  # weekly review
    review_time: str = "18:00"  # blank turns it off
    weather_lat: str = ""  # town-level coordinates for Open-Meteo (no key); blank turns weather off
    weather_lon: str = ""
    course_ics_url: str = ""  # Brightspace calendar subscription (carries the user's token: .env only); blank = off
    inbox_agent: str = "auto"  # auto (on when real Gmail is connected) | on | off
    inbox_scan_min: float = 15.0
    mindmap_refresh_s: float = 3600.0
    mcp_config: str = "config/mcp.json"
    autonomy: str = "auto"  # auto | act | suggest | off
    presence_device: str = ""  # Tailscale name of your phone ("Pixel 10"); blank = the only phone on the tailnet
    home_wifi: str = ""  # comma-separated home Wi-Fi names; a laptop elsewhere never says "welcome home"
    presence_enabled: bool = True
    scout_enabled: bool = True
    scout_day: str = "sun"
    scout_time: str = "19:00"

    pin_hash: str = ""
    confirm_ttl_s: int = 120
    # "Basil, tell Claude to ...": the permission mode of the Claude Code runs Basil starts in the daytime. "auto" is
    # the usual choice. "" or "off" means requests wait for the
    # overnight builder; bypassPermissions is never accepted (basil/claude_runner.py)
    claude_daytime_mode: str = ""

    skill_timeout_s: float = 10.0

    stt_backend: str = "faster-whisper"
    whisper_model: str = "base.en"
    whisper_device: str = "cpu"
    tts_backend: str = "piper"
    piper_voice: str = "voices/en_US-lessac-medium.onnx"
    supertonic_dir: str = "voices/supertonic"  # fetched by "voice-download", never shipped
    supertonic_voice: str = "M1"  # F1 to F5, M1 to M5
    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = ""
    elevenlabs_model: str = "eleven_multilingual_v2"
    kokoro_url: str = "http://127.0.0.1:8880"
    kokoro_voice: str = "bm_george"
    kokoro_model: str = "voices/kokoro/kokoro-v1.0.onnx"
    kokoro_voices: str = "voices/kokoro/voices-v1.0.bin"
    kokoro_speed: float = 1.0
    kokoro_fast: bool = True  # use kokoro-v1.0.int8.onnx beside the model when it's there (30% faster, same voice)
    offline_voice: str = ""  # "piper": the local voice behind a cloud one is Piper (~0.2 s to start), not Kokoro
    backup_model: str = ""  # the backup brain's model folder (from_env: models/phi-3.5-mini-int4); empty = off
    env_file: str = ""  # the .env that was loaded, so the key box writes the same one; empty = none was
    local_llm_url: str = ""  # an OpenAI-compatible model server (from_env: Ollama on this PC); empty = off
    local_llm_model_defaulted: bool = False  # no BASIL_LOCAL_LLM_MODEL: the app may prefer the installer's tactwell-fast
    local_llm_model: str = ""  # the model it serves (from_env: "tactwell", the installer's copy of llama3.2)
    local_playback: bool = False
    local_mic: bool = False
    conversation_speaker: str = ""  # a device name ("desk mic"): answers to the PC mic play there; "" = the default
    music_service: str = "spotify"  # which music service (basil/music.py); "none" turns music off
    music_near: str = "pc"  # the mic that shares a room with the music speaker: pc, tablet, both or none (Settings)
    local_webcam: bool = False
    wake_word: str = IDENT
    wake_by_name: bool = False  # wake on the chosen name without "hey" too (basil/voice/byname.py)
    follow_up_s: float = 8.0
    wake_model: str = ""          # openWakeWord .onnx for "basil" (hands-free mic only)
    wake_threshold: float = 0.7       # openWakeWord: 0.65-0.85 with two frames in a row (Dec 7 research)
    silero_vad_model: str = ""    # Silero VAD .onnx: turns start on a voice and end when it stops (hands-free mic)
    smart_turn_model: str = ""    # Pipecat Smart Turn .onnx (hands-free mic only)

    ha_url: str = ""
    ha_token: str = ""
    ha_entity_map: str = "config/ha_entities.json"
    ha_mcp: bool = False
    ha_mcp_path: str = "/api/mcp"

    frigate_url: str = ""
    mqtt_host: str = ""
    mqtt_port: int = 1883
    mqtt_username: str = ""
    mqtt_password: str = ""
    frigate_topic: str = "frigate/events"
    rtsp_cameras: dict[str, str] = field(default_factory=dict)
    cast_speakers: dict[str, str] = field(default_factory=dict)

    google_provider: str = "auto"  # auto | google | fixture | off
    google_credentials: str = "config/google_credentials.json"
    google_token: str = "data/google_token.json"
    google_write: bool = False  # true: Basil may send mail and edit calendar events, each after your confirmation
    google_fixture: str = ""

    garmin_email: str = ""
    garmin_password: str = ""
    garmin_tokenstore: str = "data/garmin_tokens"

    gym_room: str = "gym"
    gym_session_keywords: tuple[str, ...] = ("session", "training", "client", "pt ", "coaching")
    gym_idle_minutes: int = 15

    vision_threshold: float = 0.06
    vision_cooldown_s: float = 30.0
    vision_poll_s: float = 2.0
    # Simulated cameras draw the virtual house, so analysing them on every change pays Claude to look at
    # pictures of nothing real. Off by default; "look at the driveway" still analyses on request.
    vision_simulated: bool = False

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir)
        self.workspace_dir = Path(self.workspace_dir)
        self.skills_dir = Path(self.skills_dir)
        self.hardware_mode = self.hardware_mode.lower().strip()
        if self.hardware_mode not in {"simulator", "live", "off"}:
            raise ValueError(f"HARDWARE_MODE must be 'simulator', 'live' or 'off', got {self.hardware_mode!r}")
        if self.autonomy not in {"auto", "act", "suggest", "off"}:
            raise ValueError("The AUTONOMY line in .env must be auto, act, suggest or off")

    @property
    def effective_autonomy(self) -> str:
        """'auto' acts on its own in the simulator and only suggests with real hardware."""
        if self.autonomy == "auto":
            return "act" if self.hardware_mode == "simulator" else "suggest"
        return self.autonomy

    @property
    def db_path(self) -> Path:
        return self.data_dir / "basil.db"

    @property
    def display_name(self) -> str:
        """What Basil calls the user: their name, or a neutral word until they say."""
        return self.user_name.strip() or "friend"

    def ensure_dirs(self) -> None:
        for directory in (self.data_dir, self.workspace_dir, self.skills_dir, self.data_dir / "media"):
            directory.mkdir(parents=True, exist_ok=True)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None, dotenv: str | None = ".env") -> "Settings":
        env_file = ""
        if env is None:
            if dotenv:
                load_dotenv(dotenv)
                env_file = str(Path(dotenv).resolve())
            env = os.environ
        data_dir = Path(env.get("BASIL_DATA_DIR", "data"))
        keywords = env.get("BASIL_GYM_SESSION_KEYWORDS")
        return cls(
            env_file=env_file,
            hardware_mode=env.get("HARDWARE_MODE", "simulator"),
            hardware_mode_defaulted="HARDWARE_MODE" not in env,
            model=env.get("BASIL_MODEL", "claude-opus-5-5"),
            vision_model=env.get("BASIL_VISION_MODEL", env.get("BASIL_MODEL", "claude-opus-5-5")),
            effort_default=env.get("BASIL_EFFORT", "low"),
            effort_voice=env.get("BASIL_EFFORT_VOICE", "low"),
            effort_complex=env.get("BASIL_EFFORT_COMPLEX", "high"),
            max_tokens=_int(env, "BASIL_MAX_TOKENS", 32000),
            fallbacks=env.get("BASIL_FALLBACKS", "default"),
            cache_ttl=env.get("BASIL_CACHE_TTL", "1h") if env.get("BASIL_CACHE_TTL", "1h") in ("5m", "1h") else "1h",
            daily_budget_usd=_float(env, "BASIL_DAILY_BUDGET_USD", 2.0),
            web_search=_bool(env, "BASIL_WEB_SEARCH", True),
            max_history_messages=_int(env, "BASIL_MAX_HISTORY", 120),
            data_dir=data_dir,
            workspace_dir=Path(env.get("BASIL_WORKSPACE_DIR", str(data_dir / "workspace"))),
            skills_dir=Path(env.get("BASIL_SKILLS_DIR", str(data_dir / "skills"))),
            host=env.get("BASIL_HOST", "127.0.0.1"),
            port=_int(env, "BASIL_PORT", 8765),
            public_base_url=env.get("BASIL_PUBLIC_BASE_URL", ""),
            local_model=env.get("BASIL_LOCAL_MODEL", ""),
            api_token=env.get("BASIL_API_TOKEN", ""),
            timezone=env.get("BASIL_TIMEZONE", ""),
            user_name=env.get("BASIL_USER_NAME", ""),
            sample_data=_bool(env, "BASIL_SAMPLE_DATA", False),
            briefing_time=env.get("BASIL_BRIEFING_TIME", "07:30"),
            wake_time=env.get("BASIL_WAKE_TIME", ""),
            wake_days=env.get("BASIL_WAKE_DAYS", "mon-fri"),
            checkin_times=tuple(t.strip() for t in env.get("BASIL_CHECKIN_TIMES", "12:00,16:00,20:00").split(",")
                                if t.strip()),
            quiet_start=env.get("BASIL_QUIET_START", "22:00"),
            quiet_end=env.get("BASIL_QUIET_END", "08:00"),
            seed_profile=env.get("BASIL_SEED_PROFILE", str(data_dir / "seed_profile.yaml")),
            mindmap_seed=env.get("BASIL_MINDMAP_SEED", str(data_dir / "mindmap_seed.json")),
            home_layout=env.get("BASIL_HOME_LAYOUT", str(data_dir / "home_layout.json")),
            fresh_start_plan=env.get("BASIL_FRESH_START_PLAN", ""),
            fresh_start_time=env.get("BASIL_FRESH_START_TIME", "10:00"),
            reflect_time=env.get("BASIL_REFLECT_TIME", "21:30").strip(),
            review_day=env.get("BASIL_REVIEW_DAY", "sun").strip().lower(),
            review_time=env.get("BASIL_REVIEW_TIME", "18:00").strip(),
            evening_time=env.get("BASIL_EVENING_TIME", "20:30").strip(),
            notify_fold_s=_float(env, "BASIL_NOTIFY_FOLD_S", 20.0),
            weather_lat=env.get("BASIL_WEATHER_LAT", "").strip(),
            weather_lon=env.get("BASIL_WEATHER_LON", "").strip(),
            course_ics_url=env.get("BASIL_COURSE_ICS_URL", "").strip().strip('"'),
            inbox_agent=env.get("BASIL_INBOX_AGENT", "auto").strip().lower(),
            inbox_scan_min=_float(env, "BASIL_INBOX_SCAN_MIN", 15.0),
            mindmap_refresh_s=_float(env, "BASIL_MINDMAP_REFRESH_S", 3600.0),
            mcp_config=env.get("BASIL_MCP_CONFIG", "config/mcp.json"),
            autonomy=env.get("BASIL_AUTONOMY", "auto"),
            presence_device=env.get("BASIL_PRESENCE_DEVICE", ""),
            home_wifi=env.get("BASIL_HOME_WIFI", ""),
            presence_enabled=_bool(env, "BASIL_PRESENCE", True),
            scout_enabled=_bool(env, "BASIL_SCOUT", True),
            scout_day=env.get("BASIL_SCOUT_DAY", "sun"),
            scout_time=env.get("BASIL_SCOUT_TIME", "19:00"),
            pin_hash=env.get("BASIL_PIN_HASH", ""),
            confirm_ttl_s=_int(env, "BASIL_CONFIRM_TTL", 120),
            claude_daytime_mode=env.get("BASIL_CLAUDE_DAYTIME_MODE", "auto").strip(),
            skill_timeout_s=_float(env, "BASIL_SKILL_TIMEOUT", 10.0),
            stt_backend=env.get("BASIL_STT", "faster-whisper"),
            whisper_model=env.get("BASIL_WHISPER_MODEL", "base.en"),
            whisper_device=env.get("BASIL_WHISPER_DEVICE", "cpu"),
            tts_backend=env.get("BASIL_TTS", "piper"),
            piper_voice=env.get("BASIL_PIPER_VOICE", "voices/en_US-lessac-medium.onnx"),
            supertonic_dir=env.get("BASIL_SUPERTONIC_DIR", "voices/supertonic"),
            supertonic_voice=env.get("BASIL_SUPERTONIC_VOICE", "M1"),
            elevenlabs_api_key=env.get("ELEVENLABS_API_KEY", ""),
            elevenlabs_voice_id=env.get("ELEVENLABS_VOICE_ID", ""),
            elevenlabs_model=env.get("ELEVENLABS_MODEL", "eleven_multilingual_v2"),
            kokoro_url=env.get("KOKORO_URL", "http://127.0.0.1:8880"),
            kokoro_voice=env.get("KOKORO_VOICE", "bm_george"),
            kokoro_model=env.get("KOKORO_MODEL", "voices/kokoro/kokoro-v1.0.onnx"),
            kokoro_voices=env.get("KOKORO_VOICES", "voices/kokoro/voices-v1.0.bin"),
            kokoro_speed=_float(env, "KOKORO_SPEED", 1.0),
            kokoro_fast=_bool(env, "KOKORO_FAST", True),
            offline_voice=env.get("BASIL_OFFLINE_VOICE", "").strip().lower(),
            backup_model=env.get("BASIL_BACKUP_MODEL", "models/phi-3.5-mini-int4"),
            local_llm_url=env.get("BASIL_LOCAL_LLM_URL", "http://127.0.0.1:11434/v1"),
            # "tactwell" is the name the installer gives its copy of llama3.2 (installer/common.ps1 $AppModel). It was
            # another name up to 0.1.3, one a user's own model could have too, and then that model answered. LocalEngine
            # names the old copy again on an update. A bigger model with a 16k context (config/ollama/basil.Modelfile)
            # is set here by name. If the model isn't there, ready() is False and Claude answers.
            local_llm_model=env.get("BASIL_LOCAL_LLM_MODEL", "tactwell"),
            local_llm_model_defaulted=not env.get("BASIL_LOCAL_LLM_MODEL", "").strip(),
            local_playback=_bool(env, "BASIL_LOCAL_PLAYBACK", False),
            local_mic=_bool(env, "BASIL_LOCAL_MIC", False),
            conversation_speaker=env.get("BASIL_CONVERSATION_SPEAKER", ""),
            music_service=(env.get("BASIL_MUSIC_SERVICE", "").strip().lower() or "spotify"),
            music_near=(env.get("BASIL_MUSIC_NEAR", "pc").strip().lower() or "pc"),
            local_webcam=_bool(env, "BASIL_LOCAL_WEBCAM", False),
            wake_word=env.get("BASIL_WAKE_WORD", IDENT),
            wake_by_name=_bool(env, "BASIL_WAKE_BY_NAME", False),
            follow_up_s=_float(env, "BASIL_FOLLOW_UP_SECONDS", 8.0),
            wake_model=env.get("BASIL_WAKE_MODEL", "").strip() or mic_default("wake"),
            wake_threshold=_float(env, "BASIL_WAKE_THRESHOLD", 0.7),
            silero_vad_model=env.get("BASIL_SILERO_VAD_MODEL", "").strip() or mic_default("silero_vad"),
            smart_turn_model=env.get("BASIL_SMART_TURN_MODEL", "").strip() or mic_default("smart_turn"),
            ha_url=env.get("HA_URL", "").rstrip("/"),
            ha_token=env.get("HA_TOKEN", ""),
            ha_entity_map=env.get("HA_ENTITY_MAP", "config/ha_entities.json"),
            ha_mcp=_bool(env, "HA_MCP", False),
            ha_mcp_path=env.get("HA_MCP_PATH", "/api/mcp"),
            frigate_url=env.get("FRIGATE_URL", "").rstrip("/"),
            mqtt_host=env.get("MQTT_HOST", ""),
            mqtt_port=_int(env, "MQTT_PORT", 1883),
            mqtt_username=env.get("MQTT_USERNAME", ""),
            mqtt_password=env.get("MQTT_PASSWORD", ""),
            frigate_topic=env.get("FRIGATE_TOPIC", "frigate/events"),
            rtsp_cameras=_pairs(env.get("RTSP_CAMERAS", "")),
            cast_speakers=_pairs(env.get("CAST_SPEAKERS", "")),
            google_provider=env.get("GOOGLE_PROVIDER", "auto"),
            google_credentials=env.get("GOOGLE_CREDENTIALS", "config/google_credentials.json"),
            google_token=env.get("GOOGLE_TOKEN", str(data_dir / "google_token.json")),
            google_write=env.get("BASIL_GOOGLE_WRITE", "false").strip().lower() in ("1", "true", "yes", "on"),
            google_fixture=env.get("GOOGLE_FIXTURE", ""),
            garmin_email=env.get("GARMIN_EMAIL", ""),
            garmin_password=env.get("GARMIN_PASSWORD", ""),
            garmin_tokenstore=env.get("GARMIN_TOKENSTORE", str(data_dir / "garmin_tokens")),
            gym_room=env.get("BASIL_GYM_ROOM", "gym"),
            gym_session_keywords=tuple(k.strip().lower() for k in keywords.split(",") if k.strip())
            if keywords else ("session", "training", "client", "pt ", "coaching"),
            gym_idle_minutes=_int(env, "BASIL_GYM_IDLE_MINUTES", 15),
            vision_threshold=_float(env, "BASIL_VISION_THRESHOLD", 0.06),
            vision_cooldown_s=_float(env, "BASIL_VISION_COOLDOWN", 30.0),
            vision_poll_s=_float(env, "BASIL_VISION_POLL", 2.0),
            vision_simulated=_bool(env, "BASIL_VISION_SIMULATED", False),
        )
