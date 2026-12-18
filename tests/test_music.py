"""Every music service in basil/music.py keeps the same shape and the same rules; "none" is really off."""
from __future__ import annotations

import inspect
import socket
from pathlib import Path
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil import music
from basil.app import BasilApp
from basil.config import Settings
from basil.db import Database
from basil.integrations.spotify import Spotify
from basil.server import create_app
from basil.skills.registry import ToolContext, ToolRegistry

MEMBERS = [n for n, v in vars(music.NoMusic).items() if callable(v) and not n.startswith("_")]


def arguments(fn: Any) -> list[tuple[str, Any]]:
    return [(p.name, p.default) for p in inspect.signature(fn).parameters.values()]


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("a signed-out music service asked for the network")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)


@pytest.mark.parametrize("name", sorted(music.SERVICES))
async def test_a_service_has_every_member_and_signed_out_does_nothing(name: str, tmp_path: Path,
                                                                     no_network: None) -> None:
    db = Database(tmp_path / "m.db")
    service, register_tools = music.pick(name, db)
    off = music.NoMusic()
    for member in MEMBERS:
        have, want = getattr(service, member), getattr(off, member)
        assert inspect.iscoroutinefunction(have) == inspect.iscoroutinefunction(want), member
        assert [a for a, _ in arguments(have)] == [a for a, _ in arguments(want)], member
    assert not service.connected
    assert (await service.status())["connected"] is False
    assert (await service.now())["connected"] is False
    assert await service.instant("pause the music", False) is None
    with pytest.raises(music.MusicError):
        await service.finish_login("code", "a-state-it-never-made")
    if register_tools is not None:
        registry = ToolRegistry()
        register_tools(registry, service)
        assert {t.name for t in registry.list()} == {"spotify", "spotify_now"}
        change = next(t for t in registry.list() if t.name == "spotify")
        answer = await change.handler({"action": "pause"}, ToolContext(source="agent"))
        assert answer["status"] == "refused"
    await service.stop()
    db.close()


def test_the_choice(tmp_path: Path) -> None:
    db = Database(tmp_path / "m.db")
    assert isinstance(music.pick("", db)[0], Spotify)
    assert isinstance(music.pick("Spotify ", db)[0], Spotify)
    assert music.pick("none", db)[0].systems_line() is None
    other, register_tools = music.pick("tidal", db)
    assert isinstance(other, music.NoMusic) and register_tools is None
    assert "tidal" in other.systems_line()["value"]
    db.close()


async def test_music_turned_off(tmp_path: Path) -> None:
    settings = Settings.from_env({
        "BASIL_DATA_DIR": str(tmp_path), "BASIL_SEED_PROFILE": str(tmp_path / "none.yaml"),
        "BASIL_MINDMAP_SEED": str(tmp_path / "none.json"), "BASIL_MCP_CONFIG": str(tmp_path / "mcp.json"),
        "BASIL_TTS": "browser", "BASIL_STT": "none", "BASIL_MUSIC_SERVICE": "none"}, dotenv=None)
    app = BasilApp(settings, background=False, mcp_config={})
    await app.start()
    web = TestClient(TestServer(create_app(app)))
    await web.start_server()
    try:
        assert isinstance(app.spotify, music.NoMusic) and app.voice.duck is app.spotify
        assert not {"spotify", "spotify_now"} & {t.name for t in app.registry.list()}
        assert (await (await web.get("/api/spotify")).json())["off"] is True
        resp = await web.post("/api/spotify/setup", json={"client_id": "a" * 32})
        assert resp.status == 400 and (await resp.json())["error"] == music.OFF
        assert (await web.post("/api/spotify/login", json={})).status == 400
    finally:
        await web.close()
        await app.stop()
