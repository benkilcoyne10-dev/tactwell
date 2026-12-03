"""Security headers on every response: CSP (scripts from Basil only), no Referer, nosniff, no framing, and a
tight Permissions-Policy. Also checks the built HUD loads nothing the CSP would block."""
from __future__ import annotations

import re
from pathlib import Path

from aiohttp.test_utils import TestClient, TestServer

from basil.server import CSP, SECURITY_HEADERS

HUD = Path(__file__).resolve().parents[1] / "hud"


async def test_every_response_carries_them(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from basil.server import create_app

    app = BasilApp(settings, client=fake_client, background=False)
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    try:
        for method, path in (("GET", "/"), ("GET", "/api/ping"), ("GET", "/api/state"), ("GET", "/media/nope.wav"),
                             ("POST", "/api/push/act/nope")):
            resp = await client.request(method, path, headers={"Host": "127.0.0.1:8765"})
            for name, value in SECURITY_HEADERS.items():
                if name != "Content-Security-Policy":
                    assert resp.headers.get(name) == value, (path, name)
            assert resp.headers["Content-Security-Policy"] == CSP.replace(
                "connect-src 'self'", "connect-src 'self' ws://127.0.0.1:8765 wss://127.0.0.1:8765")
        # a hostile Host header can't inject a directive
        resp = await client.get("/", headers={"Host": "x; script-src *"})
        assert resp.headers["Content-Security-Policy"] == CSP
        tail = await client.get("/", headers={"Host": "pc.tail1.ts.net"})
        assert "wss://pc.tail1.ts.net" in tail.headers["Content-Security-Policy"]
    finally:
        await client.close()
        app.db.close()


def test_the_policy_is_tight() -> None:
    rules = dict(part.split(" ", 1) for part in CSP.split("; "))
    assert rules["script-src"] == "'self'"  # no inline script, no eval, no CDN
    assert rules["frame-ancestors"] == "'none'" and rules["object-src"] == "'none'" and rules["base-uri"] == "'none'"
    assert "unsafe-eval" not in CSP and "*" not in CSP
    assert SECURITY_HEADERS["Referrer-Policy"] == "no-referrer"
    assert "microphone=(self)" in SECURITY_HEADERS["Permissions-Policy"]
    assert "payment=()" in SECURITY_HEADERS["Permissions-Policy"]


def test_the_built_hud_needs_nothing_the_policy_blocks() -> None:
    html = (HUD / "index.html").read_text(encoding="utf-8")
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>\s*\S", html), "an inline script would be blocked by the CSP"
    hosts = set(re.findall(r"https://([a-z0-9.-]+)", html))
    assert hosts <= {"fonts.googleapis.com", "fonts.gstatic.com"}, hosts
    src = "\n".join(p.read_text(encoding="utf-8") for p in (HUD / "src").rglob("*.ts*"))
    assert "eval(" not in src and "new Function(" not in src and "<iframe" not in src
