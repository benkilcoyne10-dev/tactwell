"""The three security items left open after 0.1.3, each tested on the path that was still open.

1 tokenless proxy: with no BASIL_API_TOKEN, a proxy on this PC that says so in a header other than the four checked,
  nginx's default proxy_pass (HTTP/1.0, Host rewritten, no headers added), or any caller not on this PC, got the API.
2 shared lockout: everyone behind one Docker or proxy address shares one lockout, so one device's wrong tokens
  locked the right token out too.
3 quick model switches: two A->B->A switches on Systems while a chat turn checked the local model made the turn
  give up on Local and pay Claude (fallback on).
No network, no real proxy, no key.
"""
from __future__ import annotations

import asyncio
from typing import Any
from unittest import mock

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer, make_mocked_request

from basil.brain.local_engine import LocalEngine
from basil.skills.registry import ToolRegistry
from tests.conftest import FakeAnthropic, text_message
from tests.test_local_engine import make_brain
from tests.test_release_1_2_risks import _SwitchingServer

STRONG = "Xq3v_9KpLw2Rz8TfB1nYc7HdM4sGj6Ue0aVo5iQkEtZ"  # made up, the shape secrets.token_urlsafe(32) makes
HERE = {"Host": "127.0.0.1:8765"}


async def _client(settings: Any, fake_client: Any, token: str) -> tuple[Any, TestClient]:
    from basil.app import BasilApp
    from basil.server import create_app

    settings.api_token = token
    app = BasilApp(settings, client=fake_client, background=False)
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    return app, client


def _from(remote: str, headers: dict[str, str] | None = None, method: str = "GET", path: str = "/api/state") -> Any:
    transport = mock.Mock()
    transport.get_extra_info.side_effect = lambda name, default=None: (remote, 50123) if name == "peername" \
        else default
    return make_mocked_request(method, path, headers={**HERE, **(headers or {})}, transport=transport)


# ---------------------------------------------------------------- 1. tokenless: every sign of a proxy is refused
# what common proxies and tunnels add (nginx with the usual lines, Caddy, Traefik, IIS ARR, Cloudflare Tunnel,
# ngrok, VS Code port forwarding), besides the four 0.1.3 already read
PROXY_MARKS = [{"X-Forwarded-Proto": "https"}, {"X-Forwarded-Port": "443"}, {"X-Forwarded-Server": "box"},
               {"X-Forwarded-Prefix": "/basil"}, {"Via": "1.1 caddy"}, {"X-Original-URL": "/api/state"},
               {"X-Original-Host": "basil.example"}, {"X-Host": "basil.example"}, {"CF-Connecting-IP": "203.0.113.9"},
               {"CF-Ray": "8c1f-ORD"}, {"True-Client-IP": "203.0.113.9"}, {"X-Client-IP": "203.0.113.9"},
               {"X-Cluster-Client-IP": "203.0.113.9"}, {"Fastly-Client-IP": "203.0.113.9"},
               {"X-ARR-LOG-ID": "a1b2"}, {"X-ARR-SSL": "2048|256"}, {"X-Envoy-External-Address": "203.0.113.9"},
               {"X-Forwarded-For": "100.64.0.2"}]  # the 0.1.2 case, kept as the control


@pytest.mark.parametrize("mark", PROXY_MARKS, ids=[next(iter(m)) for m in PROXY_MARKS])
async def test_without_a_token_a_request_any_proxy_marked_gets_nothing(settings, fake_client, mark) -> None:
    app, client = await _client(settings, fake_client, "")
    try:
        assert (await client.get("/api/state", headers=HERE)).status == 200  # the HUD on this PC
        assert (await client.get("/api/state", headers={**HERE, **mark})).status == 403
        assert (await client.post("/api/chat", json={"text": "hi"}, headers={**HERE, **mark})).status == 403
        with pytest.raises(aiohttp.WSServerHandshakeError):
            await client.ws_connect("/ws", headers={**HERE, **mark})
    finally:
        await client.close()
        app.db.close()


@pytest.mark.parametrize("mark", PROXY_MARKS[:-1], ids=[next(iter(m)) for m in PROXY_MARKS[:-1]])
async def test_with_a_token_a_proxied_request_is_never_this_pc(settings, fake_client, mark) -> None:
    """The same marks decide "this PC" when a token is set: a proxied request with no token is a stranger."""
    app, client = await _client(settings, fake_client, STRONG)
    try:
        assert (await client.get("/api/state", headers=HERE)).status == 200
        assert (await client.get("/api/state", headers={**HERE, **mark})).status == 401
    finally:
        await client.close()
        app.db.close()


async def _raw(client: TestClient, request: bytes) -> bytes:
    reader, writer = await asyncio.open_connection(client.server.host, client.server.port)
    try:
        writer.write(request)
        await writer.drain()
        return await asyncio.wait_for(reader.readline(), 5)
    finally:
        writer.close()


