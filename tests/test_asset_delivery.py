"""The HUD's built files reach the phone compressed and are kept for good.

`npm run build` writes .br and .gz copies beside every built file (hud/scripts/precompress.mjs); aiohttp's FileResponse
sends the compressed copy to a browser that accepts it, and _asset_cache lets the phone keep a content-hashed file for
a year. index.html and the API keep their own no-cache rules, so a new build is picked up on the next open."""
from __future__ import annotations

import gzip
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from basil.server import ASSET_CACHE, _asset_cache

ROOT = Path(__file__).resolve().parent.parent


async def test_a_built_file_goes_out_compressed_and_is_kept(tmp_path: Path) -> None:
    body = ("export const x = 1;\n" * 400).encode()
    (tmp_path / "index-abc.js").write_bytes(body)
    (tmp_path / "index-abc.js.gz").write_bytes(gzip.compress(body, 9))
    app = web.Application()
    app.on_response_prepare.append(_asset_cache)
    app.router.add_static("/assets", tmp_path)
    async with TestClient(TestServer(app)) as client:
        packed = await client.get("/assets/index-abc.js", headers={"Accept-Encoding": "gzip"})
        assert packed.status == 200
        assert packed.headers["Content-Encoding"] == "gzip"
        assert packed.headers["Cache-Control"] == ASSET_CACHE
        assert await packed.read() == body  # the same file, a fraction of the bytes on the wire
        plain = await client.get("/assets/index-abc.js", headers={"Accept-Encoding": "identity"})
        assert "Content-Encoding" not in plain.headers and await plain.read() == body


async def test_only_built_files_are_kept() -> None:
    async def page(request: web.Request) -> web.Response:
        return web.Response(text="ok", headers={"Cache-Control": "no-cache"})

    app = web.Application()
    app.on_response_prepare.append(_asset_cache)
    app.router.add_get("/", page)
    app.router.add_get("/api/today", page)
    async with TestClient(TestServer(app)) as client:
        for path in ("/", "/api/today"):
            r = await client.get(path)
            assert r.headers["Cache-Control"] == "no-cache", path
        missing = await client.get("/assets/nope.js")
        assert missing.status == 404 and missing.headers.get("Cache-Control") != ASSET_CACHE


def test_the_build_writes_compressed_copies_and_the_app_keeps_built_files() -> None:
    assert "node scripts/precompress.mjs" in (ROOT / "hud" / "package.json").read_text(encoding="utf-8")
    script = (ROOT / "hud" / "scripts" / "precompress.mjs").read_text(encoding="utf-8")
    assert "brotliCompressSync" in script and "gzipSync" in script
    # a copy older than its file is redone: a build can keep a hashed name while the bytes change
    assert "statSync(copy).mtimeMs < statSync(file).mtimeMs" in script and "if (stale(`${file}.br`, file))" in script
    assert "app.on_response_prepare.append(_asset_cache)" in (ROOT / "basil" / "server.py").read_text(encoding="utf-8")


async def test_an_update_reaches_a_browser_that_cached_the_old_page(settings, clock, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """build_release.py stamps every file 1980-01-01, and index.html is the same size in most builds. An ETag made of
    time and size then never changes, so a browser that had 0.1.4 kept getting 304 and the old dashboard after the
    update (Sandbox test of the 0.1.5 candidate). The page and the root files are tagged by their bytes instead."""
    import os

    from basil import server
    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    dist = tmp_path / "dist"
    dist.mkdir()
    old, new = b"<!doctype html><script src=/assets/index-aaaa.js>", b"<!doctype html><script src=/assets/index-bbbb.js>"
    assert len(old) == len(new)
    stamp = 315532800  # 1980-01-01, as the release zip has it
    monkeypatch.setattr(server, "HUD_DIST", dist)
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    client = TestClient(TestServer(server.create_app(basil)))
    await client.start_server()
    try:
        for name in ("index.html", "sw.js"):
            url = "/" if name == "index.html" else "/" + name
            (dist / name).write_bytes(old)
            os.utime(dist / name, (stamp, stamp))
            first = await client.get(url)
            assert first.status == 200 and await first.read() == old
            tag = first.headers["ETag"]
            assert first.headers["Cache-Control"] == "no-cache", name
            again = await client.get(url, headers={"If-None-Match": tag})
            assert again.status == 304, name  # unchanged: still a cheap re-check
            (dist / name).write_bytes(new)  # the update: same size, same 1980 time
            os.utime(dist / name, (stamp, stamp))
            after = await client.get(url, headers={"If-None-Match": tag, "If-Modified-Since": first.headers.get(
                "Last-Modified", "Tue, 01 Jan 1980 00:00:00 GMT")})
            assert after.status == 200, name
            assert await after.read() == new, name
            # the tag aiohttp gave 0.1.4's page (time and size in hex) no longer matches either
            legacy = f'"{stamp * 10**9:x}-{len(old):x}"'
            assert (await client.get(url, headers={"If-None-Match": legacy})).status == 200, name
    finally:
        await client.close()
        basil.db.close()


async def test_an_open_tab_sees_the_update_and_a_restart_keeps_the_cached_page(settings, clock, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Chat's 0.1.5 gates: a tab left open learns of the new build (/api/build, which App.tsx polls to reload when
    idle) even though the update's files carry the same 1980 time; and a restart with the same files keeps the page's
    tag, so a browser's cached copy still gets a cheap 304."""
    import os

    from basil import server
    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    dist = tmp_path / "dist"
    dist.mkdir()
    page = '<!doctype html><script type="module" crossorigin src="/assets/index-%s.js"></script>'
    stamp = 315532800
    (dist / "index.html").write_text(page % "aaaa1111", encoding="utf-8")
    os.utime(dist / "index.html", (stamp, stamp))
    monkeypatch.setattr(server, "HUD_DIST", dist)

    async def started():  # type: ignore[no-untyped-def]
        basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
        client = TestClient(TestServer(server.create_app(basil)))
        await client.start_server()
        return basil, client

    basil, client = await started()
    try:
        tag = (await client.get("/")).headers["ETag"]
        assert (await (await client.get("/api/build")).json())["build"] == "index-aaaa1111.js"
        (dist / "index.html").write_text(page % "bbbb2222", encoding="utf-8")  # the update, same size and time
        os.utime(dist / "index.html", (stamp, stamp))
        assert (await (await client.get("/api/build")).json())["build"] == "index-bbbb2222.js"
        new_tag = (await client.get("/")).headers["ETag"]
        assert new_tag != tag
    finally:
        await client.close()
        basil.db.close()
    basil, client = await started()  # a restart: same files
    try:
        assert (await client.get("/", headers={"If-None-Match": new_tag})).status == 304
        assert (await (await client.get("/api/build")).json())["build"] == "index-bbbb2222.js"
    finally:
        await client.close()
        basil.db.close()
