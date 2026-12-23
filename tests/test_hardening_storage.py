"""Hardening, Dec 22: a full disk and damaged saved settings, on the real app."""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil import server
from basil.app import BasilApp


class _Full:
    """The database on a full disk: reads work, every write is refused as SQLite refuses it."""

    def __init__(self, conn: Any) -> None:
        self.conn = conn

    def __getattr__(self, name: str) -> Any:
        return getattr(self.conn, name)

    def execute(self, sql: str, *args: Any) -> Any:
        if re.match(r"\s*(INSERT|UPDATE|DELETE|REPLACE)", sql, re.I):
            raise sqlite3.OperationalError("database or disk is full")
        return self.conn.execute(sql, *args)


async def test_a_full_disk_is_said_in_plain_words_and_nothing_is_claimed(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    settings.api_token = ""
    app = BasilApp(settings, client=fake_client, background=False)
    client = TestClient(TestServer(server.create_app(app)))
    await client.start_server()
    app.db.conn = _Full(app.db.conn)  # type: ignore[assignment]
    try:
        said = await (await client.post("/api/chat", json={"text": "remind me to call mom at 5 pm"})).json()
        assert "disk is full" in said["error"] and "OperationalError" not in said["error"] and "text" not in said
        async with client.ws_connect("/ws") as ws:
            await ws.send_json({"type": "chat", "text": "add milk to my tasks", "id": "a1"})
            while (got := await ws.receive_json(timeout=20)).get("type") not in ("error", "reply"):
                pass
        assert got["type"] == "error" and "disk is full" in got["error"] and "OperationalError" not in got["error"]
    finally:
        await client.close()
        app.db.close()


@pytest.mark.parametrize("junk", ["{", "null", "[1]", '"x"', "5", "\0\0\0\0"])
def test_the_app_starts_whatever_one_saved_setting_holds(settings, fake_client, junk) -> None:  # type: ignore[no-untyped-def]
    names = set()
    for path in Path(server.__file__).parent.rglob("*.py"):  # every setting name the code spells out
        names |= set(re.findall(r'"([a-z_]+\.[a-z_.]+)"', path.read_text(encoding="utf-8")))
    first = BasilApp(settings, client=fake_client, background=False)
    names |= {r["key"] for r in first.db.query("SELECT key FROM settings")}
    for name in names:
        first.db.set_setting(name, junk)
    first.db.close()
    BasilApp(settings, client=fake_client, background=False).db.close()
