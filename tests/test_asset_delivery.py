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
    # a copy older than its file is redone: a build can keep a hashed name while the bytes change (Nov 28)
    assert "statSync(copy).mtimeMs < statSync(file).mtimeMs" in script and "if (stale(`${file}.br`, file))" in script
    assert "app.on_response_prepare.append(_asset_cache)" in (ROOT / "basil" / "server.py").read_text(encoding="utf-8")
