"""Shared fixtures. Nothing here touches the network, a real API key, a microphone,
a camera or a smart-home device: the Anthropic client, Home Assistant, MCP servers
and hardware are all fakes."""
from __future__ import annotations

import json
import os
import socket
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

# the owner's local names never reach a test run
os.environ["BASIL_LOCAL_PLACES"] = os.devnull + "-none"

from basil.clock import Clock
from basil.config import Settings
from basil.db import Database
from basil.events import EventBus

CHICAGO = ZoneInfo("America/Chicago")
_SYSTEM_PROGRAMS = {"powershell", "pwsh", "schtasks", "shutdown"}


@pytest.fixture(autouse=True)
def _no_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests must never reach the real API, even if the developer has a key exported."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("BASIL_API_TOKEN", raising=False)


@pytest.fixture(autouse=True)
def _sample_seeds(monkeypatch: pytest.MonkeyPatch) -> None:
    """The shipped seed lists are empty; tests that expect a filled store get made-up contents."""
    from basil.cos import keydates, missions, people, taxdocs
    import sample_seeds

    monkeypatch.setattr(keydates, "SEED", sample_seeds.KEY_DATES)
    monkeypatch.setattr(people, "SEED", sample_seeds.PEOPLE)
    monkeypatch.setattr(missions, "SEEDS", sample_seeds.MISSIONS)
    monkeypatch.setattr(taxdocs, "DEFAULT_EXPECTED", sample_seeds.TAX_FORMS)


@pytest.fixture(autouse=True)
def _default_assistant_name() -> Any:
    """The chosen name is process-wide: every test starts, and leaves, with the product's."""
    from basil.brand import set_assistant

    set_assistant(None)
    yield
    set_assistant(None)


@pytest.fixture(autouse=True)
def _no_news_feed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The news radar reads a public feed from a heads-up round: never from a test."""
    from basil.cos.newsradar import NewsRadar

    async def offline(url: str) -> str:
        raise OSError("tests don't read the news")

    monkeypatch.setattr(NewsRadar, "_get", staticmethod(offline))


@pytest.fixture(autouse=True)
def _no_real_pc(monkeypatch: pytest.MonkeyPatch) -> None:
    """A test, or a regression one exists to catch, never switches the real Bluetooth radio, locks the screen,
    presses keys or opens a program. A test that means to fake one of these sets its own."""
    from basil import pc
    from basil.bluetooth import Bluetooth

    real = Bluetooth._ps

    async def faked_only(self: Any, script: str, timeout: float = 25) -> str:
        if self._runner is None:
            raise RuntimeError("tests don't run real Bluetooth PowerShell")
        return await real(self, script, timeout)

    def refuse(*_a: Any, **_k: Any) -> Any:
        raise OSError("tests don't touch this PC")

    monkeypatch.setattr(Bluetooth, "_ps", faked_only)
    monkeypatch.setattr(pc, "press", refuse)
    monkeypatch.setattr(pc, "lock_screen", refuse)
    monkeypatch.setattr(os, "startfile", refuse, raising=False)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only this machine answers. Anything else fails the way it would offline."""
    local = {None, "", "localhost", "0.0.0.0", "::", "::1", socket.gethostname()}
    lookup, connect, connect_ex = socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex

    def check(host: Any) -> None:
        name = host.decode() if isinstance(host, bytes) else host
        if name not in local and not str(name).startswith("127."):
            raise socket.gaierror(f"tests don't use the network ({name})")

    def guarded_lookup(host: Any, *a: Any, **k: Any) -> Any:
        check(host)
        return lookup(host, *a, **k)

    def guarded(real: Any) -> Any:
        def call(self: Any, address: Any) -> Any:
            if isinstance(address, tuple):
                check(address[0])
            return real(self, address)
        return call

    monkeypatch.setattr(socket, "getaddrinfo", guarded_lookup)
    monkeypatch.setattr(socket.socket, "connect", guarded(connect))
    monkeypatch.setattr(socket.socket, "connect_ex", guarded(connect_ex))


@pytest.fixture(autouse=True)
def _internet_check_says_up(monkeypatch: pytest.MonkeyPatch) -> None:
    """The internet check reads "up" without looking. With the network blocked it would wait 30 s to confirm "down";
    a test about an outage passes its own probe."""
    from basil.netwatch import NetWatch

    async def up(_self: Any) -> bool:
        return True

    monkeypatch.setattr(NetWatch, "_https_probe", up)


