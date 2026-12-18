"""The server really serves these paths: read from the built app's route table, not from server.py's text."""
from __future__ import annotations

from basil.app import BasilApp, has_private
from basil.server import create_app
from tests.conftest import FakeAnthropic


async def test_the_app_serves_the_routes_the_hud_calls(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        served = [(r.method, r.resource.canonical) for r in create_app(basil).router.routes() if r.resource]
        for route in [("GET", "/api/capabilities"), ("GET", "/api/letter"), ("GET", "/api/roadmap/evolution"),
                      ("POST", "/api/staff/work/{id}/hold")]:
            assert route in served, route
        # GET /api/rewind/highlights must not be read as a day named "highlights": the first match wins
        assert served.index(("GET", "/api/rewind/highlights")) < served.index(("GET", "/api/rewind/{day}"))
        assert basil.capmap is not None
        if has_private():  # leading indicators are a private-build module
            assert "leading_indicators" in basil.registry._tools
            assert basil.leading.instant in basil.instant.extras
        assert basil.focuswindow.manual is basil.opmanual
    finally:
        await basil.stop()
