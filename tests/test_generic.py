"""A new install shows nothing from the first owner's life; an install that already has data is unchanged."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from aiohttp.test_utils import TestClient, TestServer

from basil import generic
from basil.app import BasilApp
from basil.clock import Clock
from basil.config import Settings
from basil.db import Database
from basil.flags import Flags
from basil.server import create_app

# words that only make sense in one person's life (a project, a move, coaching, a gym, a course, their hardware)
OWNER = re.compile(
    r"signature|project|clerk|ballot|member|garden.club|licen[sc]e step|coaching|\bclient|gym session|flight check|"
    r"move.in|coursework|\bVA\b|desk speaker|desk mic|honeywell|sauna|cold plunge|lacrosse", re.I)


def settings_for(tmp_path: Path) -> Settings:
    return Settings.from_env({
        "BASIL_DATA_DIR": str(tmp_path), "BASIL_SEED_PROFILE": str(tmp_path / "none.yaml"),
        "BASIL_MINDMAP_SEED": str(tmp_path / "none.json"), "BASIL_MCP_CONFIG": str(tmp_path / "mcp.json"),
        "BASIL_TTS": "browser", "BASIL_STT": "none", "BASIL_TIMEZONE": "America/Chicago"}, dotenv=None)


async def started(tmp_path: Path) -> tuple[BasilApp, TestClient]:
    app = BasilApp(settings_for(tmp_path), background=False, mcp_config={})
    await app.start()
    app.brain.local = app.brain.backup = None  # no model on this PC: only instant answers reply
    web = TestClient(TestServer(create_app(app)))
    await web.start_server()
    return app, web


async def test_a_fresh_install_shows_nothing_of_the_owner(tmp_path: Path) -> None:
    app, web = await started(tmp_path)
    try:
        assert app.generic
        for path in generic.ROUTES:
            assert (await web.get(path)).status == 404, path
        assert not {t.name for t in app.registry.list()} & set(generic.TOOLS)
        for tool in app.registry.list():
            hit = re.search(r"garden.club|desk speaker|desk mic|honeywell|sauna|lacrosse", tool.description, re.I)
            assert not hit, (tool.name, hit)
        for path in ("/api/state", "/api/kpis", "/api/setup", "/api/fresh-start", "/api/mind", "/api/waiting",
                     "/api/settings", "/api/rooms", "/api/protocols", "/api/habits", "/api/staff"):
            resp = await web.get(path)
            if resp.status == 404:
                continue
            hit = OWNER.search(await resp.text())
            assert not hit, (path, hit)
        for i, phrase in enumerate(("status", "good morning", "full report", "plan room", "talk prep",
                                    "how are my client check-ins", "what's the lacrosse schedule", "mission news",
                                    "how's the gym", "what can you do", "what am I waiting on")):
            resp = await web.post("/api/chat", json={"text": phrase, "session": f"g{i}"})
            reply = (await resp.json()).get("text", "")
            assert not OWNER.search(reply), (phrase, reply)
        flags = Flags(app.db, hide_owner=True)
        assert generic.FLAG in flags.off() and set(generic.SWITCHES_OFF) <= set(flags.off())
        assert not any(s["id"] in generic.SWITCHES_OFF for s in (await (await web.get("/api/flags")).json())["switches"])
        assert app.pain.recovery_log() is None
    finally:
        await web.close()
        await app.stop()


async def test_an_install_that_already_has_data_is_unchanged(tmp_path: Path) -> None:
    db = Database(settings_for(tmp_path).db_path)
    db.set_setting("anything", json.dumps(1))  # any saved setting: this store was in use before
    db.close()
    app, web = await started(tmp_path)
    try:
        assert not app.generic
        assert generic.FLAG not in Flags(app.db).off()
        names = {t.name for t in app.registry.list()}
        assert {"surround", "thermostat_check"} <= names
        assert app.pain.recovery_log() is not None
    finally:
        await web.close()
        await app.stop()


def test_hidden_routes_do_not_swallow_neighbours() -> None:
    assert generic.hidden_route("/api/client/prep")
    assert not generic.hidden_route("/api/clientele")


async def test_a_fresh_install_still_gets_heads_ups(tmp_path: Path) -> None:
    """A quieted feature hands the heads-up round an empty list, not nothing."""
    app, web = await started(tmp_path)
    try:
        assert app.generic and isinstance(await app.headsup.items(), list)
    finally:
        await web.close()
        await app.stop()


async def test_a_fresh_install_gets_no_filing_window_nudge_on_today(tmp_path: Path) -> None:
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 8, 10, 30, tzinfo=ZoneInfo("America/Chicago")))  # inside the window, awake hours
    app = BasilApp(settings_for(tmp_path), clock=clock, background=False, mcp_config={})
    await app.start()
    web = TestClient(TestServer(create_app(app)))
    await web.start_server()
    try:
        hit = OWNER.search(await (await web.get("/api/today")).text())
        assert not hit, hit
    finally:
        await web.close()
        await app.stop()


async def test_an_update_from_the_public_build_gets_no_owner_tools(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # an install updated from 0.1.6 already has data, so it is not new; the public build has no private modules
    import basil.app as app_module

    monkeypatch.setattr(app_module, "has_season", lambda: False)
    db = Database(settings_for(tmp_path).db_path)
    db.set_setting("anything", json.dumps(1))
    db.close()
    app, web = await started(tmp_path)
    try:
        assert not app.generic
        for tool in app.registry.list():
            assert not re.search(r"lacrosse", tool.name + tool.description, re.I), tool.name
        assert all(i["from"] != "drill" for i in app.contentcalendar.plan())
    finally:
        await web.close()
        await app.stop()


async def test_a_fresh_install_doesnt_answer_the_owners_coaching_and_posting(tmp_path: Path) -> None:
    """Player notes, coaching hours and the content calendar ("the veteran angle") are the first owner's: on a new
    install they say nothing, so the question goes on to a model like any other."""
    app, web = await started(tmp_path)
    try:
        assert app.generic
        quiet = [app.contentcalendar, app.booking, app.player_notes]
        assert not any(getattr(f, "__self__", None) in quiet for f in app.instant.extras)
        for i, phrase in enumerate(("what should I post this week?", "what times can I offer?",
                                    "player note for Jake: great footwork today")):
            reply = (await (await web.post("/api/chat", json={"text": phrase, "session": f"q{i}"})).json())["text"]
            assert not re.search(r"veteran|coaching hours|Noted for Jake|Kept private", reply, re.I), (phrase, reply)
    finally:
        await web.close()
        await app.stop()


async def test_a_fresh_install_has_no_coaching_job_radar_or_client_programs(tmp_path: Path) -> None:
    """The job radar is the first owner's paid weekly search for coaching jobs, and Programs builds a client's program
    for their coaching business: a new install neither answers for them nor runs the search."""
    app, web = await started(tmp_path)
    try:
        assert not any(getattr(f, "__self__", None) in (app.jobradar, app.programs)
                       for f in app.instant.extras + app.headsup.extras)
        for i, phrase in enumerate(("any new coaching jobs?", "build a 3 day program for Sam")):
            reply = (await (await web.post("/api/chat", json={"text": phrase, "session": f"j{i}"})).json())["text"]
            assert not re.search(r"job radar|program for Sam|drafts/program", reply, re.I), (phrase, reply)
        src = (Path(__file__).resolve().parent.parent / "basil" / "app.py").read_text(encoding="utf-8")
        assert re.search(r"if not self\.generic:[^\n]*\n\s+self\._begin\(self\.jobradar\.start\)", src)
    finally:
        await web.close()
        await app.stop()
