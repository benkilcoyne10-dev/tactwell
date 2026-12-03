"""Client check-ins: form CSVs beside the gym log, matched to one client or none, nothing said in their words."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from basil.brain.taint import is_untrusted
from basil.cos.clientcheckins import ClientCheckins, _when, register_client_checkin_tools
from basil.cos.clientreport import ClientReports
from basil.cos.crm import ClientCRM
from basil.skills.registry import ToolContext, ToolRegistry

CHI = ZoneInfo("America/Chicago")
NOW = datetime(2027, 3, 15, 9, 0, tzinfo=CHI)
HEAD = "Timestamp,How many training sessions?,Energy (1-5),Sleep (1-5),Stress (1-5),Any pain or soreness?,Anything else\n"


@pytest.fixture
def checkins(db, clock, tmp_path):  # type: ignore[no-untyped-def]
    clock.freeze(NOW)
    return ClientCheckins(tmp_path / "checkins", clock, ClientReports(db, clock, ClientCRM(db, clock)))


def session(db, client: str, day: int) -> None:  # type: ignore[no-untyped-def]
    start = datetime(2027, 3, day, 17, 0, tzinfo=CHI).timestamp()
    db.execute("INSERT INTO gym_sessions(client, started_at, ended_at, status, notes) VALUES(?,?,?,?,?)",
               (client, start, start + 3600, "completed", ""))


def test_timestamps_as_google_writes_them() -> None:
    assert str(_when("3/14/2027 19:12:03")) == "2027-03-14"
    assert str(_when("2027/03/14 7:12:03 PM CST")) == "2027-03-14"
    assert str(_when("2027/03/14 7:12:03 PM")) == "2027-03-14"
    assert _when("last week") is None


def test_newest_answer_beside_the_gym_log(checkins, db) -> None:  # type: ignore[no-untyped-def]
    crm = checkins.reports.crm
    crm.add("Alex Miller", stage="paying")
    crm.add("Sam Ortiz", stage="trial")
    crm.add("Pat Lead")  # a lead gets no check-in
    session(db, "Alex Miller", 12)
    session(db, "Sam Ortiz", 1)
    (checkins.folder / "Check-in - Alex Miller (Responses).csv").write_text(
        HEAD + "3/7/2027 10:00:00,1,5,5,1,none,\n3/14/2027 19:00:00,3,2,4,5,left knee,SECRET WORDS\n", "utf-8")
    out = checkins.summary()
    alex, sam = out["clients"]
    assert alex["name"] == "Alex Miller" and alex["checked_in"] == "2027-03-14" and alex["sessions_7_days"] == 1
    assert alex["look_at"] == ["pain or soreness noted", "energy 2 of 5", "stress 5 of 5"]
    assert sam["checked_in"] is None and sam["look_at"] == ["last logged session Mar 1"]
    assert out["line"].startswith("Check-ins from 1 of 2 clients.")
    assert "SECRET" not in out["line"] and "knee" not in out["line"] and not out["problems"]


def test_all_good_and_an_old_answer(checkins, db) -> None:  # type: ignore[no-untyped-def]
    checkins.reports.crm.add("Alex Miller", stage="paying")
    csv = checkins.folder / "alex.csv"
    csv.write_text(HEAD + "3/14/2027 19:00:00,3,4,4,2,No pain.,\n", "utf-8")
    assert checkins.summary()["clients"][0]["look_at"] == []
    csv.write_text(HEAD + "2/20/2027 19:00:00,3,1,1,5,knee,\n", "utf-8")
    assert checkins.summary()["clients"][0]["look_at"] == ["last check-in Feb 20"]  # old scores raise nothing


def test_a_file_that_fits_two_clients_or_isnt_a_form(checkins) -> None:  # type: ignore[no-untyped-def]
    crm = checkins.reports.crm
    crm.add("Alex Miller", stage="paying")
    crm.add("Alex Reed", stage="paying")
    (checkins.folder / "Check-in - Alex.csv").write_text(HEAD + "3/14/2027 19:00:00,3,1,1,5,knee,\n", "utf-8")
    (checkins.folder / "prices.csv").write_text("item,cost\nmat,20\n", "utf-8")
    out = checkins.summary()
    assert all(c["checked_in"] is None and c["look_at"] == [] for c in out["clients"])
    assert len(out["problems"]) == 2


def test_the_card_gets_answers_and_a_form_link(checkins) -> None:  # type: ignore[no-untyped-def]
    crm = checkins.reports.crm
    alex = crm.add("Alex Miller", stage="paying")["id"]
    lead = crm.add("Pat Lead")["id"]
    link = "https://docs.google.com/forms/d/e/abc-123/viewform"
    for bad in ("see " + link, "https://evil.example/forms/x", "javascript:alert(1)", ""):
        assert not checkins.keep_form(alex, bad)
    assert not checkins.keep_form(999, link)
    first = next(c for c in checkins.decorate(crm.board())["clients"] if c["id"] == alex)
    assert first["form"] == "" and "Google Form link" in first["checkin"]
    assert checkins.keep_form(alex, f" {link} ")
    (checkins.folder / "alex.csv").write_text(HEAD + "3/14/2027 19:00:00,3,2,4,2,left knee,\n", "utf-8")
    shown = {c["id"]: c for c in checkins.decorate(crm.board())["clients"]}
    assert shown[alex]["form"] == link
    assert shown[alex]["checkin"].startswith("Look at: pain or soreness noted, energy 2 of 5.\nChecked in Mar 14. ")
    assert "pain: left knee" in shown[alex]["checkin"]
    assert "checkin" not in shown[lead] and "checkin" not in crm.board()["clients"][0]  # the model's board stays bare
    crm.remove(lead)
    crm.remove(alex)
    crm.add("Sam Ortiz", stage="trial")  # a reused id must not inherit the old link
    assert checkins.decorate(crm.board())["clients"][0]["form"] == ""


async def test_instant_and_tool_are_for_owner_only(checkins) -> None:  # type: ignore[no-untyped-def]
    assert await checkins.instant("how are my client check-ins?", person=False) is None
    assert (await checkins.instant("which clients need attention", True))[1] == "client_checkins"
    assert "linear scales" in (await checkins.instant("what are the check-in form questions?", True))[0]
    assert await checkins.instant("check in with Sam tomorrow", True) is None
    registry = ToolRegistry()
    register_client_checkin_tools(registry, checkins)
    tool = registry.get("client_checkins")
    assert is_untrusted("client_checkins", tool) and not tool.skill_callable
    refused = await registry.execute("client_checkins", {}, ToolContext(source="scheduler"))
    assert "only read" in refused.content


def test_another_alexs_file_is_not_filed_under_this_one(checkins) -> None:  # type: ignore[no-untyped-def]
    checkins.reports.crm.add("Alex Smith", stage="paying")
    (checkins.folder / "Check-in - Alex Jones.csv").write_text(HEAD + "3/14/2027 19:00:00,3,1,1,5,knee,\n", "utf-8")
    out = checkins.summary()
    assert out["clients"][0]["checked_in"] is None and len(out["problems"]) == 1
    (checkins.folder / "Check-in - Alex (Responses) - Form Responses 1.csv").write_text(
        HEAD + "3/14/2027 19:00:00,3,4,4,2,no,\n", "utf-8")
    assert checkins.summary()["clients"][0]["checked_in"] == "2027-03-14"


def test_a_one_word_name_does_not_take_another_persons_file() -> None:
    from basil.cos.clientcheckins import _first_name_only, _tokens

    assert not _first_name_only(_tokens("Check-in - Alex Jones"), _tokens("Alex"))
    assert _first_name_only(_tokens("Check-in - Alex"), _tokens("Alex"))
