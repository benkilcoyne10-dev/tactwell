"""A fresh store runs its scheduled loops at several clock times and asks for no host outside this PC."""
from __future__ import annotations

import asyncio
import socket
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from basil.app import BasilApp
from basil.clock import Clock
from basil.config import Settings

from tests.conftest import CHICAGO

# a Monday, the 1st, a quarter's last days, a Sunday evening: every time window a loop has
WHEN = [datetime(2027, 2, 1, h, 5, tzinfo=CHICAGO) for h in (0, 2, 4, 6, 8, 9, 12, 18, 22)] + [
    datetime(2027, 2, 7, 18, 5, tzinfo=CHICAGO), datetime(2027, 3, 29, 9, 5, tzinfo=CHICAGO)]


@pytest.mark.parametrize("opted_in", [False, True])
async def test_a_fresh_store_asks_for_no_outside_host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                      opted_in: bool) -> None:
    asked: list[str] = []
    now = {"at": WHEN[0]}
    guarded_lookup, guarded_connect = socket.getaddrinfo, socket.socket.connect
    local = ("", "localhost", "0.0.0.0", "::", "::1", socket.gethostname())

    def note(host: Any) -> None:
        name = host.decode() if isinstance(host, bytes) else host
        if name is not None and name not in local and not str(name).startswith("127."):
            asked.append(f"{now['at']:%a %H:%M} {name}")

    def lookup(host: Any, *a: Any, **k: Any) -> Any:
        note(host)
        return guarded_lookup(host, *a, **k)

    def connect(self: Any, address: Any) -> Any:
        if isinstance(address, tuple):
            note(address[0])
        return guarded_connect(self, address)

    real_sleep = asyncio.sleep

    async def fast(delay: float, result: Any = None) -> Any:  # every loop's wait is over almost at once
        return await real_sleep(min(delay, 0.05), result)

    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(asyncio, "sleep", fast)
    s = Settings(data_dir=tmp_path / "data", workspace_dir=tmp_path / "data" / "workspace",
                 skills_dir=tmp_path / "data" / "skills", seed_profile=str(tmp_path / "none.yaml"),
                 mcp_config=str(tmp_path / "none.json"), mindmap_seed=str(tmp_path / "none.json"),
                 home_layout=str(tmp_path / "none.json"), google_token=str(tmp_path / "data" / "g.json"),
                 google_credentials=str(tmp_path / "none.json"), ha_entity_map=str(tmp_path / "none.json"),
                 garmin_tokenstore=str(tmp_path / "data" / "garmin"), tts_backend="browser", stt_backend="none")
    s.ensure_dirs()
    clock = Clock("America/Chicago")
    clock.freeze(WHEN[0])
    app = BasilApp(s, None, clock=clock, background=True, mcp_config={})
    if opted_in:  # the switches are real: turned on, the same run does ask (so the quiet run proves something)
        app.flags.set("23-package-check", True)  # the agenda radar has no switch on a new install
    await app.start()
    try:
        for at in WHEN:
            now["at"] = at
            clock.freeze(at)
            await real_sleep(1.0)
    finally:
        await app.stop()
    hosts = {line.rsplit(" ", 1)[1] for line in asked}
    expected = {"api.osv.dev"} if opted_in else set()
    assert hosts == expected, "\n".join(sorted(set(asked)))
