"""Testimonials: milestones, drafts the user sends himself, permission that new words never inherit."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from basil.brain.taint import is_untrusted
from basil.cos.clientreport import ClientReports
from basil.cos.crm import ClientCRM
from basil.cos.testimonials import Testimonials as Store, register_testimonial_tools
from basil.skills.registry import ToolContext, ToolRegistry

NOW = datetime(2027, 3, 15, 9, 0, tzinfo=ZoneInfo("America/Chicago"))


@pytest.fixture
def store(db, clock):  # type: ignore[no-untyped-def]
    clock.freeze(NOW)
    return Store(db, clock, ClientReports(db, clock, ClientCRM(db, clock)))


async def test_milestones_and_the_draft(store, db) -> None:  # type: ignore[no-untyped-def]
    crm = store.reports.crm
    alex = crm.add("Alex Miller", stage="paying")["id"]
    new = crm.add("Sam Ortiz", stage="paying")["id"]
    crm.add("Jo Park", stage="alumni")
    crm.add("Pat Lead")
    crm.update(alex, start_date="2027-01-04")
    crm.update(new, start_date="2027-03-01")
    db.execute("INSERT INTO gym_sessions(client, started_at, ended_at, status, notes) VALUES(?,?,?,?,?)",
               ("Alex Miller", NOW.timestamp() - 7200, NOW.timestamp() - 3600, "completed", ""))
    due = {d["name"]: d for d in store.due()}
    assert set(due) == {"Alex Miller", "Jo Park"} and due["Alex Miller"]["why"] == "10 weeks as a client"
    assert due["Alex Miller"]["draft"].startswith(
        "Hi Alex. It's been 10 weeks since you started and you've logged 1 session. Would you")
    assert due["Jo Park"]["draft"].startswith("Hi Jo. Would you")
    assert (await store.instant("I asked Alex for a testimonial.", True))[0] == \
        "Noted: you asked Alex Miller for a testimonial."
    assert [d["name"] for d in store.due()] == ["Jo Park"]
    assert (await store.instant("show my testimonials", True))[0] == \
        "0 saved, 0 you may publish. Waiting on Alex Miller."


async def test_permission_belongs_to_the_words(store) -> None:  # type: ignore[no-untyped-def]
    store.reports.crm.add("Alex Miller", stage="paying")
    assert store.save("alex", "Great coach.")["permission"] == "unclear"
    assert store.save("alex", permission="yes")["words"] == "Great coach."
    assert store.save("alex", "Great coach.")["permission"] == "yes"
    assert store.save("alex", "Different words.")["permission"] == "unclear"
    with pytest.raises(ValueError):
        store.save("nobody", "x")
    with pytest.raises(ValueError):
        store.save("alex", permission="sure")
    store.save("alex", permission="yes")
    line = (await store.instant("list testimonials", True))[0]
    assert line == "1 saved, 1 you may publish: Alex Miller." and "Different" not in line


async def test_referral_ask_is_drafted_once(store) -> None:  # type: ignore[no-untyped-def]
    crm = store.reports.crm
    alex = crm.add("Alex Miller", stage="paying")["id"]
    crm.add("Pat Lead")
    crm.update(alex, start_date="2027-01-04")
    said = (await store.instant("Who should I ask for a referral?", True))[0]
    assert said.startswith("Alex Miller, 10 weeks as a client. A draft for Alex Miller: Hi Alex.")
    assert "send them my way" in said and "Pat" not in said
    assert (await store.instant("I asked Alex for a referral", True))[0] == \
        "Noted: you asked Alex Miller for a referral."
    assert (await store.instant("I've asked Alex for a referral", True))[0] == \
        "I already have your referral ask to Alex Miller, on 2027-03-15."
    assert store.referrals_due() == [] and [d["name"] for d in store.due()] == ["Alex Miller"]
    assert (await store.instant("any referrals due?", True))[0] == "Nobody new is at a referral milestone."
    assert await store.instant("who should I ask for a referral?", False) is None


async def test_only_owner_reads_or_saves(store) -> None:  # type: ignore[no-untyped-def]
    assert await store.instant("who should I ask for a testimonial?", person=False) is None
    registry = ToolRegistry()
    register_testimonial_tools(registry, store)
    assert is_untrusted("testimonials", registry.get("testimonials"))
    for name, args in (("testimonials", {}), ("testimonial_save", {"name": "Alex"}),
                       ("referral_asked", {"name": "Alex"})):
        assert not registry.get(name).skill_callable
        assert "only" in (await registry.execute(name, args, ToolContext(source="scheduler"))).content


def test_part_of_a_name_is_nobody_for_a_write(db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.clientreport import ClientReports
    from basil.cos.crm import ClientCRM
    from basil.cos.testimonials import Testimonials

    crm = ClientCRM(db, clock)
    crm.add("Joanna Reed", stage="paying")
    book = Testimonials(db, clock, ClientReports(db, clock, crm))
    for write in (lambda: book.referral_asked("Ann"), lambda: book.save("Ann", words="great")):
        with pytest.raises(ValueError):
            write()
    assert book.referral_asked("Joanna")[0]["name"] == "Joanna Reed"
