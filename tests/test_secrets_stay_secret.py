"""AUDIT: the API token, Anthropic key, Garmin password and OAuth tokens never reach logs, API bodies or errors."""
from __future__ import annotations

import logging
from typing import Any

import pytest

from basil import redact as R

TOKEN = "zz-test-token-6f1c2a9b8e"
GARMIN = "hunter2-garmin-pass"
KEY = "sk-ant-api03-" + "zzTESTkeyAAAABBBBCCCC"  # in two parts: no whole key in the source


@pytest.fixture(autouse=True)
def _known_secrets() -> Any:
    saved = set(R._known)
    R.remember([TOKEN, GARMIN])
    yield
    R._known.clear()
    R._known.update(saved)


def test_redact_known_values_and_secret_shapes() -> None:
    assert TOKEN not in R.redact(f"GET /ws?token={TOKEN} 101")
    assert R.redact("GET /api/state?token=abc123xyz&tab=Today") == "GET /api/state?token=[redacted]&tab=Today"
    assert R.redact(f"login failed for owner with {GARMIN}") == "login failed for owner with [redacted]"
    assert R.redact(f"auth: Bearer {KEY}") == "auth: Bearer [redacted]"
    assert KEY not in R.redact(f"bad key {KEY} rejected")
    assert R.redact('{"refresh_token": "1//0gAbCdEf", "scope": "x"}') == '{"refresh_token": "[redacted]", "scope": "x"}'
    assert R.redact("https://x/cb?code=4/0AbC&state=1") == "https://x/cb?code=[redacted]&state=1"
    assert R.redact("nothing secret here, token count 12") == "nothing secret here, token count 12"
    R.remember(["short", ""])  # too short to be a secret: never blanks ordinary words
    assert R.redact("a short note") == "a short note"


def test_log_filter_scrubs_messages_args_and_tracebacks(caplog) -> None:  # type: ignore[no-untyped-def]
    logger = logging.getLogger("zz-test-secrets")
    caplog.set_level(logging.INFO, logger="zz-test-secrets")
    for h in logging.getLogger().handlers:
        h.addFilter(R.SecretFilter())
    caplog.handler.addFilter(R.SecretFilter())
    logger.info('%s "GET /ws?token=%s HTTP/1.1" 101', "100.64.0.9", TOKEN)
    try:
        raise RuntimeError(f"garmin said no to {GARMIN}")
    except RuntimeError:
        logger.exception("sync failed")
    text = caplog.text
    assert TOKEN not in text and GARMIN not in text
    assert "token=[redacted]" in text and "garmin said no to [redacted]" in text


def test_install_is_idempotent_and_reads_settings() -> None:
    class S:
        api_token = "zz-test-another-token-77"
        garmin_password = ""

    logger = logging.getLogger("zz-test-install")
    logger.addHandler(logging.NullHandler())
    R.install(S(), logger)
    R.install(S(), logger)
    assert sum(isinstance(f, R.SecretFilter) for f in logger.handlers[0].filters) == 1
    assert R.redact("x zz-test-another-token-77 y") == "x [redacted] y"


async def test_api_never_returns_a_secret(settings, clock, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    settings.api_token = TOKEN
    settings.garmin_password = GARMIN
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    remote = {"X-Forwarded-For": "100.64.0.9", "X-Basil-Token": TOKEN}  # the phone, signed in
    try:
        for path in ("/api/state", "/api/setup", "/api/systems", "/api/servicemap", "/api/vitals", "/api/errors",
                     "/api/selfcheck", "/api/brain/local", "/api/persona", "/api/push/key", "/api/tools", "/api/mcp",
                     "/api/rooms", "/api/overnight", "/api/roadmap"):
            r = await client.get(path, headers=remote)
            body = await r.text()
            assert TOKEN not in body and GARMIN not in body, path
        # the phone card's status only answers on the PC itself, and even there it never carries the token or a link
        # with it: no QR code of the master token exists
        assert (await client.get("/api/phone", headers=remote)).status == 403
        assert (await client.get("/api/phone/qr.svg", headers=remote)).status == 404
        monkeypatch.setattr("basil.phone.find_tailscale", lambda: None)
        local = await client.get("/api/phone", headers={"Host": "127.0.0.1:8765"})
        assert local.status == 200 and TOKEN not in await local.text()
        assert sorted(await local.json()) == ["tailscale", "token_set"]

        # a crash whose message happens to contain a secret doesn't echo it back
        def boom(*a: Any, **k: Any) -> Any:
            raise RuntimeError(f"upstream rejected token {TOKEN}")

        basil.people.list = boom  # type: ignore[method-assign]
        r = await client.get("/api/people", headers=remote)
        assert r.status == 500 and TOKEN not in await r.text()
    finally:
        await client.close()
        await basil.stop()
