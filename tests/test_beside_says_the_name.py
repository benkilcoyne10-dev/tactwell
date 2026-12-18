"""The hotkey window and its prompts use the public name, or the name the person chose, never the internal one."""
from __future__ import annotations

from typing import Any

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from basil import brand
from basil.companion import host
from tests.test_companion import SEEN, app  # noqa: F401 - the fixture

INTERNAL = "Bas" + "il"


async def test_the_window_and_its_prompts_say_the_public_or_the_chosen_name(app: Any, tmp_path: Any) -> None:  # noqa: F811
    server = web.Application()
    host.install(server, app, lambda _r: False, tmp_path)
    try:
        for chosen, want in ((None, brand.NAME), ("Juniper", "Juniper")):
            brand.set_assistant(chosen)
            async with TestClient(TestServer(server)) as client:
                assert (await (await client.get("/api/beside")).json())["name"] == want
            app.model.seen.clear()
            for action in ("ask", "explain", "reply"):
                await app.beside.do({"action": action, "words": "what is this?", "look": SEEN})
            systems = [system for system, _user in app.model.seen]
            assert len(systems) == 3 and all(f"You are {want}" in s and INTERNAL not in s for s in systems)
    finally:
        brand.set_assistant(None)
