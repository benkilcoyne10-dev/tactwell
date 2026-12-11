"""Risk tests for 0.1.5's in-app feedback and install count, on top of test_feedback_and_install_count.py.

These pin the edges where a quiet mistake would either send something it shouldn't, or send nothing while looking
fine: the site's own table limits (tactwell repo, migrations/*_feedback.sql and *_install_pings.sql), redirects,
two pings at once, odd environment values, a broken state file, and the offline switch as the server wires it.
Nothing here reaches the internet: the site is a local stand-in.
"""
from __future__ import annotations

import asyncio
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from basil import feedback
from basil.release import VERSION
from tests.test_feedback_and_install_count import Db, Site, client, counter, site  # noqa: F401 - fixtures

ROOT = Path(__file__).resolve().parent.parent

# The site's tables, as created in the tactwell repo's migrations (Dec 7-8 2026). If those change, change these.
SITE_MESSAGE_MAX = 2000  # feedback.message: char_length(message) <= 2000
SITE_EMAIL_MAX = 254  # feedback.email: char_length(email) <= 254 and email like '%_@_%.__%'
SITE_EMAIL_LIKE = re.compile(r".+@.+\..{2,}", re.S)  # that LIKE pattern, as a regex
SITE_VERSION = re.compile(r"[0-9]+(\.[0-9]+){1,3}")  # install_pings.version: <= 16 chars and ^[0-9]+(\.[0-9]+){1,3}$


# ---------------------------------------------------------------------------------------------- the site's limits
def test_this_version_is_one_the_install_count_table_takes() -> None:
    # A version like "0.1.5-beta.1" would make every ping fail the table's check, and the count would quietly stop.
    assert len(VERSION) <= 16 and SITE_VERSION.fullmatch(VERSION), VERSION


def test_the_longest_message_the_app_allows_fits_the_site() -> None:
    assert feedback.MESSAGE_MAX <= SITE_MESSAGE_MAX and feedback.EMAIL_MAX <= SITE_EMAIL_MAX
    hud = (ROOT / "hud" / "src" / "components" / "SettingsPanel.tsx").read_text(encoding="utf-8")
    box = re.search(r'<textarea\b.*?maxLength=\{(\d+)\}.*?aria-label="Your feedback"', hud, re.S)
    assert box, "the feedback box should have a maxLength"
    longest = int(box.group(1))
    row = feedback.feedback_row("x" * longest)  # what the HUD lets through must be sendable
    assert len(row["message"]) <= SITE_MESSAGE_MAX
    # the Python limit is exact: the longest message it takes fits, one more is refused in words
    room = SITE_MESSAGE_MAX - len(f"\n\nSent from {feedback.NAME} {VERSION} in the app")
    assert len(feedback.feedback_row("y" * room)["message"]) == SITE_MESSAGE_MAX
    with pytest.raises(feedback.FeedbackError, match="too long"):
        feedback.feedback_row("y" * (room + 1))
    # characters, not bytes, as Postgres's char_length counts them
    assert len(feedback.feedback_row("\N{GRINNING FACE}" * room)["message"]) == SITE_MESSAGE_MAX


@pytest.mark.parametrize("email", ["a@b.co", "first.last+tag@sub.example.org", "x@y.z.io", "a@.b.cc",
                                   "a@b.c", "a@b", "@b.cc", "a@b.cc ", "a b@c.dd", "a@@b.cc", "é@ü.de",
                                   "a@b." + "c" * 250])
def test_an_email_the_app_takes_the_site_takes_too(email: str) -> None:
    try:
        row = feedback.feedback_row("hi", email)
    except feedback.FeedbackError:
        return  # refused in the app, in words, before anything is sent
    sent = row["email"]
    assert len(sent) <= SITE_EMAIL_MAX and SITE_EMAIL_LIKE.fullmatch(sent), sent


@pytest.mark.parametrize("message", ["   ", "\n\t\n", None])
async def test_a_blank_message_is_refused_even_with_an_email(site: Site, message: Any) -> None:  # noqa: F811
    with pytest.raises(feedback.FeedbackError, match="Write something"):
        await feedback.send_feedback(message, "me@example.com", conf=site.conf)  # type: ignore[attr-defined]
    assert site.got == []


# ---------------------------------------------------------------------------------------------- where it may go
@pytest.fixture
async def elsewhere():  # type: ignore[no-untyped-def]
    """A second server that a redirect points at. It must never hear anything."""
    got: list[str] = []

    async def take(request: web.Request) -> web.Response:
        got.append(await request.text())
        return web.Response(status=201)

    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", take)
    server = TestServer(app)
    await server.start_server()
    yield SimpleNamespace(got=got, url=f"http://127.0.0.1:{server.port}/rest/feedback")
    await server.close()


async def test_a_redirect_never_carries_feedback_or_the_ping_elsewhere(tmp_path: Path, elsewhere: Any) -> None:
    async def bounce(request: web.Request) -> web.Response:
        raise web.HTTPTemporaryRedirect(elsewhere.url)  # 307 keeps the method and body if followed

    app = web.Application()
    app.router.add_post("/rest/{table}", bounce)
    server = TestServer(app)
    await server.start_server()
    try:
        conf = {"url": f"http://127.0.0.1:{server.port}", "key": "k"}
        with pytest.raises(feedback.FeedbackError, match="HTTP 307"):
            await feedback.send_feedback("secret plans", conf=conf)
        c = feedback.InstallCount(Db(**{feedback.TOLD_KEY: "1"}), tmp_path / "data", conf=lambda: conf)
        assert not await c.ping() and c.last_day() is None  # not counted as sent, tried again later
    finally:
        await server.close()
    assert elsewhere.got == []


