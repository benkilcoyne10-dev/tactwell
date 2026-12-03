"""Door drift check (SECURITY.md T10): every token-free route on the live router is in SECURITY.md's door table,
and Garlic flags one that isn't. Mocked router for the unit cases; the real create_app for the pin."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from aiohttp import web

from basil.doors import check_doors, documented_doors, drift, push_act_path, route_paths, skips_token

ROOT = Path(__file__).resolve().parent.parent

TABLE = """# Security
## Network doors

| # | Door | Who | Needs | Reaches |
|---|------|-----|-------|---------|
| D3 | `/api/ping` | anyone | nothing | up |
| D4 | `POST /api/push/act/{token}` | phone | one-time token | four actions |
| D7 | `/`, `/assets`, the PWA files (`/sw.js`) | anyone | nothing | app code |

## Threats
| T1 | `/not-a-door` | x | y | z |
"""


def test_skips_token_mirrors_the_middleware() -> None:
    assert skips_token("GET", "/api/ping") and skips_token("GET", "/") and skips_token("GET", "/media/x")
    assert skips_token("POST", "/api/push/act/abc") and not skips_token("GET", "/api/push/act/abc")
    assert not skips_token("POST", "/api/push/act/a/b") and not push_act_path("POST", "/api/push/act/")
    assert not skips_token("GET", "/api/state") and not skips_token("GET", "/ws")


def test_table_parse_and_drift() -> None:
    doors = documented_doors(TABLE)
    assert doors == {"/api/ping", "/api/push/act/{token}", "/", "/assets", "/sw.js"}  # threats table ignored
    routes = [("GET", "/"), ("GET", "/assets"), ("GET", "/assets/x.js"), ("GET", "/sw.js"), ("GET", "/api/ping"),
              ("POST", "/api/push/act/{token}"), ("GET", "/api/state"), ("GET", "/debug/dump"),
              ("POST", "/hook")]
    assert drift(routes, doors) == ["GET /debug/dump", "POST /hook"]  # "/" never covers everything


def test_route_paths_expands_regex_files_and_drops_head(tmp_path) -> None:  # type: ignore[no-untyped-def]
    async def h(request: web.Request) -> web.Response:
        return web.Response()

    app = web.Application()
    app.router.add_get("/", h)
    app.router.add_get("/{name:favicon\\.svg|sw\\.js}", h)
    app.router.add_post("/api/push/act/{token}", h)
    (tmp_path / "a").mkdir()
    app.router.add_static("/assets", tmp_path / "a")
    paths = route_paths(app)
    assert ("GET", "/favicon.svg") in paths and ("GET", "/sw.js") in paths and ("GET", "/assets") in paths
    assert ("POST", "/api/push/act/{token}") in paths and not any(m == "HEAD" for m, _ in paths)


def test_check_doors_findings(tmp_path) -> None:  # type: ignore[no-untyped-def]
    md = tmp_path / "SECURITY.md"
    md.write_text(TABLE, encoding="utf-8")
    ok = check_doors([("GET", "/"), ("GET", "/api/state")], md)
    assert ok["status"] == "ok" and "All 1 routes" in ok["detail"]
    bad = check_doors([("GET", "/"), ("GET", "/debug/dump")], md)
    assert bad["status"] == "warn" and "GET /debug/dump" in bad["detail"] and bad["fix"]
    assert bad["key"] == "doors:GET /debug/dump"  # a different new door is a new finding
    assert check_doors(None, md)["status"] == "unknown"
    assert check_doors([("GET", "/")], tmp_path / "missing.md")["status"] == "warn"


async def test_live_router_has_no_undocumented_door(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    """The pin: a new token-free route fails the build until SECURITY.md's door table names it."""
    from basil.app import BasilApp
    from basil.server import create_app

    app = BasilApp(settings, client=fake_client, background=False)
    try:
        web_app = create_app(app)
        doors = documented_doors((ROOT / "SECURITY.md").read_text(encoding="utf-8"))
        assert drift(route_paths(web_app), doors) == []
        assert app.securitywatch.routes_fn is not None  # Garlic gets the same router
        result = check_doors(app.securitywatch.routes_fn(), ROOT / "SECURITY.md")
        assert result["status"] == "ok", result
    finally:
        app.db.close()


def test_garlic_runs_it_only_with_a_router(tmp_path) -> None:  # type: ignore[no-untyped-def]
    md = tmp_path / "SECURITY.md"
    md.write_text(TABLE, encoding="utf-8")
    watch = SimpleNamespace(routes_fn=lambda: [("POST", "/hook")])
    assert check_doors(watch.routes_fn(), md)["status"] == "warn"
