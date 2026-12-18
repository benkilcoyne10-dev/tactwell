"""The fitness pack's workout log works on a new install.

A new install hides every route under /api/gym (the first owner's coaching sessions, basil/generic.py), and that
took /api/gym/log, the fitness pack's own "logged by voice, one tap to save" page, with it: after picking Fitness
the log answered 404, and its card sat only inside the owner-only Gym sessions section.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil import generic, packs
from basil.app import BasilApp
from basil.config import Settings
from basil.server import create_app

ROOT = Path(__file__).resolve().parents[1]


def settings_for(tmp_path: Path) -> Settings:
    return Settings.from_env({
        "BASIL_DATA_DIR": str(tmp_path), "BASIL_SEED_PROFILE": str(tmp_path / "none.yaml"),
        "BASIL_MINDMAP_SEED": str(tmp_path / "none.json"), "BASIL_MCP_CONFIG": str(tmp_path / "mcp.json"),
        "BASIL_TTS": "browser", "BASIL_STT": "none", "BASIL_TIMEZONE": "America/Chicago"}, dotenv=None)


@pytest.fixture(autouse=True)
def _packs_put_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """A pick switches flags on in this process: each one goes back to how it was after the test."""
    monkeypatch.setattr(packs, "_switched", set())
    monkeypatch.setattr(packs, "_at_start", None)
    for pack in packs.PACKS.values():
        for flag in pack["flags"]:
            monkeypatch.setenv(flag, "off")  # recorded, so the teardown restores it
            monkeypatch.delenv(flag)


async def test_the_workout_log_answers_on_a_new_install(tmp_path: Path) -> None:
    app = BasilApp(settings_for(tmp_path), background=False, mcp_config={})
    await app.start()
    web = TestClient(TestServer(create_app(app)))
    await web.start_server()
    try:
        assert app.generic
        resp = await web.get("/api/gym/log")
        assert resp.status == 200, await resp.text()
        assert (await resp.json()) == {"on": False}
        # the pick switches it on (basil/packs.py): the page and the one-tap save both answer
        assert (await web.post("/api/packs", json={"packs": ["fitness"]})).status == 200
        page = await (await web.get("/api/gym/log")).json()
        assert page["on"] is True
        made = await web.post("/api/gym/log", json={"text": "bench 135 for 3 sets of 5"})
        assert made.status == 201, await made.text()
        draft = (await made.json())["drafts"][0]["id"]
        saved = await web.post(f"/api/gym/log/{draft}/confirm", json={})
        assert saved.status == 200, await saved.text()
        # the coaching sessions around it stay hidden
        assert (await web.get("/api/gym/sessions")).status == 404
        assert (await web.get("/api/gym")).status == 404
    finally:
        await web.close()
        await app.stop()


def test_only_the_log_is_let_through() -> None:
    assert not generic.hidden_route("/api/gym/log")
    assert not generic.hidden_route("/api/gym/log/3/confirm")
    assert generic.hidden_route("/api/gym/sessions")
    assert generic.hidden_route("/api/gym/lifts")
    assert generic.hidden_route("/api/gym/logbook")


def test_the_health_page_shows_the_log_when_the_pack_is_on() -> None:
    body = (ROOT / "hud" / "src" / "components" / "BodyPage.tsx").read_text(encoding="utf-8")
    section = re.search(r'\.\.\.\(fitness && !flags\.owner \? \[\{ key: "workouts", label: "Workouts", '
                        r'render: \(\) => <WorkoutLog version=\{basil\.version\} />', body)
    loaded = 'const WorkoutLog = lazy(() => import("./WorkoutLog"));' in body
    assert section is not None and loaded, "BodyPage has no Workouts section for the fitness pack"
