"""In-app feedback and the daily install count (basil/feedback.py). A local stand-in for the site's backend takes
every request, so nothing here reaches the internet, and the tests read exactly what each request carried."""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from basil import feedback
from basil.release import VERSION


class Db:
    def __init__(self, **values: str) -> None:
        self.values = dict(values)

    def get_setting(self, key: str, default: Any = None) -> Any:
        return self.values.get(key, default)

    def set_setting(self, key: str, value: str) -> None:
        self.values[key] = value


class Site:
    """The site's backend: records each request; ``status`` is what it answers."""

    def __init__(self) -> None:
        self.got: list[dict[str, Any]] = []
        self.status = 201

    async def handle(self, request: web.Request) -> web.Response:
        self.got.append({"table": request.match_info["table"], "headers": dict(request.headers),
                         "body": await request.json()})
        return web.Response(status=self.status)


@pytest.fixture
async def site(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    for env in (*feedback.OFF_ENVS, feedback.URL_ENV, feedback.KEY_ENV):
        monkeypatch.delenv(env, raising=False)
    s = Site()
    app = web.Application()
    app.router.add_post("/rest/{table}", s.handle)
    server = TestServer(app)
    await server.start_server()
    s.conf = {"url": f"http://127.0.0.1:{server.port}", "key": "publishable-test-key"}  # type: ignore[attr-defined]
    yield s
    await server.close()


def counter(tmp_path: Path, site: Site, db: Db | None = None, **kw: Any) -> feedback.InstallCount:
    return feedback.InstallCount(db or Db(**{feedback.TOLD_KEY: "1"}), tmp_path / "data",
                                 conf=lambda: site.conf, **kw)  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------------------------- where it goes
def test_no_site_file_means_nothing_is_ever_sent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(feedback.URL_ENV, raising=False)
    monkeypatch.delenv(feedback.KEY_ENV, raising=False)
    assert feedback.site(tmp_path / "missing.json") is None
    assert not (Path(feedback.__file__).parent / "site.json").exists()  # a source checkout has none
    bad = tmp_path / "site.json"
    for text in ("not json", "[]", '{"url": "http://plain.example", "key": "k"}', '{"url": "https://x.example"}',
                 '{"url": "https://x.example/?q=1", "key": "k"}'):
        bad.write_text(text, encoding="utf-8")
        assert feedback.site(bad) is None, text
    bad.write_text('{"url": "https://x.example/", "key": "k"}', encoding="utf-8")
    assert feedback.site(bad) == {"url": "https://x.example", "key": "k"}
    monkeypatch.setenv(feedback.URL_ENV, "https://y.example")
    monkeypatch.setenv(feedback.KEY_ENV, "k2")
    assert feedback.site(tmp_path / "missing.json") == {"url": "https://y.example", "key": "k2"}


# ---------------------------------------------------------------------------------------------- feedback
async def test_feedback_sends_only_what_the_user_wrote_and_the_version(site: Site) -> None:
    await feedback.send_feedback("  the mic button froze  ", "me@example.com", conf=site.conf)  # type: ignore[attr-defined]
    [req] = site.got
    assert req["table"] == "feedback"
    assert req["body"] == {"kind": "feedback", "email": "me@example.com",
                           "message": f"the mic button froze\n\nSent from Tactwell {VERSION} in the app"}
    assert req["headers"]["apikey"] == "publishable-test-key"
    assert req["headers"]["User-Agent"] == "Tactwell"  # not aiohttp's own, which names this Python


@pytest.mark.parametrize("message,email,why", [("", None, "Write something"), ("hi", "nope", "email"),
                                               ("x" * 2000, None, "too long")])
async def test_bad_feedback_is_refused_before_anything_is_sent(site: Site, message: str, email: Any, why: str) -> None:
    with pytest.raises(feedback.FeedbackError, match=why):
        await feedback.send_feedback(message, email, conf=site.conf)  # type: ignore[attr-defined]
    assert site.got == []


async def test_a_refused_or_unreachable_site_is_said_plainly(site: Site) -> None:
    site.status = 400
    with pytest.raises(feedback.FeedbackError, match="HTTP 400"):
        await feedback.send_feedback("hi", conf=site.conf)  # type: ignore[attr-defined]
    with pytest.raises(feedback.FeedbackError, match="Couldn't reach"):
        await feedback.send_feedback("hi", conf={"url": "http://127.0.0.1:9", "key": "k"})


# ---------------------------------------------------------------------------------------------- install count
async def test_one_ping_a_day_with_a_random_id_and_the_version_only(tmp_path: Path, site: Site) -> None:
    clock = [1_800_000_000.0]
    c = counter(tmp_path, site, now=lambda: clock[0])
    assert await c.ping() and await c.ping()
    [req] = site.got  # the second the same day sends nothing
    assert req["table"] == "install_pings"
    assert set(req["body"]) == {"install_id", "version"} and req["body"]["version"] == VERSION
    assert uuid.UUID(req["body"]["install_id"]).version == 4
    assert req["headers"]["User-Agent"] == "Tactwell"
    clock[0] += 24 * 3600
    assert await c.ping()
    assert len(site.got) == 2 and site.got[1]["body"] == req["body"]  # same install, next day


async def test_already_counted_today_is_fine_and_a_failure_is_tried_again(tmp_path: Path, site: Site) -> None:
    c = counter(tmp_path, site)
    site.status = 500
    assert not await c.ping() and c.last_day() is None
    site.status = 409  # the row for today is already there
    assert await c.ping() and c.last_day() is not None


@pytest.mark.parametrize("why", ["switch", "env", "dnt", "first-run", "offline", "no-site"])
async def test_nothing_is_sent_when_off(tmp_path: Path, site: Site, monkeypatch: pytest.MonkeyPatch, why: str) -> None:
    db = Db(**{feedback.TOLD_KEY: "1"})
    kw: dict[str, Any] = {}
    if why == "switch":
        db.values[feedback.COUNT_KEY] = "off"
    elif why == "env":
        monkeypatch.setenv("TACTWELL_NO_INSTALL_COUNT", "1")
    elif why == "dnt":
        monkeypatch.setenv("DO_NOT_TRACK", "1")
    elif why == "first-run":
        del db.values[feedback.TOLD_KEY]
    elif why == "offline":
        kw["offline_fn"] = lambda: True
    c = counter(tmp_path, site, db, **kw)
    if why == "no-site":
        c.conf = lambda: None
    assert not await c.ping()
    assert site.got == [] and not c.id_file.exists()
    if why != "offline":
        assert c.status()["blocked"]


async def test_turning_it_off_forgets_the_install(tmp_path: Path, site: Site) -> None:
    db = Db(**{feedback.TOLD_KEY: "1"})
    c = counter(tmp_path, site, db)
    assert await c.ping()
    first = c.id_file.read_text().strip()
    c.set_on(False)
    assert db.values[feedback.COUNT_KEY] == "off" and not c.id_file.exists() and c.last_day() is None
    c.set_on(True)
    assert await c.ping()
    assert site.got[1]["body"]["install_id"] != first


def test_the_id_is_not_taken_from_anything_on_the_pc(tmp_path: Path) -> None:
    a = feedback.InstallCount(Db(), tmp_path / "a", conf=lambda: None)
    b = feedback.InstallCount(Db(), tmp_path / "b", conf=lambda: None)
    assert a.install_id() != b.install_id()  # same PC, same user: two different ids
    assert a.install_id() == a.install_id()
    (tmp_path / "a" / "install-id").write_text("garbage", encoding="ascii")
    assert uuid.UUID(a.install_id())  # a broken file is replaced, not sent


# ---------------------------------------------------------------------------------------------- API
@pytest.fixture
async def client(settings, clock, site, monkeypatch):  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    monkeypatch.setattr(feedback, "site", lambda path=None: site.conf)
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    web_client = TestClient(TestServer(create_app(basil)))
    await web_client.start_server()
    web_client.basil = basil  # type: ignore[attr-defined]
    yield web_client
    await web_client.close()
    await basil.stop()


async def test_api_sends_feedback_and_saves_the_switch(client, site: Site) -> None:  # type: ignore[no-untyped-def]
    st = await (await client.get("/api/feedback")).json()
    assert st["available"] and st["install_count"]["on"] and st["install_count"]["sends"]["version"] == VERSION
    assert (await client.post("/api/feedback", json={"message": "works great"})).status == 200
    assert site.got[-1]["body"]["message"].startswith("works great")
    bad = await client.post("/api/feedback", json={"message": ""})
    assert bad.status == 400 and "Write something" in (await bad.json())["error"]
    assert (await client.post("/api/feedback", json={"message": 5})).status == 400
    st = await (await client.post("/api/feedback", json={"install_count": False})).json()
    assert st["install_count"]["on"] is False and client.basil.db.get_setting(feedback.COUNT_KEY) == "off"
    assert (await client.post("/api/feedback", json={"install_count": "no"})).status == 400
    assert len(site.got) == 1  # the switch itself sends nothing


async def test_api_without_a_site_points_at_github(client, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(feedback, "site", lambda path=None: None)
    assert (await (await client.get("/api/feedback")).json())["available"] is False
    r = await client.post("/api/feedback", json={"message": "hi"})
    assert r.status == 409 and feedback.ISSUES_URL in (await r.json())["error"]


def test_disclosed_in_readme_privacy_and_notes() -> None:
    root = Path(__file__).resolve().parent.parent
    for doc in ("README.md", "docs/PRIVACY.md", "CHANGELOG.md"):
        text = (root / doc).read_text(encoding="utf-8")
        assert "install count" in text.lower() and "TACTWELL_NO_INSTALL_COUNT" in text, doc
    assert "Apart from those two" in (root / "README.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------------------------- the build
def _build_release() -> Any:
    import importlib.util

    path = Path(feedback.__file__).resolve().parents[1] / "scripts" / "build_release.py"
    spec = importlib.util.spec_from_file_location("build_release", path)
    br = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(br)  # type: ignore[union-attr]
    return br


def test_the_build_writes_the_site_where_the_app_reads_it(tmp_path: Path) -> None:
    br = _build_release()
    assert feedback.SITE_FILE == Path(feedback.__file__).resolve().parent / "site.json"
    text = (Path(feedback.__file__).resolve().parents[1] / "scripts" / "build_release.py").read_text(encoding="utf-8")
    assert 'os.path.join(root, APP_MODULE, "site.json")' in text and br.APP_MODULE == "basil"
    assert "basil/site.json" in (Path(feedback.__file__).resolve().parents[1] / ".gitignore").read_text(encoding="utf-8")
    good = tmp_path / "site.json"
    good.write_text('{"url": "https://backend.example/", "key": "sb_publishable_abc"}', encoding="utf-8")
    assert br.read_site(str(good)) == {"url": "https://backend.example", "key": "sb_publishable_abc"}
    for bad in ('{"url": "http://backend.example", "key": "k"}', '{"url": "https://backend.example"}', "nope",
                '{"url": "https://backend.example", "key": "sb_secret_abc"}'):
        good.write_text(bad, encoding="utf-8")
        with pytest.raises(br.BuildError):
            br.read_site(str(good))


# ---------------------------------------------------------------------------------------------- an update from 0.1.4
async def test_an_updated_install_isnt_counted_until_it_has_seen_the_note(tmp_path: Path, site: Site) -> None:
    """A 0.1.4 install answered its first-run screen before that screen mentioned the count, and updates install
    themselves. The count waits for the note (the 0.1.5 first-run screen, or the one-time note after an update)."""
    db = Db(**{"assistant.asked": "1"})  # first run answered in 0.1.4: no note about the count was on it
    c = counter(tmp_path, site, db)
    assert not await c.ping() and site.got == [] and not c.id_file.exists()
    assert c.status()["blocked"] and c.status()["told"] is False
    c.mark_told()
    assert c.status()["told"] is True and await c.ping() and len(site.got) == 1


async def test_api_marks_the_note_seen_and_can_turn_it_off_at_once(client, site: Site) -> None:  # type: ignore[no-untyped-def]
    st = (await (await client.get("/api/feedback")).json())["install_count"]
    assert st["told"] is False and st["blocked"]
    st = (await (await client.post("/api/feedback", json={"install_count_told": True})).json())["install_count"]
    assert st["told"] is True and st["on"] is True
    st = (await (await client.post("/api/feedback", json={"install_count_told": True, "install_count": False})).json())
    assert st["install_count"]["told"] is True and st["install_count"]["on"] is False
    assert (await client.post("/api/feedback", json={"install_count_told": "yes"})).status == 400
    assert site.got == []  # none of this sends anything


async def test_the_welcome_cards_answer_marks_the_count_seen_and_a_plain_name_change_doesnt(client) -> None:  # type: ignore[no-untyped-def]
    async def told() -> bool:
        return (await (await client.get("/api/feedback")).json())["install_count"]["told"]
    assert (await client.post("/api/assistant", json={"name": "Maple"})).status == 200
    assert await told() is False
    assert (await client.post("/api/assistant", json={"skip": True, "install_count_told": True})).status == 200
    assert await told() is True


def test_the_first_run_screen_and_the_update_note_both_mark_it_seen() -> None:
    card = (Path(__file__).resolve().parent.parent / "hud" / "src" / "components" / "AssistantCard.tsx").read_text(
        encoding="utf-8")
    assert "firstRun ? { ...body, install_count_told: true } : body" in card  # in the answer itself, or a reload loses it
    assert card.count("install_count_told: true") >= 2  # first run answered, and the one-time note after an update
    assert "function CountNote" in card
