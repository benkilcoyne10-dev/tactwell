"""D16-7 milestone 3: automations in the app: the hook-up, the dry run, the routes and the automation tool."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from aiohttp.test_utils import TestClient, TestServer

from basil.automations import dryrun
from basil.automations.parse import parse
from basil.skills.registry import ToolContext

TOKEN = "t" * 32
AWAY = {"X-Forwarded-For": "100.64.0.9"}
HEAD = {"X-Basil-Token": TOKEN, **AWAY}
CHI = ZoneInfo("America/Chicago")


async def serve(settings, fake_client, monkeypatch, on: bool = True):  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from basil.server import create_app

    if on:
        monkeypatch.setenv("BASIL_AUTOMATIONS", "on")
    else:
        monkeypatch.delenv("BASIL_AUTOMATIONS", raising=False)
    app = BasilApp(replace(settings, api_token=TOKEN, weather_lat="40.0", weather_lon="-90.0"), fake_client,
                   background=False, mcp_config={})
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    return client, app


async def test_off_by_default(settings, fake_client, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    client, app = await serve(settings, fake_client, monkeypatch, on=False)
    try:
        assert app.automations is None and app.registry.get("automation") is None
        assert (await client.get("/api/automations", headers=HEAD)).status == 404
        assert (await client.post("/api/automations", json={"sentence": "x"}, headers=HEAD)).status == 404
        assert "automations" not in (await (await client.get("/api/flags", headers=HEAD)).json()).get("cards", [])  # no card on Today
        # the demo house's Noticed card brings its own engine (SENSES.md); a real house without the switch has no tables
        assert app.hardware.simulated or not app.db.one("SELECT 1 AS x FROM sqlite_master WHERE name LIKE 'automation%'")
        assert app.senses is None or app.hardware.simulated
    finally:
        await client.close()
        app.db.close()


async def test_draft_dry_run_then_switch_on(settings, fake_client, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    client, app = await serve(settings, fake_client, monkeypatch)
    try:
        assert (await client.get("/api/automations", headers=AWAY)).status == 401
        made = await client.post("/api/automations", headers=HEAD,
                                 json={"sentence": "When there's motion on the porch after dark, turn on the porch light"})
        assert made.status == 201
        item = await made.json()
        assert item["on"] is False and item["text"].startswith("When motion starts")
        rid = item["id"]
        early = await client.post(f"/api/automations/{rid}/on", headers=HEAD)
        assert early.status == 409 and "dry run first" in (await early.json())["error"]
        dry = await (await client.post(f"/api/automations/{rid}/dry-run", headers=HEAD)).json()
        assert "would never have run" in dry["summary"] and dry["note"]
        assert (await (await client.post(f"/api/automations/{rid}/on", headers=HEAD)).json())["on"] is True
        listed = await (await client.get("/api/automations", headers=HEAD)).json()
        assert [r["id"] for r in listed["rules"]] == [rid] and listed["sun"] == ""
        bad = await client.post("/api/automations", headers=HEAD, json={"sentence": "At 9 pm unlock the front door"})
        assert bad.status == 422 and "never change locks" in (await bad.json())["error"]
        unread = await client.post("/api/automations", headers=HEAD, json={"sentence": "make it nice"})
        assert unread.status in (400, 422)
        edit = await client.put(f"/api/automations/{rid}", headers=HEAD,
                                json={"rule": {**item["rule"], "actions": [{"type": "unlock", "door": "front"}]}})
        assert edit.status == 422
        assert (await client.delete(f"/api/automations/{rid}", headers=HEAD)).status == 200
        assert (await client.post(f"/api/automations/{rid}/on", headers=HEAD)).status == 404
    finally:
        await client.close()
        app.db.close()


async def test_the_card_is_listed_and_only_a_person_presses(settings, fake_client, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    client, app = await serve(settings, fake_client, monkeypatch)
    try:
        assert (await (await client.get("/api/flags", headers=HEAD)).json())["cards"][0] == "automations"
        item = await app.automations.draft("At 7 pm say hello")
        app.automations.mark_checked(item["id"], item["rule"])
        app.pc.running = 1  # a command or skill Basil started is running on this PC
        here = {"X-Basil-Token": TOKEN}
        for method, path in (("POST", ""), ("PUT", f"/{item['id']}"), ("DELETE", f"/{item['id']}"),
                             ("POST", f"/{item['id']}/dry-run"), ("POST", f"/{item['id']}/on"), ("POST", "/runs/1/undo")):
            assert (await client.request(method, "/api/automations" + path, json={}, headers=here)).status == 409
        assert (await client.post(f"/api/automations/{item['id']}/off", headers=here)).status == 200  # off always works
    finally:
        await client.close()
        app.db.close()


async def test_no_model_is_a_plain_answer(settings, fake_client, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from basil.brain.jobs import NoModel

    client, app = await serve(settings, fake_client, monkeypatch)

    async def spent(*_: Any, **__: Any) -> None:
        raise NoModel("The spending limit is used up.")

    monkeypatch.setattr("basil.brain.jobs.ask", spent)
    try:
        r = await client.post("/api/automations", headers=HEAD, json={"sentence": "make the place feel nice at night"})
        assert r.status == 400 and "spending limit" in (await r.json())["error"]
    finally:
        await client.close()
        app.db.close()


async def test_tool_drafts_only_from_the_users_words(settings, fake_client, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    client, app = await serve(settings, fake_client, monkeypatch)
    try:
        tool = app.registry.get("automation")
        said = "every evening at 9 turn off all the lights"
        ok = await tool.handler({"sentence": said}, ToolContext(source="chat", user_text=said))
        assert ok["reads"].startswith("Every day at 9:00 PM") and app.automations.get(ok["draft"])["on"] is False
        mail = await tool.handler({"sentence": "when I get home turn on the porch light"},
                                  ToolContext(source="chat", user_text="read my mail", read_outside=("mail",)))
        assert "didn't say this rule" in mail["error"]
        bot = await tool.handler({"sentence": said}, ToolContext(source="scheduler", user_text=said))
        assert "only the user" in bot["error"]
        listed = await tool.handler({}, ToolContext(source="chat"))
        assert len(listed["rules"]) == 1
    finally:
        await client.close()
        app.db.close()


def _events(start: datetime) -> list[dict[str, Any]]:
    """Two weeks: home at 5:30 PM on weekdays (dark in December), at noon on the weekend."""
    out: list[dict[str, Any]] = [{"event": "snapshot", "at": (start - timedelta(hours=1)).timestamp(), "presence": "away",
                                  "house": {"rooms": {"living_room": {"light": {"on": False}}}}}]
    for d in range(14):
        day = start + timedelta(days=d)
        home = day.replace(hour=17, minute=30) if day.weekday() < 5 else day.replace(hour=12, minute=0)
        out.append({"event": "presence", "at": home.timestamp(), "state": "home", "previous": "away"})
        out.append({"event": "presence", "at": (home + timedelta(hours=3)).timestamp(), "state": "away",
                    "previous": "home"})
        out.append({"event": "device", "at": (home + timedelta(minutes=1)).timestamp(), "kind": "light",
                    "id": "living_room", "state": "on", "source": "rule:r00000000"})
    return out


def test_dry_run_counts_and_reasons() -> None:
    now = datetime(2026, 12, 13, 0, 0, tzinfo=CHI)
    start = now - timedelta(days=14) + timedelta(minutes=5)
    rule = parse("When I get home after dark, turn on the living room light")
    result = dryrun.run(rule, _events(start), now, lat=40.0, lon=-90.0)
    assert result["ran"] == 10 and result["skipped"] == 4 and result["note"] == ""
    assert result["summary"] == "In the last 14 days it would have run 10 times and been skipped 4 times."
    skip = next(r for r in result["rows"] if not r["ran"])
    assert skip["why"].startswith("you got home, but it was still light out (sunset")
    assert result["would_do"] == ["turn on the Living room light"]


def test_dry_run_rule_changes_never_start_a_device_rule_and_short_history() -> None:
    now = datetime(2026, 12, 13, 0, 0, tzinfo=CHI)
    start = now - timedelta(days=3)
    rule = parse("When the living room light turns on, say lights on")
    result = dryrun.run(rule, [e for e in _events(start) if e["at"] < now.timestamp()], now)
    assert result["ran"] == 0 and "days recorded so far" in result["summary"] and result["note"]


def test_dry_run_time_rule_with_delay_and_quiet_hours() -> None:
    now = datetime(2026, 12, 13, 0, 0, tzinfo=CHI)
    rule = parse("Every night at 11 say bedtime, not during quiet hours")
    start = now - timedelta(days=14)
    result = dryrun.run(rule, [{"event": "snapshot", "at": start.timestamp() - 60, "house": {}}], now)
    assert result["ran"] == 0 and result["skipped"] == 14 and result["rows"][0]["why"].endswith("quiet hours")
    rule2 = parse("When I get home, wait 10 minutes then say hi")
    result2 = dryrun.run(rule2, _events(start + timedelta(minutes=5)), now)
    assert result2["ran"] == 14
