"""Reading a reply in the HUD API tests (the ``api`` fixture, the app behind a test client, is in conftest)."""
from __future__ import annotations

from typing import Any


async def ok(resp: Any, status: int = 200) -> Any:
    assert resp.status == status, await resp.text()
    return await resp.json()
