"""A restart can take its port back at once.

serve() bound its port with a plain bind. On Linux and macOS, once the stopped copy had served a page, its port
stayed in TIME_WAIT for about a minute and the new copy was refused: "Port ... is in use, so Tactwell is probably
already running", nothing started. The first-run robot's restart step measured about a minute of refusals on
Linux. A copy that is still listening must still be refused.
"""
from __future__ import annotations

import socket
from pathlib import Path
from types import SimpleNamespace

import pytest

from basil import server


class Started(Exception):
    """serve() got past claiming the port."""


def fake_app(data_dir: Path) -> SimpleNamespace:
    async def start() -> None:
        raise Started

    async def stop() -> None:
        return None

    return SimpleNamespace(settings=SimpleNamespace(data_dir=data_dir), start=start, stop=stop)


def listening_like_serve() -> socket.socket:
    """The stopped copy is this same version: its socket is made the way serve() makes it."""
    claim = getattr(server, "claim_port", None)
    if claim is not None:
        sock = claim("127.0.0.1", 0)
    else:  # 0.2.0: serve() made a plain socket and bound it
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    return sock


def served_once() -> int:
    """A port that answered one connection and was closed from its own side first (as an HTTP server does)."""
    listener = listening_like_serve()
    port = listener.getsockname()[1]
    client = socket.create_connection(("127.0.0.1", port))
    conn, _ = listener.accept()
    conn.close()  # the server side closes first: its end of the connection waits in TIME_WAIT
    client.close()
    listener.close()
    return port


async def test_a_restart_binds_the_port_it_just_served_on(tmp_path: Path) -> None:
    port = served_once()
    with pytest.raises(Started):
        await server.serve(fake_app(tmp_path), "127.0.0.1", port)  # type: ignore[arg-type]


async def test_a_copy_that_is_still_listening_still_refuses_a_second(tmp_path: Path) -> None:
    running = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    running.bind(("127.0.0.1", 0))
    running.listen(1)
    try:
        with pytest.raises(server.PortTaken):
            await server.serve(fake_app(tmp_path), "127.0.0.1", running.getsockname()[1])  # type: ignore[arg-type]
    finally:
        running.close()
