"""Petition page check: the line rules, the mocked vision read, and that no signer's details come back or are kept."""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from basil.cos.petition import READ_SCHEMA, PetitionCheck, assess

TODAY = date(2026, 12, 12)
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def line(n, **over):
    row = {"line": n, "signature": True, "printed_name": f"Signer {n}", "address": f"{n} Elm St",
           "municipality": "City of Springfield", "date": "2026-12-05", "date_unclear": False, "crossed_out": False}
    return {**row, **over}


def page(*rows, signed=True, on="2026-12-10"):
    return {"readable": True, "lines": list(rows), "circulator_signed": signed, "circulator_date": on}


def test_complete_lines_count_and_blank_lines_are_ignored():
    blank = line(3, signature=False, printed_name="", address="", municipality="", date="")
    out = assess(page(line(1), line(2), blank), TODAY)
    assert out["countable"] == 2 and out["signed_lines"] == 2 and not out["fix"] and not out["ask"]
    assert out["certified"] and out["page"] == [] and out["text"] == "2 of 2 lines look complete."


def test_each_problem_is_named_by_line_number():
    out = assess(page(
        line(1, signature=False), line(2, printed_name=""), line(3, address=""), line(4, date=""),
        line(5, date_unclear=True, date=""), line(6, date="2026-11-30"), line(7, date="2026-12-20"),
        line(8, date="2026-12-11"), line(9, date="Dec 5"), line(10)), TODAY)
    why = {f["line"]: f["problems"] for f in out["fix"]}
    assert why == {1: ["no signature"], 2: ["no printed name"], 3: ["no address"], 4: ["no date"],
                   5: ["date can't be read"], 6: ["dated before circulation opened Dec 1"],
                   7: ["dated in the future"], 8: ["dated after the circulator signed"], 9: ["date can't be read"]}
    assert out["countable"] == 1 and out["signed_lines"] == 10
    assert out["text"] == "1 of 10 lines look complete; fix lines 1, 2, 3, 4, 5, 6, 7, 8, 9."


def test_a_repeat_signer_counts_once_and_a_bad_first_line_does_not_use_up_the_name():
    twin = {"printed_name": "Pat Doe", "address": "4 Oak Ave."}
    out = assess(page(line(1, **twin, date=""), line(2, **twin), line(3, printed_name="pat doe",
                                                                      address="4 oak ave")), TODAY)
    assert out["countable"] == 1
    assert out["fix"] == [{"line": 1, "problems": ["no date"]}, {"line": 3, "problems": ["same signer as line 2"]}]


def test_doubtful_lines_go_to_the_clerk_and_are_not_counted():
    out = assess(page(line(1, municipality=""), line(2, crossed_out=True), line(3)), TODAY)
    assert out["countable"] == 1
    assert [a["line"] for a in out["ask"]] == [1, 2] and out["text"].endswith("ask the clerk about 1, 2.")


@pytest.mark.parametrize("signed,on", [(False, ""), (True, ""), (False, "2026-12-10"), (True, "12/10")])
def test_an_unfinished_certification_is_said_up_front(signed, on):
    out = assess(page(line(1), signed=signed, on=on), TODAY)
    assert not out["certified"] and "no line counts" in out["page"][0] and out["countable"] == 1


class Messages:
    def __init__(self, reply, stop="end_turn"):
        self.reply, self.stop, self.calls = reply, stop, []

    async def create(self, **kw):
        self.calls.append(kw)
        text = self.reply if isinstance(self.reply, str) else json.dumps(self.reply)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason=self.stop,
                               model="claude-opus-5-5", usage={"input_tokens": 10})


def checker(messages, cost=0.0213):
    ledger = SimpleNamespace(record=lambda *a: cost)
    analyzer = SimpleNamespace(client=SimpleNamespace(messages=messages), model="claude-opus-5-5", ledger=ledger)
    return PetitionCheck(analyzer, SimpleNamespace(now=lambda: datetime(2026, 12, 12, 9)))


async def test_a_check_sends_the_photo_once_and_returns_no_signer_details():
    messages = Messages(page(line(1, printed_name="Dana Private", address="9 Secret Rd"), line(2, date="")))
    out = await checker(messages).check(PNG)
    assert len(messages.calls) == 1
    content = messages.calls[0]["messages"][0]["content"]
    assert content[0]["type"] == "image" and messages.calls[0]["output_config"]["format"]["schema"] == READ_SCHEMA
    assert "tools" not in messages.calls[0]
    assert out["countable"] == 1 and out["cost"] == 0.0213
    said = json.dumps(out)
    assert "Dana" not in said and "Secret" not in said and "Elm" not in said


@pytest.mark.parametrize("reply,stop", [("Dana Private, no JSON", "end_turn"), ('{"lines": [', "max_tokens"),
                                        ("{}", "refusal"), ("{Dana Private}", "end_turn")])
async def test_a_bad_reply_never_quotes_the_page(reply, stop):
    with pytest.raises(ValueError) as err:
        await checker(Messages(reply, stop)).check(PNG)
    assert "Dana" not in str(err.value) and "couldn't be read" in str(err.value)


async def test_an_unreadable_photo_says_how_to_retake_it_and_still_shows_the_cost():
    out = await checker(Messages({"readable": False, "lines": [], "circulator_signed": False,
                                  "circulator_date": ""})).check(PNG)
    assert not out["readable"] and out["countable"] == 0 and out["cost"] == 0.0213 and "flat" in out["text"]


def test_nothing_is_saved_and_no_tool_reaches_it():
    root = Path(__file__).resolve().parent.parent / "basil"
    source = (root / "cos" / "petition.py").read_text(encoding="utf-8")
    for write in ("write_bytes", "write_text", "open(", "set_setting", "logging", "print(", "Tool("):
        assert write not in source
    assert not [p.name for p in (root / "tools").glob("*.py") if "petition" in p.read_text(encoding="utf-8").lower()]


async def test_the_endpoint(settings, clock):
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    unread = {"readable": False, "lines": [], "circulator_signed": False, "circulator_date": ""}
    basil.thermostat.analyzer = SimpleNamespace(client=SimpleNamespace(messages=Messages(unread)),
                                                model="claude-opus-5-5", ledger=None)  # before the app reads it
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        assert (await client.post("/api/candidacy/petition-check", data=b"")).status == 400
        assert (await client.post("/api/candidacy/petition-check", data=b"not a photo")).status == 400
        res = await client.post("/api/candidacy/petition-check", data=PNG)
        assert res.status == 200 and (await res.json())["readable"] is False
        assert basil.candidacy.kit()["collected"] == 0  # checking never adds to the tracker
    finally:
        await client.close()
        await basil.stop()
