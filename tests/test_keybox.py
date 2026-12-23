"""The API key box: this PC only, one way (never sent back or logged), and .env keeps every other byte."""
from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil import keybox
from basil.app import BasilApp
from basil.config import Settings, load_dotenv
from basil.redact import redact
from basil.server import create_app

MADE_UP = "made-up-key-0123456789abcdef"
ENV = b"# mine\r\nBASIL_USER_NAME=Sam   # keep\r\nANTHROPIC_API_KEY=\r\n\r\n# ANTHROPIC_API_KEY=old note\r\nX=1"


@pytest.fixture(autouse=True)
def no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")  # so that whatever the test sets is undone afterwards
    monkeypatch.delenv("ANTHROPIC_API_KEY")


def test_env_keeps_every_other_byte(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_bytes(ENV)
    keybox.save(str(env), MADE_UP)
    assert env.read_bytes() == ENV.replace(b"ANTHROPIC_API_KEY=\r\n", b"ANTHROPIC_API_KEY=" + MADE_UP.encode() + b"\r\n")
    assert os.environ["ANTHROPIC_API_KEY"] == MADE_UP and load_dotenv(env, {})["ANTHROPIC_API_KEY"] == MADE_UP
    keybox.save(str(env), "")
    assert env.read_bytes() == ENV and "ANTHROPIC_API_KEY" not in os.environ
    env.write_bytes(b"A=1")  # no key line and no final newline
    keybox.save(str(env), MADE_UP)
    assert env.read_bytes() == b"A=1\nANTHROPIC_API_KEY=" + MADE_UP.encode() + b"\n"
    assert [p.name for p in tmp_path.iterdir()] == [".env"]


@pytest.mark.parametrize("bad", ["short", MADE_UP + "\nBASIL_API_TOKEN=x", MADE_UP + "\r", " " + MADE_UP,
                                 "made up key 0123456789", MADE_UP + "#x", MADE_UP + '"', MADE_UP + "\x00", 12, None])
def test_nothing_else_can_be_written(tmp_path: Path, bad: object) -> None:
    env = tmp_path / ".env"
    env.write_bytes(ENV)
    with pytest.raises(ValueError) as why:
        keybox.save(str(env), bad)
    assert str(why.value) == keybox.BAD and env.read_bytes() == ENV


def test_a_key_from_somewhere_else_is_left_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = tmp_path / ".env"
    env.write_bytes(ENV)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "set-in-windows-0123456789")
    assert keybox.status(str(env)) == {"set": True, "editable": False, "why": keybox.ELSEWHERE}
    with pytest.raises(ValueError):
        keybox.save(str(env), MADE_UP)
    assert env.read_bytes() == ENV
    assert keybox.status("")["why"] == keybox.NOT_HERE


async def test_the_routes(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    env = tmp_path / ".env"
    env.write_bytes(ENV)
    settings = Settings.from_env({
        "BASIL_DATA_DIR": str(tmp_path / "data"), "BASIL_SEED_PROFILE": str(tmp_path / "none.yaml"),
        "BASIL_MINDMAP_SEED": str(tmp_path / "none.json"), "BASIL_MCP_CONFIG": str(tmp_path / "mcp.json"),
        "BASIL_TTS": "browser", "BASIL_STT": "none", "BASIL_API_TOKEN": "t" * 32}, dotenv=None)
    assert settings.env_file == ""
    settings.env_file = str(env)
    app = BasilApp(settings, background=False, mcp_config={})
    await app.start()
    web = TestClient(TestServer(create_app(app)))
    await web.start_server()
    caplog.set_level(logging.DEBUG)
    try:
        assert not app.brain.available
        # not from this PC: another website, a proxy (a phone through Tailscale), with or without the token
        for headers in ({"Origin": "https://evil.example"}, {"X-Forwarded-For": "100.64.0.9"}):
            for token, want in (({}, 401), ({"X-Basil-Token": "t" * 32}, 403)):
                resp = await web.post("/api/ai-key", json={"key": MADE_UP}, headers={**headers, **token})
                assert resp.status == want, (headers, token)
                resp = await web.delete("/api/ai-key", headers={**headers, **token})
                assert resp.status == want, (headers, token)
        assert env.read_bytes() == ENV

        resp = await web.post("/api/ai-key", json={"key": MADE_UP + "\nX=2"})
        assert resp.status == 400 and MADE_UP not in await resp.text()
        assert (await web.post("/api/ai-key", json={})).status == 400

        told: list[dict] = []

        async def heard(event: object) -> None:
            told.append(event.data)

        app.bus.subscribe("aikey.changed", heard)
        resp = await web.post("/api/ai-key", json={"key": MADE_UP})
        assert resp.status == 200 and await resp.json() == {"set": True, "editable": True, "why": "", "mode": "claude"}
        assert app.brain.available  # no restart
        await asyncio.sleep(0)
        assert told == [{"set": True}]  # the screens are told, and told nothing else
        client = app.brain.client
        for path in ("/api/ai-key", "/api/state", "/api/settings"):
            assert MADE_UP not in await (await web.get(path)).text(), path
        assert MADE_UP not in redact(f"failed with {MADE_UP}")

        # the model on this PC was set up first and keeps answering: the page must not promise that Claude will
        app.db.set_setting("brain.mode", "local")
        resp = await web.post("/api/ai-key", json={"key": MADE_UP})
        assert (await resp.json())["mode"] == "local"
        app.db.set_setting("brain.mode", "claude")

        resp = await web.post("/api/ai-key", json={"key": MADE_UP + "2"})
        assert resp.status == 200 and app.brain.client is not client  # the old key's client is gone

        resp = await web.delete("/api/ai-key")
        assert resp.status == 200 and (await resp.json())["set"] is False
        assert not app.brain.available and env.read_bytes() == ENV
        assert MADE_UP not in caplog.text
    finally:
        await web.close()
        await app.stop()
