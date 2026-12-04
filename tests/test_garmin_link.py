"""Connect Garmin in the app, and the preview-then-confirm file import. Garmin is a fake here: nothing here has
signed in to the real service."""
from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil import garmin_link
from basil.app import BasilApp
from basil.config import Settings
from basil.db import Database
from basil.integrations.health import HealthStore, has_garmin_tokens
from basil.server import create_app

EMAIL, SECRET = "someone@example.com", "made-up-pass-w0rd"


class GarminConnectAuthenticationError(Exception):
    pass


class GarminConnectTooManyRequestsError(Exception):
    pass


class FakeGarmin:
    mode = "ok"

    def __init__(self, email, password, return_on_mfa=False):
        assert return_on_mfa
        self.password = password
        self.client = SimpleNamespace(dump=self._dump)

    def login(self):
        if self.mode == "rate":
            raise GarminConnectTooManyRequestsError(f"429 for {EMAIL}")
        if self.password != SECRET:
            raise GarminConnectAuthenticationError(f"401 for {EMAIL}")
        return ("needs_mfa", {"state": 1}) if self.mode == "mfa" else (None, None)

    def resume_login(self, state, code):
        assert state == {"state": 1} and self.password is None
        if code != "123456":
            raise GarminConnectAuthenticationError("bad code")

    def _dump(self, folder):
        Path(folder).mkdir(parents=True, exist_ok=True)
        (Path(folder) / "garmin_tokens.json").write_text('{"di_token": "made-up"}', encoding="utf-8")


def _link(tmp_path: Path, **kw) -> garmin_link.GarminLink:
    settings = SimpleNamespace(garmin_tokenstore=str(tmp_path / "tok"), garmin_email="", garmin_password="")
    return garmin_link.GarminLink(settings, factory=FakeGarmin, **kw)


def test_sign_in_code_expiry_and_disconnect(tmp_path: Path) -> None:
    FakeGarmin.mode, now = "mfa", [0.0]
    link = _link(tmp_path, time_fn=lambda: now[0])
    assert link.sign_in(EMAIL, SECRET)["waiting_for_code"] and not link.status()["connected"]
    now[0] = garmin_link.CODE_WAIT_S + 1
    with pytest.raises(garmin_link.GarminLinkError, match="No sign-in is waiting"):
        link.code("123456")
    link.sign_in(EMAIL, SECRET)
    with pytest.raises(garmin_link.GarminLinkError) as wrong:
        link.code("000000")
    assert str(wrong.value) == garmin_link.BAD_CODE
    link.sign_in(EMAIL, SECRET)
    assert link.code("123456")["connected"] and has_garmin_tokens(link.settings.garmin_tokenstore)
    assert all(SECRET not in p.read_text(encoding="utf-8") for p in tmp_path.rglob("*") if p.is_file())
    assert not link.disconnect()["connected"] and not has_garmin_tokens(link.settings.garmin_tokenstore)


@pytest.mark.parametrize(("mode", "password", "says"), [("ok", "nope", garmin_link.BAD_LOGIN),
                                                        ("rate", SECRET, garmin_link.RATE)])
def test_errors_are_fixed_sentences(tmp_path: Path, caplog, mode: str, password: str, says: str) -> None:
    FakeGarmin.mode = mode
    caplog.set_level(logging.DEBUG)
    with pytest.raises(garmin_link.GarminLinkError) as why:
        _link(tmp_path).sign_in(EMAIL, password)
    assert str(why.value) == says and EMAIL not in caplog.text and password not in caplog.text


async def test_routes_are_this_pc_only(tmp_path: Path, monkeypatch, caplog) -> None:
    FakeGarmin.mode = "ok"
    monkeypatch.setattr(garmin_link, "_library", lambda: FakeGarmin)
    monkeypatch.setattr(garmin_link, "installed", lambda: True)
    settings = Settings.from_env({
        "BASIL_DATA_DIR": str(tmp_path / "data"), "BASIL_SEED_PROFILE": str(tmp_path / "none.yaml"),
        "BASIL_MINDMAP_SEED": str(tmp_path / "none.json"), "BASIL_MCP_CONFIG": str(tmp_path / "mcp.json"),
        "BASIL_TTS": "browser", "BASIL_STT": "none", "BASIL_API_TOKEN": "t" * 32}, dotenv=None)
    app = BasilApp(settings, background=False, mcp_config={})
    await app.start()

    async def no_round(**_: object) -> dict:
        return {}

    app.garmin_sync.run_round = no_round
    web = TestClient(TestServer(create_app(app)))
    await web.start_server()
    caplog.set_level(logging.DEBUG)
    body = {"email": EMAIL, "password": SECRET}
    try:
        for headers in ({"Origin": "https://evil.example"}, {"X-Forwarded-For": "100.64.0.9"}):
            headers = {**headers, "X-Basil-Token": "t" * 32}
            assert (await web.post("/api/garmin", json=body, headers=headers)).status == 403
            assert (await web.delete("/api/garmin", headers=headers)).status == 403
        assert not has_garmin_tokens(settings.garmin_tokenstore)
        resp = await web.post("/api/garmin", json=body)
        text = await resp.text()
        assert resp.status == 200 and (await resp.json())["connected"]
        assert SECRET not in text and EMAIL not in text and SECRET not in caplog.text
        resp = await web.delete("/api/garmin")
        assert resp.status == 200 and not (await resp.json())["connected"]
    finally:
        await web.close()
        await app.stop()


def _preview(tmp_path: Path, store: HealthStore, name: str, text: str) -> dict:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return store.read_file_for_preview(str(path), name)


@pytest.mark.parametrize(("text", "days", "workouts", "meals"), [
    ("Date,Steps,Resting Heart Rate\n2026-11-30,9000,52\n2026-12-01,8000,53\n", 2, 0, 0),
    ("Activity Type,Date,Time,Calories,Avg HR\nRunning,2026-11-30 07:00:00,00:32:00,300,150\n", 0, 1, 0),
    ("Date,Item,Calories\n2026-11-30,Toast,200\n", 0, 0, 1)])
def test_csv_preview_writes_nothing_until_confirmed(tmp_path: Path, text, days, workouts, meals) -> None:
    store = HealthStore(Database(tmp_path / "h.db"))

    def rows() -> int:
        return sum(store.db.one(f"SELECT COUNT(*) AS n FROM {t}")["n"]
                   for t in ("health_daily", "workouts", "food_log"))

    found = _preview(tmp_path, store, "x.csv", text)
    assert (len(found["days"]), len(found["workouts"]), found["meals"]) == (days, workouts, meals)
    assert rows() == 0
    store.import_export(found)
    assert rows() == days + workouts + meals


def test_an_unknown_csv_is_refused(tmp_path: Path) -> None:
    store = HealthStore(Database(tmp_path / "h.db"))
    with pytest.raises(garmin_link_refusal()):
        _preview(tmp_path, store, "x.csv", "colour,size\nred,2\n")


def garmin_link_refusal():
    from basil.integrations.health_import import ImportRefused

    return ImportRefused