async def test_without_a_token_nginx_default_proxy_pass_gets_nothing(settings, fake_client) -> None:
    """``proxy_pass http://127.0.0.1:8765;`` and nothing else: nginx rewrites Host to 127.0.0.1, adds no header,
    and speaks HTTP/1.0, which no browser has sent in twenty years. A browser on this PC still gets in."""
    app, client = await _client(settings, fake_client, "")
    try:
        nginx = b"GET /api/state HTTP/1.0\r\nHost: 127.0.0.1:8765\r\nConnection: close\r\n\r\n"
        assert b" 403 " in await _raw(client, nginx)
        browser = b"GET /api/state HTTP/1.1\r\nHost: 127.0.0.1:8765\r\nConnection: close\r\n\r\n"
        assert b" 200 " in await _raw(client, browser)
    finally:
        await client.close()
        app.db.close()


@pytest.mark.parametrize("remote", ["192.168.1.40", "172.17.0.1", "100.64.0.2", "fe80::1"])
def test_without_a_token_a_caller_not_on_this_pc_is_refused(remote) -> None:
    """Tokenless Tactwell only listens on this PC, so a caller from anywhere else means it was started some other
    way (a container, a host set by hand): refuse rather than trust a Host header the caller wrote."""
    from basil.server import tokenless_refusal

    assert tokenless_refusal(_from(remote)) is not None
    assert tokenless_refusal(_from("127.0.0.1")) is None and tokenless_refusal(_from("::1")) is None


# ---------------------------------------------------------------- 2. one Docker/proxy address, one lockout
SHARED = {"Host": "basil.example"}  # through a proxy that doesn't say who is behind it: every device looks the same


async def test_a_lockout_on_a_shared_address_never_stops_the_right_token(settings, fake_client, monkeypatch) -> None:
    """Behind Docker's published port, or a proxy that adds no X-Forwarded-For, every device has one address. One
    device's ten wrong tokens locked the others out for 15 minutes, right token and all. With a token too long to
    guess, the right token and a device's own key get in; wrong ones still wait, and Garlic still counts them."""
    monkeypatch.setenv("BASIL_BEHIND_PROXY", "1")
    app, client = await _client(settings, fake_client, STRONG)
    try:
        key = app.device_keys.mint("Phone")["key"]
        for _ in range(10):
            assert (await client.get("/api/state", headers={**SHARED, "X-Basil-Token": "guess"})).status == 401
        assert len(app.knocks.lockouts_since(0)) == 1
        assert (await client.get("/api/state", headers={**SHARED, "X-Basil-Token": "guess"})).status == 429
        assert (await client.get("/api/state", headers=SHARED)).status == 429
        assert (await client.get("/api/state", headers={**SHARED, "X-Basil-Token": STRONG})).status == 200
        assert (await client.get("/api/state", headers={**SHARED, "X-Basil-Token": key})).status == 200
        assert (await client.get("/api/state", headers={**SHARED, "X-Basil-Token": STRONG[:-1] + "x"})).status == 429
    finally:
        await client.close()
        app.db.close()


async def test_a_short_token_keeps_the_full_lockout(settings, fake_client, monkeypatch) -> None:
    """A token short enough to guess keeps the old rule: during a lockout even the right one waits."""
    monkeypatch.setenv("BASIL_BEHIND_PROXY", "1")
    app, client = await _client(settings, fake_client, "basil-pass-1")
    try:
        for _ in range(10):
            await client.get("/api/state", headers={**SHARED, "X-Basil-Token": "guess"})
        assert (await client.get("/api/state", headers={**SHARED, "X-Basil-Token": "basil-pass-1"})).status == 429
    finally:
        await client.close()
        app.db.close()


def test_in_docker_a_made_up_forwarded_address_never_makes_a_fresh_lockout_source(monkeypatch) -> None:
    """In Docker (Docker Desktop above all) every caller, a phone on the LAN included, can arrive from the network's
    gateway. Trusting the gateway's X-Forwarded-For let any of them name a new address per guess and never be locked
    out, so with a short token guessing had no limit. Requests from the gateway share one source; devices with the
    right long token, or their own key, still get through a lockout (_through_lockout)."""
    from basil import server

    # as inside a container whose gateway is 172.18.0.1 (raising=False: the fix needs no such lookup at all)
    monkeypatch.setattr(server, "_container_gateways", lambda: frozenset({"172.18.0.1"}), raising=False)
    one = server.knock_source(_from("172.18.0.1"))
    for fake in ("100.64.0.7", "100.64.0.8", "1.2.3.4, 9.9.9.9"):
        assert server.knock_source(_from("172.18.0.1", {"X-Forwarded-For": fake})) == one
    # any other address is the device itself, whatever it writes in the header
    lan = server.knock_source(_from("192.168.1.40"))
    assert server.knock_source(_from("192.168.1.40", {"X-Forwarded-For": "100.64.0.7"})) == lan