def test_a_half_set_environment_does_not_point_somewhere_new(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    file = tmp_path / "site.json"
    file.write_text('﻿{"url": "https://file.example", "key": "fk"}', encoding="utf-8")  # Notepad's BOM is fine
    monkeypatch.delenv(feedback.KEY_ENV, raising=False)
    monkeypatch.setenv(feedback.URL_ENV, "https://env.example")
    assert feedback.site(file) == {"url": "https://file.example", "key": "fk"}  # a URL alone is not enough
    assert feedback.site(tmp_path / "missing.json") is None
    monkeypatch.setenv(feedback.KEY_ENV, "ek")
    for url in ("http://env.example", "https://env.example/#x", "ftp://env.example", "https://"):
        monkeypatch.setenv(feedback.URL_ENV, url)
        assert feedback.site(tmp_path / "missing.json") is None, url


# ---------------------------------------------------------------------------------------------- the off switches
@pytest.mark.parametrize("value,counts", [("0", True), ("false", True), ("No", True), ("off", True), ("", True),
                                          ("1", False), ("true", False), ("yes", False), ("anything", False)])
async def test_do_not_track_values(tmp_path: Path, site: Site, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
                                   value: str, counts: bool) -> None:
    for env in feedback.OFF_ENVS:
        monkeypatch.setenv(env, value)
        c = counter(tmp_path / env, site)
        assert await c.ping() is counts, (env, value)
        assert c.id_file.exists() is counts  # off: not even the id is made
    assert len(site.got) == (len(feedback.OFF_ENVS) if counts else 0)


async def test_two_pings_at_once_send_one(tmp_path: Path, site: Site) -> None:  # noqa: F811
    c = counter(tmp_path, site)
    results = await asyncio.gather(*(c.ping() for _ in range(5)))
    assert len(site.got) == 1 and results.count(True) >= 1
    assert await c.ping() and len(site.got) == 1  # and the day is now marked sent


@pytest.mark.parametrize("state", ["garbage", "[]", '{"day": 5}', "{}", ""])
async def test_a_broken_state_file_counts_again_rather_than_stopping(tmp_path: Path, site: Site,  # noqa: F811
                                                                     state: str) -> None:
    c = counter(tmp_path, site)
    c.data_dir.mkdir(parents=True)
    c.state_file.write_text(state, encoding="utf-8")
    assert await c.ping() and len(site.got) == 1 and c.last_day() is not None


async def test_the_ping_and_feedback_never_carry_each_other(tmp_path: Path, site: Site) -> None:  # noqa: F811
    c = counter(tmp_path, site)
    assert await c.ping()
    install_id = c.id_file.read_text().strip()
    await feedback.send_feedback("hello", "me@example.com", conf=site.conf)  # type: ignore[attr-defined]
    ping, note = site.got
    assert "me@example.com" not in str(ping["body"]) and "hello" not in str(ping["body"])
    assert install_id not in str(note["body"]) and install_id not in str(note["headers"])


# ---------------------------------------------------------------------------------------------- as the server wires it
@pytest.fixture
def made(monkeypatch: pytest.MonkeyPatch) -> list[feedback.InstallCount]:
    """The InstallCount create_app makes, so a test can drive it with the app's own offline switch."""
    got: list[feedback.InstallCount] = []

    class Recorded(feedback.InstallCount):
        def __init__(self, *a: Any, **kw: Any) -> None:
            super().__init__(*a, **kw)
            got.append(self)

    monkeypatch.setattr(feedback, "InstallCount", Recorded)
    return got


async def test_offline_in_the_app_sends_nothing(made: list[feedback.InstallCount], client, site: Site) -> None:  # noqa: F811
    [c] = made
    c.conf = lambda: site.conf  # type: ignore[attr-defined]
    client.basil.db.set_setting(feedback.TOLD_KEY, "1")
    saved = getattr(client.basil, "netwatch", None)
    try:
        client.basil.netwatch = SimpleNamespace(online=False)
        assert not await c.ping() and site.got == [] and not c.id_file.exists()
        client.basil.netwatch = SimpleNamespace(online=None)  # not checked yet: not offline
        assert await c.ping() and len(site.got) == 1
    finally:
        client.basil.netwatch = saved


async def test_api_off_deletes_the_id_on_disk(made: list[feedback.InstallCount], client, site: Site) -> None:  # noqa: F811
    [c] = made
    c.conf = lambda: site.conf  # type: ignore[attr-defined]
    client.basil.db.set_setting(feedback.TOLD_KEY, "1")
    assert await c.ping() and c.id_file.exists() and c.state_file.exists()
    r = await client.post("/api/feedback", json={"install_count": False})
    assert r.status == 200 and not c.id_file.exists() and not c.state_file.exists()
    assert not await c.ping() and len(site.got) == 1