@pytest.fixture(autouse=True)
def _no_real_powershell(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """No test starts PowerShell, the task scheduler or a shutdown, unless its file is marked real_powershell."""
    if request.node.get_closest_marker("real_powershell"):
        return
    real = subprocess.Popen.__init__

    def guarded(self: Any, args: Any, *a: Any, **k: Any) -> None:
        first = args if isinstance(args, (str, bytes, os.PathLike)) else args[0]
        words = os.fsdecode(first).replace("\\", "/").lower()
        if any(Path(w.strip('"')).stem in _SYSTEM_PROGRAMS for w in (words, words.split(" ")[0], words.rsplit("/", 1)[-1])):
            raise OSError("tests don't run real PowerShell")
        real(self, args, *a, **k)

    monkeypatch.setattr(subprocess.Popen, "__init__", guarded)


@pytest.fixture(autouse=True)
def _no_live_backlog(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> None:
    """The upgrade scout writes ideas into the backlog: a test app gets a copy, never the real file."""
    from basil.cos.upgrades import UpgradeScout

    live = Path(__file__).resolve().parent.parent / "BACKLOG.md"
    real = UpgradeScout.__init__

    def guarded(self: Any, db: Any, clock: Any, backlog: Path | None) -> None:
        if backlog and Path(backlog).resolve() == live:
            copy = tmp_path_factory.mktemp("backlog") / "BACKLOG.md"
            if live.exists():
                copy.write_bytes(live.read_bytes())
            backlog = copy
        real(self, db, clock, backlog)

    monkeypatch.setattr(UpgradeScout, "__init__", guarded)


# ------------------------------------------------------------------ fake Anthropic client
def text_message(text: str, stop_reason: str = "end_turn", thinking: str = "") -> dict[str, Any]:
    content: list[dict[str, Any]] = []
    if thinking:
        content.append({"type": "thinking", "thinking": thinking, "signature": "sig"})
    content.append({"type": "text", "text": text})
    return {"content": content, "stop_reason": stop_reason,
            "usage": {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 3}}


def tool_message(*calls: tuple[str, str, dict[str, Any]], text: str = "", stop_reason: str = "tool_use") -> dict[str, Any]:
    content: list[dict[str, Any]] = []
    if text:
        content.append({"type": "text", "text": text})
    for tool_id, name, args in calls:
        content.append({"type": "tool_use", "id": tool_id, "name": name, "input": args})
    return {"content": content, "stop_reason": stop_reason, "usage": {"input_tokens": 10, "output_tokens": 5}}


class FakeStream:
    def __init__(self, final: dict[str, Any] | Exception) -> None:
        self.final = final

    async def __aenter__(self) -> "FakeStream":
        if isinstance(self.final, Exception):
            raise self.final
        return self

    async def __aexit__(self, *exc: Any) -> None:
        return None

    def __aiter__(self) -> Any:
        return self._events()

    async def _events(self) -> Any:
        assert isinstance(self.final, dict)
        for index, block in enumerate(self.final["content"]):
            btype = block["type"]
            yield {"type": "content_block_start", "index": index, "content_block": {"type": btype, **(
                {"id": block["id"], "name": block["name"]} if btype in ("tool_use", "server_tool_use") else {})}}
            if btype == "text":
                for piece in (block["text"][:len(block["text"]) // 2], block["text"][len(block["text"]) // 2:]):
                    yield {"type": "content_block_delta", "index": index, "delta": {"type": "text_delta", "text": piece}}
            elif btype == "thinking":
                yield {"type": "content_block_delta", "index": index,
                       "delta": {"type": "thinking_delta", "thinking": block["thinking"]}}
            elif btype == "tool_use":
                yield {"type": "content_block_delta", "index": index,
                       "delta": {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}}
            yield {"type": "content_block_stop", "index": index}

    async def get_final_message(self) -> dict[str, Any]:
        assert isinstance(self.final, dict)
        return self.final


class FakeBetaMessages:
    def __init__(self, owner: "FakeAnthropic") -> None:
        self.owner = owner

    def stream(self, **kwargs: Any) -> FakeStream:
        self.owner.stream_calls.append(json.loads(json.dumps(kwargs, default=str)))
        if not self.owner.script:
            return FakeStream(text_message("(no more scripted replies)"))
        return FakeStream(self.owner.script.pop(0))


class FakeResponse:
    def __init__(self, text: str) -> None:
        self.content = [{"type": "text", "text": text}]
        self.stop_reason = "end_turn"


class FakeMessages:
    def __init__(self, owner: "FakeAnthropic") -> None:
        self.owner = owner

    async def create(self, **kwargs: Any) -> FakeResponse:
        self.owner.create_calls.append(kwargs)
        reply = self.owner.create_replies.pop(0) if self.owner.create_replies else "summary"
        if isinstance(reply, Exception):
            raise reply
        return FakeResponse(reply)


class FakeAnthropic:
    """Scripted stand-in for anthropic.AsyncAnthropic."""

    def __init__(self, script: list[Any] | None = None, create_replies: list[Any] | None = None) -> None:
        self.script = list(script or [])
        self.create_replies = list(create_replies or [])
        self.stream_calls: list[dict[str, Any]] = []
        self.create_calls: list[dict[str, Any]] = []
        self.messages = FakeMessages(self)
        self.beta = type("Beta", (), {})()
        self.beta.messages = FakeBetaMessages(self)


@pytest.fixture
def fake_client() -> FakeAnthropic:
    return FakeAnthropic()


# ------------------------------------------------------------------ settings, db, bus, clock
@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    s = Settings(
        data_dir=tmp_path / "data",
        workspace_dir=tmp_path / "data" / "workspace",
        skills_dir=tmp_path / "data" / "skills",
        seed_profile=str(tmp_path / "no_profile.yaml"),
        mcp_config=str(tmp_path / "no_mcp.json"),
        mindmap_seed=str(tmp_path / "no_mindmap.json"),
        home_layout=str(tmp_path / "no_layout.json"),
        google_credentials=str(tmp_path / "no_google_credentials.json"),
        google_token=str(tmp_path / "data" / "google_token.json"),
        garmin_tokenstore=str(tmp_path / "data" / "garmin_tokens"),
        ha_entity_map=str(tmp_path / "no_ha_entities.json"),
        tts_backend="browser",
        stt_backend="none",
        google_provider="fixture",
        timezone="America/Chicago",
        web_search=True,
        sample_data=True,  # every feature on; the sample rows come from sample_seeds.py
    )
    s.ensure_dirs()
    return s


@pytest.fixture
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "test.db")
    yield database
    database.close()


@pytest.fixture
def bus() -> EventBus:
    return EventBus()


@pytest.fixture
def clock() -> Clock:
    c = Clock("America/Chicago")
    c.freeze(datetime(2026, 11, 26, 10, 0, tzinfo=CHICAGO))
    return c


class Recorder:
    """Collects bus events by pattern."""

    def __init__(self, bus: EventBus, pattern: str = "*") -> None:
        self.events: list[Any] = []
        bus.subscribe(pattern, self.events.append)

    def topics(self) -> list[str]:
        return [e.topic for e in self.events]

    def of(self, topic: str) -> list[dict[str, Any]]:
        return [e.data for e in self.events if e.topic == topic]


@pytest.fixture
def recorder(bus: EventBus) -> Recorder:
    return Recorder(bus)


@pytest.fixture
def profile_file(tmp_path: Path) -> Path:
    path = tmp_path / "seed_profile.yaml"
    path.write_text(
        "name: The user\n"
        "location:\n  area: your town\n  timezone: America/Chicago\n"
        "  home: house on Maple Ave\n  street_address: 123 Secret St\n"
        "how_to_talk_to_him:\n  - dry, deadpan, witty banter\n  - answer first\n"
        "people:\n  Sam: girlfriend\n"
        "health:\n  adhd: made-up note, short lists help\n"
        "  pain: made-up note, sore knee after long runs\n"
        "ssn: 000-00-0000\n",
        encoding="utf-8",
    )
    return path


def run_env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("BASIL_", "HARDWARE_MODE"))}
    env.update(extra)
    return env


@pytest.fixture
async def api(settings, clock):  # type: ignore[no-untyped-def]
    """The full app with the simulator behind a test client, for the HUD's REST and WebSocket tests."""
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    client.basil = basil  # type: ignore[attr-defined]
    yield client
    await client.close()
    await basil.stop()