# ---------------------------------------------------------------- 3. quick model switches never pay Claude
# Each plan is when the user's switches land: during the turn's size lookup ("show") or its inventory ("inv").
# Four switches (A->B->A twice) were enough.
QUICK = [("show", "inv", "inv", "inv"), ("show", "inv", "show", "inv"), ("inv",) * 5,
         ("show", "show", "inv", "show", "inv"), ("inv", "show", "inv", "show", "inv")]


@pytest.mark.parametrize("plan", QUICK, ids=["-".join(p) for p in QUICK])
async def test_quick_model_switches_mid_turn_never_pay_claude(settings, bus, plan) -> None:
    claude = FakeAnthropic(script=[text_message("Claude must not run.")], create_replies=[text_message("nor this")])
    async with _SwitchingServer({"model-a": 100_000, "model-b": 100_000}) as fake:
        local = LocalEngine(bus, ToolRegistry(), fake.url, "model-a", lambda: "S")
        local.use("model-a")  # picked on Systems earlier: every turn checks readiness again
        picks = ["model-b", "model-a"] * 3
        fake.plan = [(kind, (lambda m=m: local.use(m))) for kind, m in zip(plan, picks)]
        brain = make_brain(settings, bus, claude, local, "local")
        brain.claude_fallback_fn = lambda: True
        reply = await brain.ask("hi", session="s", source="chat")
        assert reply.engine == "local"
        assert len(fake.requests) == 1 and fake.requests[0]["model"] in ("model-a", "model-b")
    assert claude.stream_calls == [] and claude.create_calls == []


async def test_a_model_that_is_really_gone_still_falls_back(settings, bus) -> None:
    """The fix must not hide a real outage: the model the user switched to isn't installed, fallback is on, so
    Claude answers (that's what the user allowed)."""
    claude = FakeAnthropic(script=[text_message("Claude here.")])
    async with _SwitchingServer({"model-a": 100_000, "model-b": 100_000}) as fake:
        local = LocalEngine(bus, ToolRegistry(), fake.url, "model-a", lambda: "S")
        local.use("model-a")
        fake.listed = ["model-a"]
        fake.plan = [(k, (lambda m=m: local.use(m))) for k, m in
                     zip(("show", "inv", "inv", "inv"), ["model-b", "model-a", "model-b", "model-c"])]
        brain = make_brain(settings, bus, claude, local, "local")
        brain.claude_fallback_fn = lambda: True
        reply = await brain.ask("hi", session="s", source="chat")
        # 0.2.0 pins the turn's model when it starts: model-a, installed and checked, answers the turn under way
        assert reply.engine == "local" and [r["model"] for r in fake.requests] == ["model-a"]
        assert local.model not in fake.listed  # the last pick is not installed
        again = await brain.ask("again", session="s", source="chat")
    assert again.engine != "local" and [r["model"] for r in fake.requests] == ["model-a"]  # nothing sent to it


class _CompactSwitchingServer(_SwitchingServer):
    """model-b is a 4k Qwen3 (the compact tier); model-a is a big model."""

    async def show(self, request: web.Request) -> web.Response:
        self._maybe("show")
        model = (await request.json())["model"]
        return web.json_response({"parameters": f"num_ctx {self.sizes[model]}",
                                  "details": {"family": "qwen3" if model == "model-b" else "llama"}})


async def test_a_turn_pinned_mid_switch_uses_the_pinned_models_own_tier(settings, bus) -> None:
    """With the voice fixes' compact tier: a turn runs the tier and size of the model it pinned, never those of a
    model it looked at during the switches (0.2.0 pins the model a turn starts with: here model-a, full)."""
    claude = FakeAnthropic(script=[text_message("Claude must not run.")], create_replies=[text_message("nor this")])
    async with _CompactSwitchingServer({"model-a": 100_000, "model-b": 4096}) as fake:
        local = LocalEngine(bus, ToolRegistry(), fake.url, "model-a", lambda: "S")
        local.use("model-a")
        picks = ["model-b", "model-a", "model-b", "model-a", "model-b"]
        fake.plan = [(kind, (lambda m=m: local.use(m))) for kind, m in zip(("inv",) * 5, picks)]
        brain = make_brain(settings, bus, claude, local, "local")
        brain.claude_fallback_fn = lambda: True
        reply = await brain.ask("hi", session="s", source="chat")
        assert reply.engine == "local" and [r["model"] for r in fake.requests] == ["model-a"]
        assert fake.requests[0]["options"]["num_ctx"] >= 100_000  # model-a's own size, not model-b's 4k
        assert local._tiers.get("model-a") == "full" and "model-b" not in local._tiers
    assert claude.stream_calls == [] and claude.create_calls == []
