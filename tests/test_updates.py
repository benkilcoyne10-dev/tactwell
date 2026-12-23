"""Signed updates for the one-click install: the check, the download, the CLI's verify, and the API. A local
stand-in for GitHub's release list serves everything; nothing here reaches the internet."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from basil import updates
from basil.release import VERSION

KEY = Ed25519PrivateKey.generate()
KEY_HEX = KEY.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
ZIP = b"PK\x05\x06" + bytes(18) + b"a stand-in release zip" * 50


def signed(version: str = "0.9.0", zip_bytes: bytes = ZIP, **over: Any) -> tuple[bytes, bytes]:
    info = {"version": version, "zip": "tactwell-beta-oneclick.zip", "size": len(zip_bytes),
            "sha256": hashlib.sha256(zip_bytes).hexdigest(), "min_from": VERSION, **over}
    data = json.dumps(info).encode()
    return data, KEY.sign(data)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "runtime").mkdir()
    (tmp_path / "MANIFEST.sha256").write_text("", encoding="ascii")
    (tmp_path / "data" / "updates").mkdir(parents=True)
    (tmp_path / "data" / "updates" / "TEST-FEED").write_text("", encoding="ascii")
    return tmp_path


class Feed:
    """GitHub's release list and asset downloads, served on 127.0.0.1."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.releases: list[dict[str, Any]] = []
        self.redirect_to = ""
        self.hits: list[str] = []

    def release(self, tag: str, data: bytes | None, sig: bytes | None, zip_bytes: bytes = ZIP) -> None:
        assets = []
        for name, body in (("update.json", data), ("update.json.sig", sig), ("tactwell-beta-oneclick.zip", zip_bytes)):
            if body is not None:
                self.files[f"{tag}/{name}"] = body
                assets.append({"name": name, "browser_download_url": f"{{base}}/dl/{tag}/{name}"})
        self.releases.append({"tag_name": tag, "draft": False, "prerelease": True, "assets": assets,
                              "html_url": f"https://github.com/benkilcoyne10-dev/tactwell/releases/tag/{tag}"})

    async def start(self) -> TestServer:
        async def listing(request: web.Request) -> web.Response:
            base = f"http://127.0.0.1:{request.url.port}"
            return web.json_response(json.loads(json.dumps(self.releases).replace("{base}", base)))

        async def dl(request: web.Request) -> web.Response:
            self.hits.append(request.match_info["path"])
            if self.redirect_to and request.match_info["path"].endswith(".zip"):
                raise web.HTTPFound(self.redirect_to)
            body = self.files.get(request.match_info["path"])
            return web.Response(body=body) if body is not None else web.Response(status=404)

        app = web.Application()
        app.router.add_get("/releases", listing)
        app.router.add_get("/dl/{path:.+}", dl)
        self.server = TestServer(app, host="127.0.0.1")
        await self.server.start_server()
        return self.server


