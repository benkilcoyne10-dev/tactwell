"""A second copy of Basil stops at the port, before it starts anything."""
from __future__ import annotations

import asyncio
import socket
from types import SimpleNamespace

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import unused_port

from basil import server


@pytest.fixture(autouse=True)
def _data_dir(tmp_path) -> None:  # type: ignore[no-untyped-def]
    Fake.settings = SimpleNamespace(data_dir=tmp_path)


class Fake:
    hardware, brain = SimpleNamespace(mode="off"), SimpleNamespace(available=False)
    settings: SimpleNamespace

    def __init__(self, fail: bool = False) -> None:
        self.fail, self.calls = fail, []

    async def start(self) -> None:
        self.calls.append("start")
        if self.fail:
            raise RuntimeError("no start")

    async def stop(self) -> None:
        self.calls.append("stop")


async def test_a_taken_port_starts_nothing() -> None:
    with socket.socket() as held:
        held.bind(("127.0.0.1", 0))
        held.listen()
        fake = Fake()
        with pytest.raises(server.PortTaken):
            await server.serve(fake, "127.0.0.1", held.getsockname()[1])  # type: ignore[arg-type]
    assert fake.calls == []


async def test_it_serves_on_the_claimed_port_and_stops(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    app = web.Application()
    app.router.add_get("/", lambda _: _ok())
    monkeypatch.setattr(server, "create_app", lambda _: app)
    fake, port = Fake(), unused_port()
    task = asyncio.create_task(server.serve(fake, "127.0.0.1", port))  # type: ignore[arg-type]
    async with aiohttp.ClientSession() as session:
        for _ in range(100):
            try:
                async with session.get(f"http://127.0.0.1:{port}/") as resp:
                    assert await resp.text() == "ok"
                break
            except aiohttp.ClientConnectionError:
                await asyncio.sleep(0.05)
        else:
            pytest.fail("never answered")
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert fake.calls == ["start", "stop"]


async def _ok() -> web.Response:
    return web.Response(text="ok")


async def test_a_failed_start_is_stopped() -> None:
    fake = Fake(fail=True)
    with pytest.raises(RuntimeError):
        await server.serve(fake, "127.0.0.1", unused_port())  # type: ignore[arg-type]
    assert fake.calls == ["start", "stop"]


def test_a_second_start_says_so_plainly(settings, monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    from basil import __main__ as cli
    from basil import app as app_mod

    monkeypatch.setattr(app_mod, "BasilApp", lambda _s: Fake())
    monkeypatch.setattr(cli, "above_normal_priority", lambda: None)
    monkeypatch.setattr(cli, "watch_python_pauses", lambda: None)
    with socket.socket() as held:
        held.bind(("127.0.0.1", 0))
        held.listen()
        args = SimpleNamespace(host="127.0.0.1", port=held.getsockname()[1])
        assert cli.cmd_serve(settings, args) == 1
    assert "already running" in capsys.readouterr().out
