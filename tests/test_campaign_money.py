"""Campaign money log: said in a sentence, added per calendar year, one line near Franklin's $2,500."""
from __future__ import annotations

import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from basil.clock import Clock
from basil.cos.campaignmoney import CampaignMoney, parse, register_campaign_money_tools
from basil.cos.headsup_why import why
from basil.cos.scans import ScanStore
from basil.skills.registry import ToolContext, ToolRegistry


def money(db, month=12, day=5):
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, month, day, 10, tzinfo=ZoneInfo("America/Chicago")))
    return CampaignMoney(db, clock)


def test_sentences_that_log_and_ones_that_dont():
    assert parse("log a $50 campaign donation from Pat Olson.") == ("in", 5000, "Pat Olson")
    assert parse("Basil, I spent $120.50 on yard signs for the campaign") == ("out", 12050, "yard signs")
    assert parse("Mom gave $1,000 to my campaign") == ("in", 100000, "Mom")
    assert parse("record 300 dollars campaign bill for the printer") == ("owed", 30000, "the printer")
    for other in ("log 3 doors knocked", "I spent $40 on gas", "log a $50 donation", "Pat gave $20 to the food bank"):
        assert parse(other) is None


async def test_totals_by_year_and_the_line_only_near_the_threshold(db):
    m = money(db)
    m.add("in", 150000, "me")
    m.add("in", 99999, "old", day="2025-03-01")  # another year never counts toward this one
    assert m.heads_up() == []  # $1,500: nothing to say
    said = await m.instant("I spent $500 on yard signs for the campaign", True)
    assert said[0] == ("Logged $500 spent. Campaign money 2026: $1,500 raised, $500 spent; together $2,000, $500 "
                       "under the $2,500 a year the state's report exemption covers.")
    near = m.heads_up()[0]
    assert near["key"] == "cmoney:near:2026" and "$500 under the $2,500" in near["text"]
    assert "11.0104" in why(near)
    m.add("owed", 50000)
    assert m.heads_up()[0]["key"] == "cmoney:near:2026"  # exactly $2,500 does not exceed it
    m.add("owed", 1)
    over = m.heads_up()[0]
    assert over["key"] == "cmoney:over:2026" and "$2,500.01" in over["text"]
    assert m.view(2025)["total"] == 99999


async def test_only_owner_logs_or_undoes_and_anyone_can_ask(db):
    m = money(db)
    assert await m.instant("log a $50 campaign donation from Pat", False) is None
    assert (await m.instant("campaign money", False))[0] == "No campaign money logged for 2026."
    await m.instant("log a $50 campaign donation from Pat", True)
    assert (await m.instant("undo the last campaign entry", True))[0] == "Removed $50 raised from 2026-12-05."
    assert m.view()["total"] == 0 and m.undo() is None
    assert "didn't log" in (await m.instant("log 0 campaign expense", True))[0]


async def test_the_tools(db):
    m, registry = money(db), ToolRegistry()
    register_campaign_money_tools(registry, m)
    ok = (await registry.execute("log_campaign_money", {"kind": "out", "amount": 19.99}, ToolContext())).data
    assert ok["total"] == 1999
    bad = (await registry.execute("log_campaign_money", {"kind": "gift", "amount": 5}, ToolContext())).data
    assert "kind is" in bad["error"]
    assert (await registry.execute("campaign_money", {}, ToolContext())).data["rule"].startswith("Fr. Stat.")


async def test_a_scanned_receipt_is_logged_once_from_its_labeled_total(db, tmp_path):
    m = money(db)
    m.scans = ScanStore(tmp_path, m.clock)
    say = "log that receipt for the campaign"
    assert "no page scanned" in (await m.instant(say, True))[0]
    meta = m.scans.save(b"\xff\xd8\xff" + b"0" * 20, "Print Shop receipt\nSubtotal $80.00\nTotal $84.40")
    assert await m.instant(say, False) is None
    assert (await m.instant(say, True))[0].startswith("Logged $84.40 spent from the receipt you scanned.")
    assert "already in" in (await m.instant(say, True))[0] and m.view()["total"] == 8440
    old = time.time() - 2 * 86400
    os.utime(m.scans.dir / meta["name"], (old, old))
    assert "no page scanned" in (await m.instant(say, True))[0]


async def test_a_paid_bill_counts_once_when_owner_says_so_and_undo_puts_it_back(db):
    m = money(db)
    await m.instant("log a $1,300 campaign bill for the printer", True)
    said = (await m.instant("I spent $1,300 on signs for the campaign", True))[0]
    assert "$1,300 bill from Dec 5 (the printer) is still logged as owed" in said and "counted twice" in said
    assert await m.instant("that paid the campaign bill", False) is None
    done = (await m.instant("Yes, that paid the campaign bill.", True))[0]
    assert done.startswith("Marked the $1,300 bill from Dec 5 (the printer) paid") and m.view()["total"] == 130000
    assert [e["kind"] for e in m.view()["entries"]] == ["settled", "out"] and m.heads_up() == []
    assert "changed nothing" in (await m.instant("that paid the campaign bill", True))[0]
    await m.instant("undo the last campaign entry", True)
    assert m.view()["totals"] == {"in": 0, "out": 0, "owed": 130000}


async def test_no_question_without_a_matching_open_bill(db):
    m = money(db)
    m.add("owed", 5000, day="2025-12-30")  # last year's total is never changed by this year's payment
    m.add("owed", 7000)
    assert "may_double" not in m.add("out", 5000)
    assert "may_double" in m.add("out", 7000)
    m.settle()
    assert "may_double" not in m.add("out", 7000)  # that bill is already paid
