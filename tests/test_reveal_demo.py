"""Morning reveal live demos: each night's item can log a "Try:" phrase; the reveal runs it through Basil's instant
path (no model call) and shows the real answer. Only logged, safe phrases ever run."""
from __future__ import annotations

from aiohttp.test_utils import TestClient, TestServer

from basil.roadmap import Roadmap, parse_runs, safe_demo
from tests.conftest import FakeAnthropic

CHANGELOG = """# Automatic changelog

### 2026-11-28 04:12 · BUILD · Plan my week (23-plan-my-week) · shipped
Say "Basil, plan my week" and Basil lays out the week.
- Files: x
- Try: "Basil, plan my week"

### 2026-11-28 03:00 · BUILD · Garage helper (9-garage) · shipped
Something with the garage.
- Try: "Basil, open the garage"

### 2026-11-28 02:00 · BUILD · No demo (9-plain) · shipped
Nothing to run.
- Files: y
"""


def test_try_lines_become_demo_phrases_and_unsafe_ones_are_dropped() -> None:
    runs = {r["id"]: r for r in parse_runs(CHANGELOG)}
    assert runs["23-plan-my-week"]["demo"] == "Basil, plan my week"
    assert runs["9-garage"]["demo"] == ""  # never a demo that opens, unlocks, sends or spends
    assert runs["9-plain"]["demo"] == ""
    assert safe_demo("what did I miss?") and not safe_demo("unlock the front door")
    assert not safe_demo("send Dana an email") and not safe_demo("x" * 200) and not safe_demo("")


def test_overnight_items_carry_their_demo(tmp_path, db) -> None:  # type: ignore[no-untyped-def]
    from datetime import datetime

    (tmp_path / "BACKLOG.md").write_text("# Basil roadmap\n", encoding="utf-8")
    (tmp_path / "CHANGELOG_AUTO.md").write_text(CHANGELOG, encoding="utf-8")
    r = Roadmap(tmp_path / "BACKLOG.md", db)
    items = {i["id"]: i for i in r.overnight(datetime(2026, 11, 28, 7, 30))["items"]}
    assert items["23-plan-my-week"]["demo"] == "Basil, plan my week" and items["9-plain"]["demo"] == ""
    assert r.demo_for("23-plan-my-week") == "Basil, plan my week" and r.demo_for("9-garage") == ""


async def test_the_demo_runs_live_over_the_api(settings, clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from basil.server import create_app

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    log = tmp_path / "CHANGELOG_AUTO.md"
    log.write_text(CHANGELOG, encoding="utf-8")
    basil.roadmap.changelog = log
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        out = await (await client.post("/api/reveal/demo/23-plan-my-week")).json()
        assert out["phrase"] == "Tactwell, plan my week"
        # the test calendar is the demo fixture, so the planner honestly says it can't plan: a real, live answer
        assert out["answer"].startswith("I can't see your real calendar")
        assert (await client.post("/api/reveal/demo/9-garage")).status == 404
        assert (await client.post("/api/reveal/demo/nope")).status == 404
        # the week plan's own routes: nothing until asked, then an honest "unavailable" on the demo calendar
        assert (await (await client.get("/api/weekplan")).json()) == {"plan": None}
        made = (await (await client.post("/api/weekplan", json={})).json())["plan"]
        assert made["available"] is False
        assert (await client.post("/api/weekplan/holds/x", json={"yes": True})).status == 404
        assert (await client.post("/api/weekplan", json={"training_target": "lots"})).status == 400
        assert (await (await client.get("/api/localeval")).json()) == {"running": False, "last": None}
    finally:
        await client.close()
        await basil.stop()
