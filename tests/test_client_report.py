"""Client progress reports: one client's month from the gym log, nothing private on the page, nothing sent."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from basil.cos.clientreport import ClientReports, match_client, read_lifts, register_client_report_tools
from basil.cos.crm import ClientCRM
from basil.skills.registry import ToolContext, ToolRegistry

CHI = ZoneInfo("America/Chicago")
NOW = datetime(2027, 3, 1, 9, 0, tzinfo=CHI)


@pytest.fixture
def reports(db, clock):  # type: ignore[no-untyped-def]
    clock.freeze(NOW)
    return ClientReports(db, clock, ClientCRM(db, clock))


def session(db, client: str, month: int, day: int, notes: str = "", minutes: int = 60,  # type: ignore[no-untyped-def]
            status: str = "completed") -> None:
    start = datetime(2027, month, day, 17, 0, tzinfo=CHI).timestamp()
    db.execute("INSERT INTO gym_sessions(client, started_at, ended_at, status, notes) VALUES(?,?,?,?,?)",
               (client, start, start + minutes * 60, status, notes))


def test_a_session_name_means_one_client_or_no_one() -> None:
    people = [{"id": 1, "name": "Alex Miller"}, {"id": 2, "name": "Alex Reed"}, {"id": 3, "name": "Sam Ortiz"}]
    assert match_client("alex miller", people) == 1
    assert match_client("Alex M.", people) == 1
    assert match_client("Sam", people) == 3
    assert match_client("Alex", people) is None      # two of them
    assert match_client("Al", people) is None        # a first name matches whole
    assert match_client("Miller", people) is None
    assert match_client("", people) is None


def test_notes_split_into_lifts_and_everything_else() -> None:
    lifts, other = read_lifts("squat 3x5 at 185; bench 135 for 8\nknee felt sore\n\npush-ups 3x12")
    assert [(x["exercise"], x["sets"], x["reps"], x["weight"]) for x in lifts] == [
        ("squat", 3, 5, 185.0), ("bench", 1, 8, 135.0), ("push-ups", 3, 12, 0.0)]
    assert other == ["knee felt sore"]
    assert read_lifts("squat 3x999 at 185") == ([], ["squat 3x999 at 185"])


def test_a_month_against_the_last_one(reports, db) -> None:  # type: ignore[no-untyped-def]
    cid = reports.crm.add("Alex Miller", stage="paying", goal="secret goal", note="private note")["id"]
    reports.crm.add("Alex Reed")
    session(db, "Alex M.", 1, 12, "squat 3x5 at 165; bench 135 for 5; push-ups 2x12")
    session(db, "Alex M.", 2, 2, "squats 3x5 at 175; bench 135 for 5")
    session(db, "Alex Miller", 2, 4, "squat 3x5 at 185; push-ups 2x14; shoulder tight", minutes=45)
    session(db, "Alex M.", 2, 24)
    session(db, "Alex M.", 2, 25, "squat 400 for 5", status="active")
    session(db, "Alex Reed", 2, 3, "squat 500 for 5")
    session(db, "Alex", 2, 5, "deadlift 600 for 1")
    r = reports.month(cid, "2027-02")
    assert (r["title"], r["range"], r["prev_name"], r["next_month"]) == ("February 2027", "Feb 1–28", "January", "2027-03")
    assert r["sessions"] == {"now": 3, "before": 1} and r["minutes"] == {"now": 165, "before": 60}
    assert r["volume"]["now"] == 3 * 5 * 175 + 5 * 135 + 3 * 5 * 185
    by = {x["name"]: x for x in r["lifts"]}
    assert set(by) == {"Squats", "Bench", "Push-ups"}
    assert (by["Squats"]["now"], by["Squats"]["before"], by["Squats"]["change"]["text"]) == ("185×5", "165×5", "+20 lb")
    assert by["Bench"]["change"] is None                       # nothing moved, so no arrow
    assert by["Push-ups"]["change"]["text"] == "+2 reps"
    assert r["best_gain"] == {"name": "Squats", "text": "+20 lb"}
    assert r["gaps"] == ["No sessions Feb 5–23"]
    assert r["private"] == {"unread": [{"day": "Feb 4", "text": "shoulder tight"}], "unsure_names": ["Alex"]}
    page = r["page"].split("<body>")[1]
    assert "185\u00d75" in page and "No sessions Feb 5" in page and "Total lifted" in page
    for private in ("secret goal", "private note", "shoulder", "500", "600", "Reed"):
        assert private not in page
    assert r["line"] == reports.spoken(r) == "Alex Miller in February: 3 sessions, 1 in January. Squats up 20 pounds."


def test_everything_typed_is_escaped_on_the_page(reports) -> None:  # type: ignore[no-untyped-def]
    cid = reports.crm.add("<img src=x>")["id"]
    page = reports.set_words(cid, "2027-02", "<script>alert(1)</script>")["page"]
    assert "<script" not in page and "<img" not in page and "&lt;script&gt;" in page


def test_an_empty_month_says_so_plainly(reports) -> None:  # type: ignore[no-untyped-def]
    cid = reports.crm.add("Jo")["id"]
    r = reports.month(cid)
    assert r["range"] == "Mar 1 so far" and r["next_month"] == ""
    assert r["lifts"] == [] and r["gaps"] == [] and r["best_gain"] is None and r["words"] == ""
    assert reports.spoken(r) == "No sessions logged for Jo in March."
    assert "No sessions logged this month." in r["page"] and "<table" not in r["page"]
    with pytest.raises(ValueError):
        reports.month(cid, "2027-04")
    with pytest.raises(ValueError):
        reports.month(cid, "2027-13")
    with pytest.raises(KeyError):
        reports.month(99)


def test_owners_words_stay_with_that_person_and_month(reports) -> None:  # type: ignore[no-untyped-def]
    cid = reports.crm.add("Jo")["id"]
    assert reports.set_words(cid, "2027-02", "  Strong month.\nKeep going. ")["words"] == "Strong month. Keep going."
    assert reports.month(cid, "2027-01")["words"] == ""
    reports.crm.remove(cid)
    other = reports.crm.add("Pat")["id"]
    assert reports.month(other, "2027-02")["words"] == ""      # a reused id never shows someone else's page
    reports.set_words(other, "2027-02", "x" * 900)
    assert len(reports.month(other, "2027-02")["words"]) == 400
    assert reports.set_words(other, "2027-02", "")["words"] == ""


async def test_the_tool_reads_only_for_owner(reports) -> None:  # type: ignore[no-untyped-def]
    reports.crm.add("Jo")
    registry = ToolRegistry()
    register_client_report_tools(registry, reports)
    chat = ToolContext(session="zz-test", source="chat")
    out = (await registry.execute("client_report", {"name": "jo"}, chat)).data
    assert out["spoken"].startswith("No sessions logged for Jo")
    assert "error" in (await registry.execute("client_report", {"name": "nobody"}, chat)).data
    assert "error" in (await registry.execute("client_report", {"name": "jo", "month": "soon"}, chat)).data
    for source in ("autonomous", "scheduler", "skill", "inbox"):
        ctx = ToolContext(session="zz-test", source=source)
        assert "error" in (await registry.execute("client_report", {"name": "jo"}, ctx)).data


async def test_routes_and_the_switch(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    clock.freeze(NOW)
    app = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await app.start()
    try:
        async with TestClient(TestServer(create_app(app))) as client:
            cid = app.crm.add("Jo")["id"]
            url = f"/api/client-report/{cid}"
            assert (await (await client.get(url + "?month=2027-02")).json())["title"] == "February 2027"
            out = await (await client.post(url, json={"month": "2027-02", "words": "Nice work."})).json()
            assert out["words"] == "Nice work."
            assert (await client.get(url + "?month=later")).status == 400
            assert (await client.post(url, json={"words": "no month"})).status == 400
            assert (await client.get("/api/client-report/999")).status == 404
            await client.post("/api/flags", json={"id": "23-client-progress-reports", "on": False})
            assert (await client.get(url)).status == 404
            assert (await client.post(url, json={"month": "2027-02", "words": ""})).status == 404
    finally:
        await app.stop()


def test_a_money_note_never_prints_as_a_lift() -> None:
    from basil.cos.clientreport import read_lifts

    lifts, other = read_lifts("owes me 50 for 4\nsquat 225 for 5\nbench 3x8 at 185")
    assert [p["exercise"] for p in lifts] and len(lifts) == 2 and other == ["owes me 50 for 4"]
