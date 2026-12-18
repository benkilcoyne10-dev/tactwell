"""The wall's answer card: /api/station/alone says only yes or no, and needs the token away from this PC."""
from __future__ import annotations

import pytest

from tests.test_audit_routes import AWAY, served  # noqa: F401 - the fixture


@pytest.mark.parametrize("alone", [True, False])
async def test_only_a_yes_or_no(served, alone: bool) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    basil, client = served
    rooms = []

    async def read(room: str) -> dict:
        rooms.append(room)
        return {"alone": alone, "reason": "people says someone else may be here", "signals": {}}

    basil.closeness.alone.read = read
    assert await (await client.get("/api/station/alone")).json() == {"alone": alone}
    assert await (await client.get("/api/station/alone?room=gym")).json() == {"alone": alone}
    assert rooms == ["living_room", "gym"]
    assert (await client.get("/api/station/alone", headers=AWAY)).status == 401