@pytest.fixture
async def feed(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    f = Feed()
    server = await f.start()
    monkeypatch.setenv(updates.TEST_FEED_ENV, f"http://127.0.0.1:{server.port}/releases")
    yield f
    await server.close()


def updater(root: Path, db: Any = None) -> updates.Updater:
    return updates.Updater(db, root=root, key_hex=KEY_HEX)


# ---------------------------------------------------------------------------------------------- pieces
def test_versions_compare() -> None:
    assert updates.parse_version("0.1.3") == (0, 1, 3)
    assert updates.parse_version("v0.1.4-beta.1") == (0, 1, 4)
    assert updates.parse_version("1.2") == (1, 2, 0)
    assert updates.parse_version("latest") is None and updates.parse_version(None) is None
    assert updates.newer("v0.1.10-beta.1", "0.1.9") and updates.newer("0.2.0", "0.1.99")
    assert not updates.newer("0.1.3", "0.1.3") and not updates.newer("0.1.2", "0.1.3")
    assert not updates.newer("garbage", "0.1.3")


def test_signature_good_bad_and_wrong_key() -> None:
    data, sig = signed()
    assert updates.read_signed(data, sig, KEY_HEX)["version"] == "0.9.0"
    with pytest.raises(updates.UpdateError):
        updates.read_signed(data.replace(b"0.9.0", b"0.9.1"), sig, KEY_HEX)
    with pytest.raises(updates.UpdateError):
        updates.read_signed(data, b"", KEY_HEX)
    with pytest.raises(updates.UpdateError):
        updates.read_signed(data, sig)  # the shipped key never signed this
    bad, bad_sig = signed(version="0.9.0-../../x")
    with pytest.raises(updates.UpdateError):  # a version that would name a file elsewhere
        updates.read_signed(bad, bad_sig, KEY_HEX)


def test_public_key_is_a_real_ed25519_key() -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    Ed25519PublicKey.from_public_bytes(bytes.fromhex(updates.PUBLIC_KEY))


def test_host_allow_list(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(updates.TEST_FEED_ENV, "http://127.0.0.1:9/releases")
    (root / "data" / "updates" / "TEST-FEED").unlink()
    u = updater(root)
    assert u.test_feed() is None  # the variable alone does nothing
    for ok in ("https://api.github.com/repos/x/y/releases", "https://github.com/x/y/releases/download/v1/a.zip",
               "https://objects.githubusercontent.com/a", "https://release-assets.githubusercontent.com/a"):
        assert u.allowed(ok), ok
    for bad in ("http://api.github.com/x", "https://api.github.com.evil.example/x", "https://example.com/x",
                "https://api.github.com:8443/x", "http://127.0.0.1:9/releases", "file:///C:/x"):
        assert not u.allowed(bad), bad
    (root / "data" / "updates" / "TEST-FEED").write_text("", encoding="ascii")
    assert u.test_feed() == "http://127.0.0.1:9/releases"
    assert u.allowed("http://127.0.0.1:9/x") and not u.allowed("http://localhost:9/x")


def test_only_a_one_click_install_checks(tmp_path: Path) -> None:
    assert not updates.one_click(tmp_path)
    assert not updates.Updater(root=tmp_path).status()["one_click"]


# ---------------------------------------------------------------------------------------------- check + download
async def test_downloads_verifies_then_marks_ready(root: Path, feed: Feed) -> None:
    data, sig = signed()
    feed.release("v0.9.0-beta.1", data, sig)
    feed.release("v0.5.0-beta.1", *signed("0.5.0"))
    st = await updater(root).check(force=True)
    assert (st["ready"], st["available"], st["error"]) == ("0.9.0", "0.9.0", None)
    folder = root / "data" / "updates"
    assert (folder / "0.9.0.zip").read_bytes() == ZIP
    assert (folder / "update.json").read_bytes() == data and (folder / "update.json.sig").read_bytes() == sig
    assert json.loads((folder / "ready.json").read_text())["version"] == "0.9.0"
    assert updates.verify_ready(root, KEY_HEX) == (True, "update 0.9.0 verified")
    assert not any(p.name.endswith(".part") for p in folder.iterdir())
    hits = len(feed.hits)
    await updater(root).check(force=True)  # already ready: not downloaded again
    assert len(feed.hits) == hits + 2


async def test_once_a_day_and_only_when_switched_on(root: Path, feed: Feed) -> None:
    feed.release("v0.9.0-beta.1", *signed())
    clock = [1_000_000.0]
    u = updates.Updater(None, root=root, key_hex=KEY_HEX, now=lambda: clock[0])
    await u.check()
    first = len(feed.hits)
    await u.check()
    assert len(feed.hits) == first  # not again the same day
    clock[0] += updates.DAY_S
    await u.check()
    assert len(feed.hits) > first

    class Db(dict):
        def get_setting(self, k: str, d: str | None = None) -> str | None:
            return self.get(k, d)

        def set_setting(self, k: str, v: str) -> None:
            self[k] = v

    off = updates.Updater(Db(), root=root, key_hex=KEY_HEX, now=lambda: clock[0] + 10 * updates.DAY_S)
    off.set_switch(updates.CHECK_KEY, False)
    before = len(feed.hits)
    await off.check()
    assert len(feed.hits) == before
    off.set_switch(updates.AUTO_KEY, False)
    assert (root / "data" / "updates" / "auto-off").is_file()  # launch.ps1 reads this
    off.set_switch(updates.AUTO_KEY, True)
    assert not (root / "data" / "updates" / "auto-off").exists()


async def test_a_check_without_internet_is_tried_again_in_an_hour(root: Path, feed: Feed, monkeypatch: pytest.MonkeyPatch) -> None:
    feed.release("v0.9.0-beta.1", *signed())
    clock, there = [1_000_000.0], os.environ[updates.TEST_FEED_ENV]
    u = updates.Updater(None, root=root, key_hex=KEY_HEX, now=lambda: clock[0])
    monkeypatch.setenv(updates.TEST_FEED_ENV, "http://127.0.0.1:9/releases")  # nothing listens there
    st = await u.check()
    assert st["error"] and not st["ready"] and not u.due()
    monkeypatch.setenv(updates.TEST_FEED_ENV, there)
    clock[0] += updates.RETRY_S
    assert (await u.check())["ready"] == "0.9.0"
    clock[0] += updates.RETRY_S
    assert not u.due()  # a check that worked, or a release that is wrong, waits its day
    (root / "data" / "updates" / "ready.json").unlink()
    feed.files["v0.9.0-beta.1/update.json.sig"] = bytes(64)
    clock[0] += updates.DAY_S
    assert (await u.check())["error"]
    clock[0] += updates.RETRY_S
    assert not u.due()


async def test_missing_or_bad_signature_is_not_used(root: Path, feed: Feed) -> None:
    data, sig = signed()
    feed.release("v0.9.0-beta.1", data, None)
    st = await updater(root).check(force=True)
    assert st["available"] is None and st["ready"] is None
    feed.releases.clear()
    feed.release("v0.9.0-beta.1", data, bytes(64))
    st = await updater(root).check(force=True)
    assert st["ready"] is None and "signature" in st["error"]
    assert not (root / "data" / "updates" / "0.9.0.zip").exists()


async def test_needs_a_manual_update_when_too_old(root: Path, feed: Feed) -> None:
    feed.release("v0.9.0-beta.1", *signed(min_from="0.8.0"))
    st = await updater(root).check(force=True)
    assert (st["needs_manual"], st["ready"], st["available"]) == ("0.9.0", None, None)
    assert st["page"].startswith("https://github.com/")
    assert not any(h.endswith(".zip") for h in feed.hits)


async def test_skipped_versions_are_ignored(root: Path, feed: Feed) -> None:
    (root / "data" / "updates" / "skipped.json").write_text('["0.9.0"]', encoding="utf-8")
    feed.release("v0.9.0-beta.1", *signed())
    st = await updater(root).check(force=True)
    assert st["available"] is None and st["ready"] is None
    feed.release("v0.9.1-beta.1", *signed("0.9.1"))
    assert (await updater(root).check(force=True))["ready"] == "0.9.1"


@pytest.mark.parametrize("zip_bytes, why", [(ZIP[:-1] + b"!", "SHA-256"), (ZIP[:-5], "size"), (ZIP + b"more", "size")])
async def test_a_zip_that_does_not_match_is_dropped(root: Path, feed: Feed, zip_bytes: bytes, why: str) -> None:
    feed.release("v0.9.0-beta.1", *signed(), zip_bytes=zip_bytes)
    st = await updater(root).check(force=True)
    assert st["ready"] is None and why in st["error"]
    assert [p.name for p in (root / "data" / "updates").iterdir() if p.suffix in (".zip", ".part")] == []
    assert not (root / "data" / "updates" / "ready.json").exists()


async def test_a_redirect_to_another_host_is_refused(root: Path, feed: Feed) -> None:
    feed.release("v0.9.0-beta.1", *signed())
    feed.redirect_to = f"http://localhost:{feed.server.port}/dl/v0.9.0-beta.1/tactwell-beta-oneclick.zip"
    st = await updater(root).check(force=True)
    assert st["ready"] is None and "refused to contact localhost" in st["error"]


async def test_ready_only_after_verify(root: Path, feed: Feed, monkeypatch: pytest.MonkeyPatch) -> None:
    feed.release("v0.9.0-beta.1", *signed())
    seen = []

    def failing(folder: Path, version: str, key_hex: str | None = None) -> tuple[bool, str]:
        seen.append((folder / "ready.json").exists())
        return False, "checked and refused"

    monkeypatch.setattr(updates, "verify_staged", failing)
    st = await updater(root).check(force=True)
    assert seen == [False] and st["ready"] is None and st["error"] == "checked and refused"
    assert not (root / "data" / "updates" / "ready.json").exists()


# ---------------------------------------------------------------------------------------------- verify CLI
async def test_verify_command(root: Path, feed: Feed, monkeypatch: pytest.MonkeyPatch,
                              capsys: pytest.CaptureFixture[str]) -> None:
    from basil import __main__ as cli

    feed.release("v0.9.0-beta.1", *signed())
    await updater(root).check(force=True)
    monkeypatch.setattr(updates, "ROOT", root)
    monkeypatch.setattr(updates, "PUBLIC_KEY", KEY_HEX)
    assert cli.cmd_updates(None, argparse.Namespace(action="verify")) == 0  # type: ignore[arg-type]
    assert capsys.readouterr().out.strip() == "update 0.9.0 verified"
    with open(root / "data" / "updates" / "0.9.0.zip", "r+b") as f:
        f.write(b"X")
    assert cli.cmd_updates(None, argparse.Namespace(action="verify")) == 1  # type: ignore[arg-type]
    out = capsys.readouterr().out.strip().splitlines()
    assert out == ["the update zip doesn't match its signed SHA-256"]
    (root / "data" / "updates" / "ready.json").unlink()
    assert cli.cmd_updates(None, argparse.Namespace(action="verify")) == 1  # type: ignore[arg-type]


def test_started_marks_this_version_only_where_updates_live(tmp_path: Path) -> None:
    updates.started(tmp_path)
    assert not (tmp_path / "data").exists()
    (tmp_path / "data" / "updates").mkdir(parents=True)
    updates.started(tmp_path)
    assert (tmp_path / "data" / "updates" / f"ok-{VERSION}").is_file()


def test_restart_waits_then_starts_launch(tmp_path: Path) -> None:
    cmd = updates.restart_command(tmp_path / "it's", [11, 22])
    assert cmd[0].lower().endswith("powershell.exe") and "Wait-Process -Id 11,22" in cmd[-1]
    assert "it''s" in cmd[-1] and cmd[-1].endswith("launch.ps1'")


# ---------------------------------------------------------------------------------------------- API
@pytest.fixture
async def client(settings, clock):  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    web_client = TestClient(TestServer(create_app(basil)))
    await web_client.start_server()
    web_client.basil = basil  # type: ignore[attr-defined]
    yield web_client
    await web_client.close()
    await basil.stop()


async def test_api_status_switches_and_restart(client) -> None:  # type: ignore[no-untyped-def]
    st = await (await client.get("/api/updates")).json()
    assert st["current"] == VERSION and st["settings"] == {"check": True, "auto_install": True}
    st = await (await client.post("/api/updates", json={"check": False, "auto_install": False})).json()
    assert st["settings"] == {"check": False, "auto_install": False}
    assert client.basil.db.get_setting(updates.CHECK_KEY) == "off"
    assert (await client.post("/api/updates", json={"check": "no"})).status == 400
    assert (await client.post("/api/updates", json={"action": "reboot"})).status == 400
    assert (await client.post("/api/updates", json={"action": "restart"})).status == 409  # nothing is ready


def test_sign_update_script_writes_what_the_updater_reads(tmp_path: Path) -> None:
    import importlib.util

    from cryptography.hazmat.primitives.serialization import NoEncryption, PrivateFormat

    spec = importlib.util.spec_from_file_location("sign_update", Path(__file__).parent.parent / "scripts" / "sign_update.py")
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    (tmp_path / "k.pem").write_bytes(KEY.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    (tmp_path / "r.zip").write_bytes(ZIP)
    assert mod.main([str(tmp_path / "r.zip"), "--version", "0.9.0", "--min-from", "0.1.3", "--key", str(tmp_path / "k.pem")]) == 0
    info = updates.read_signed((tmp_path / "update.json").read_bytes(), (tmp_path / "update.json.sig").read_bytes(), KEY_HEX)
    assert info == {"version": "0.9.0", "zip": "r.zip", "size": len(ZIP), "sha256": hashlib.sha256(ZIP).hexdigest(),
                    "min_from": "0.1.3"}


async def test_an_answer_that_arrives_in_pieces_is_read_whole(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    import aiohttp

    body = b"x" * 30_000

    async def slow(request: web.Request) -> web.StreamResponse:
        resp = web.StreamResponse()
        await resp.prepare(request)
        await resp.write(body[:1000])
        await asyncio.sleep(0.2)
        await resp.write(body[1000:])
        await resp.write_eof()
        return resp

    app = web.Application()
    app.router.add_get("/releases", slow)
    server = TestServer(app, host="127.0.0.1")
    await server.start_server()
    url = f"http://127.0.0.1:{server.port}/releases"
    monkeypatch.setenv(updates.TEST_FEED_ENV, url)
    try:
        async with aiohttp.ClientSession() as session:
            assert await updater(root)._read(session, url, 40_000) == body
            with pytest.raises(updates.UpdateError, match="too large"):
                await updater(root)._read(session, url, 20_000)
    finally:
        await server.close()


async def test_a_new_download_drops_the_yes_given_to_the_one_before(root: Path, feed: Feed) -> None:
    folder = root / "data" / "updates"
    (folder / "approved").write_text("", encoding="ascii")
    feed.release("v0.9.0-beta.1", *signed())
    st = await updater(root).check(force=True)
    assert st["ready"] == "0.9.0" and not (folder / "approved").exists()


def test_the_app_brings_its_own_list_of_certificate_authorities():
    """On a new Windows PC the first own update check of 0.2.2.1 failed: CERTIFICATE_VERIFY_FAILED, api.github.com."""
    import os
    import subprocess
    import sys

    ask = ("import sys, basil.__main__, os, ssl, aiohttp.connector as c; "
           "names = str(c._SSL_CONTEXT_VERIFIED.get_ca_certs()); "
           "print(os.environ['SSL_CERT_FILE'], 'USERTrust ECC' in names, 'ISRG Root X1' in names)")
    env = {k: v for k, v in os.environ.items() if k != "SSL_CERT_FILE"}
    out = subprocess.run([sys.executable, "-c", ask], env=env, capture_output=True, text=True, timeout=120)
    assert out.stdout.strip().endswith("cacert.pem True True"), out.stdout + out.stderr
    mine = subprocess.run([sys.executable, "-c", "import basil.__main__, os; print(os.environ['SSL_CERT_FILE'])"],
                          env={**env, "SSL_CERT_FILE": "C:/own.pem"}, capture_output=True, text=True, timeout=120)
    assert mine.stdout.strip() == "C:/own.pem"  # the user's own list stays
