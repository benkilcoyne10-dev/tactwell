"""Bill checker (D24-2): a medical bill beside the insurer's explanation of benefits. The lines read must add up to
each printed total before anything is flagged; only what arithmetic and a line match prove is flagged, each with its
line numbers; the letter and the call points come from a template, the model may only reword the letter, and
nothing is sent or kept. Off unless BASIL_BILL_CHECK=on. Every case is invented (tests/billcheck_cases.py)."""
from __future__ import annotations

import base64
import io
import json
import re
import socket
from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from basil import packs
from basil.cos import billcheck as bc
from tests.billcheck_cases import CASES, CLEAN_EOB, CLEAN_EOB_TOTAL, CLEAN_ROWS, bill, eob_csv

DAY = date(2026, 12, 17)
KINDS = {"same_charge_twice", "sum_does_not_add_up", "billed_more_than_owed", "missing_from_insurer"}


def run(bill_text: str, eob_text: str | None, name: str = "bill.txt", eob_name: str = "eob.txt") -> dict[str, Any]:
    b = bc.parse("bill", bill_text, name)
    e = bc.parse("eob", eob_text, eob_name) if eob_text is not None else None
    return bc.check(b, e, DAY)


def pdf(lines: list[str]) -> bytes:
    """A one-page PDF with real text, written by hand (as tests/test_pack_docs_in.py does)."""
    text = "BT /F1 10 Tf 40 760 Td " + " ".join(
        f"({line.replace('(', '').replace(')', '')}) Tj 0 -14 Td" for line in lines) + " ET"
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
               b"/Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length %d >>\nstream\n%s\nendstream" % (len(text), text.encode()),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = io.BytesIO(b"%PDF-1.4\n"), []
    out.seek(0, 2)
    for i, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n%s\nendobj\n" % (i, body))
    start = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    out.write(b"".join(b"%010d 00000 n \n" % o for o in offsets))
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start))
    return out.getvalue()


# ---------------------------------------------------------------------------------------------- money
@pytest.mark.parametrize("text, want", [
    ("$1,234.50", 123450), ("180.00", 18000), ("$0.00", 0), ("(12.00)", -1200), ("-$12.00", -1200),
    ("$-12.00", -1200), ("12.5", 1250), ("$180", 18000), ("15.00CR", -1500), ("150.00USD", 15000), (".50", 50),
    ("1.005", None), ("12,00", None), ("abc", None), ("", None), ("$", None), ("1,23.00", None),
])
def test_money_is_whole_cents_and_never_guessed(text: str, want: int | None) -> None:
    assert bc.cents(text) == want


def test_a_float_is_never_taken_as_money_and_cents_print_back() -> None:
    assert bc.cents(0.1 + 0.2) is None and bc.cents(True) is None
    assert bc.money(123450) == "$1,234.50" and bc.money(-5) == "-$0.05" and bc.money(0) == "$0.00"
    assert bc.day("11/04/2026") == "2026-11-04" == bc.day("2026-11-04") == bc.day("11/4/26")
    assert bc.day("02/30/2026") == "" and bc.day("13/01/2026") == ""


# ---------------------------------------------------------------------------------------------- the cases
@pytest.mark.parametrize("name", sorted(CASES))
def test_each_invented_case_finds_exactly_what_it_should(name: str) -> None:
    bill_text, eob_text, want = CASES[name]
    out = run(bill_text, eob_text)
    assert out["adds_up"] is want["adds_up"], (name, out["stopped"], out["totals"])
    got = [(f["kind"], f["bill_lines"], f["eob_lines"]) for f in out["flags"]]
    assert got == want["kinds"], (name, got)
    if "difference" in want:
        assert any(t["difference"] == want["difference"] for t in out["totals"]), out["totals"]
    if want.get("unread_row"):
        assert "weren't understood" in out["stopped"] and "20 dollars" in out["stopped"]
    if want.get("renumbered"):
        assert [x["no"] for x in out["bill"]["lines"]] == [1, 2, 3] and any("order they were read" in n for n in out["bill"]["notes"])


def test_when_the_lines_do_not_add_up_the_difference_is_shown_and_nothing_else_is_flagged() -> None:
    out = run(*CASES["bill_does_not_add_up"][:2])
    assert out["flags"] == [] and out["letter"] == "" and out["call_points"] == [] and not out["adds_up"]
    assert "$270.00" in out["stopped"] and "$290.00" in out["stopped"] and "$20.00" in out["stopped"]
    assert "nothing else is flagged" in out["stopped"]
    assert len(out["side_by_side"]) == 4  # the lines are still shown, side by side, to check by eye
    row = next(t for t in out["totals"] if t["paper"] == "bill")
    assert (row["read"], row["printed"], row["difference"], row["adds_up"]) == (27000, 29000, 2000, False)


def test_a_paper_with_no_printed_total_flags_nothing() -> None:
    out = run(*CASES["no_printed_total"][:2])
    assert out["flags"] == [] and "printed total" in out["stopped"]
    out = run(*CASES["eob_without_totals"][:2])
    assert out["flags"] == [] and "No printed total was found on the insurer's paper" in out["stopped"]


def test_every_flag_carries_the_line_numbers_it_rests_on_and_the_letter_quotes_them() -> None:
    seen: set[str] = set()
    for name, (bill_text, eob_text, _) in CASES.items():
        out = run(bill_text, eob_text)
        for f in out["flags"]:
            seen.add(f["kind"])
            assert f["kind"] in KINDS and (f["bill_lines"] or f["eob_lines"]), (name, f)
            nos = {x["no"] for x in out["bill"]["lines"]}
            assert set(f["bill_lines"]) <= nos, (name, f)
            if out["eob"]:
                assert set(f["eob_lines"]) <= {x["no"] for x in out["eob"]["lines"]}
            assert re.search(r"\blines? \d", f["says"]), f["says"]
            assert f["says"] in out["letter"], name
            label = bc._lines_label(f["bill_lines"])
            assert label in out["call_points"][1], (name, label)
        if out["flags"]:
            assert len(out["call_points"]) == 3
    assert seen == KINDS  # the cases cover all four kinds


def test_the_letter_claims_no_rule_gives_no_advice_and_asks_for_a_corrected_bill() -> None:
    for name, (bill_text, eob_text, _) in CASES.items():
        out = run(bill_text, eob_text)
        for text in [out["letter"], *out["call_points"], *(f["says"] for f in out["flags"]), out["stopped"],
                     *out["not_compared"]]:
            assert not bc.NEVER.search(text), (name, bc.NEVER.search(text), text)
        if out["letter"]:
            assert "corrected bill, or a written explanation" in out["letter"]
            assert out["letter"].startswith("2026-12-17") and "[Your name]" in out["letter"]
        assert "not medical, legal or billing advice" in out["not_advice"]


def test_a_clean_pair_writes_no_letter() -> None:
    out = run(*CASES["clean_pair"][:2])
    assert out["adds_up"] and out["flags"] == [] and out["letter"] == "" and "no letter" in out["nothing_found"]


def test_the_total_owed_is_compared_only_when_both_papers_list_the_same_services() -> None:
    out = run(bill(CLEAN_ROWS + "4 11/05/2026 99000 Specimen handling $15.00\n", "$265.00", "Amount due $95.00\n"),
              eob_csv(CLEAN_EOB, CLEAN_EOB_TOTAL))
    assert [f["kind"] for f in out["flags"]] == ["missing_from_insurer"]
    assert any("don't list the same services" in n for n in out["not_compared"])


def test_a_charge_that_differs_is_shown_side_by_side_but_not_flagged() -> None:
    out = run(bill(CLEAN_ROWS.replace("$80.00", "$85.00"), "$255.00"), eob_csv(CLEAN_EOB, CLEAN_EOB_TOTAL))
    assert out["flags"] == []
    assert out["side_by_side"][2]["note"].startswith("The charge differs: $85.00 on the bill, $80.00")


# ---------------------------------------------------------------------------------------------- the sample
def test_the_sample_shows_every_kind_of_flag_after_both_papers_add_up() -> None:
    out = bc.check_sample(DAY)
    assert out["adds_up"] and all(t["adds_up"] for t in out["totals"]) and len(out["totals"]) == 6
    assert [(f["id"], f["kind"], f["bill_lines"], f["eob_lines"]) for f in out["flags"]] == [
        ("F1", "same_charge_twice", [2, 3], [2]), ("F2", "sum_does_not_add_up", [5], []),
        ("F3", "billed_more_than_owed", [1], [1]), ("F4", "missing_from_insurer", [6], [])]
    assert "Placeholder Family Clinic" in out["letter"] and "Example Health Plan" in out["letter"]
    assert "XXXX-0000" in out["letter"] and "invented" in out["sample"]["about"]
    assert out["side_by_side"][2]["note"] == "The same charge as bill line 2, which the insurer's paper lists"
    assert out["side_by_side"][5]["note"] == "Not found on the insurer's paper"
    assert bc.check_sample(DAY) == out  # the same every time


def test_the_sample_is_invented_and_bundled() -> None:
    case = bc.sample()
    text = json.dumps(case)
    assert bc.SAMPLE.is_file() and bc.SAMPLE.parent.name == "data"  # packaged with basil/data/*.json
    assert "Placeholder" in text and "Example Health Plan" in text and "XXXX-0000" in text
    assert not re.search(r"\b\d{3}-\d{2}-\d{4}\b|\b\d{3}[-.]\d{3}[-.]\d{4}\b", text)  # no ID or phone numbers
    assert all(m.endswith("example.invalid") for m in re.findall(r"@([\w.-]+)", text))


# ---------------------------------------------------------------------------------------------- scans and files
def test_rows_from_a_scan_reader_give_the_same_answer_as_typed_text() -> None:
    rows = [{"line": "1", "date": "11/04/2026", "code": "99213", "description": "Office visit", "charge": "$150.00"},
            {"line": "2", "date": "11/04/2026", "code": "36415", "description": "Blood draw", "charge": "$20.00"},
            {"line": "3", "date": "11/04/2026", "code": "80053", "description": "Lab panel", "charge": "$80.00"},
            {"line": "4", "date": "11/05/2026", "code": "99000", "description": "Specimen handling", "charge": "$15.00"}]
    eob_rows = [{"line": str(i), "date": "11/04/2026", "code": c, "description": d, "billed": b, "allowed": a,
                 "plan_paid": p, "you_owe": o} for i, (c, d, b, a, p, o) in enumerate(
        [("99213", "Office visit", "$150.00", "$100.00", "$80.00", "$20.00"),
         ("36415", "Blood draw", "$20.00", "$12.00", "$12.00", "$0.00"),
         ("80053", "Lab panel", "$80.00", "$50.00", "$40.00", "$10.00")], start=1)]
    b = bc.paper_from_rows("bill", rows, {"charge": "$265.00"}, header={"provider": "Placeholder Clinic"})
    e = bc.paper_from_rows("eob", eob_rows, {"billed": "$250.00", "allowed": "$162.00", "plan_paid": "$132.00",
                                              "you_owe": "$30.00"})
    from_rows = bc.check(b, e, DAY)
    typed = run(*CASES["missing_from_insurer"][:2])
    assert [(f["kind"], f["bill_lines"]) for f in from_rows["flags"]] == [(f["kind"], f["bill_lines"]) for f in typed["flags"]]
    assert "Placeholder Clinic" in from_rows["letter"]
    floaty = bc.paper_from_rows("bill", [{"line": "1", "date": "11/04/2026", "charge": 150.0}], {"charge": "$150.00"})
    assert floaty.lines == [] and floaty.unread  # a float lost its cents already: refused, so the total won't add up
    assert not bc.check(floaty, None, DAY)["adds_up"]


def test_a_typed_pdf_is_read_on_this_pc_and_gives_the_same_flags() -> None:
    text = CASES["everything_at_once"][0]
    data = pdf(text.splitlines())
    paper = bc.read_file("bill", "bill.pdf", data)
    typed = bc.parse("bill", text, "bill.txt")
    assert [(x.no, x.amount, x.owe) for x in paper.lines] == [(x.no, x.amount, x.owe) for x in typed.lines]
    eob = bc.parse("eob", CASES["everything_at_once"][1], "eob.csv")
    assert [f["kind"] for f in bc.check(paper, eob, DAY)["flags"]] == [k for k, _, _ in CASES["everything_at_once"][2]["kinds"]]


def test_a_photo_or_a_scan_is_not_read_here_and_flags_nothing() -> None:
    paper = bc.read_file("bill", "bill.jpg", b"\xff\xd8\xff\xe0 not really a photo")
    out = bc.check(paper, None, DAY)
    assert paper.lines == [] and "picture" in paper.notes[0] and out["flags"] == [] and not out["adds_up"]


def test_base64_csv_and_rows_all_come_in_through_one_plain_interface() -> None:
    raw = CASES["bom_csv_bill"][0].encode("utf-8")
    p = bc.paper_in("bill", {"name": "bill.csv", "data": base64.b64encode(raw).decode()})
    assert p is not None and [x.amount for x in p.lines] == [15000] and p.totals == {"amount": 15000}
    assert bc.paper_in("eob", None) is None and bc.paper_in("eob", {}) is None
    with pytest.raises(ValueError):
        bc.paper_in("bill", {"data": "not base64!"})
    with pytest.raises(ValueError):
        bc.paper_in("bill", "text")


# ---------------------------------------------------------------------------------------------- the model
class Model:
    """The model on this PC, faked: answers with what it was told to, and keeps what it was shown."""

    def __init__(self, answer: Any) -> None:
        self.answer, self.seen = answer, []

    async def ready(self) -> bool:
        return True

    async def complete(self, system: str, user: str, max_tokens: int = 400, **_: Any) -> str:
        self.seen.append((system, user))
        return self.answer(user) if callable(self.answer) else self.answer


def brain(local: Any) -> Any:
    return SimpleNamespace(local=local, available=False, mode=lambda: "local", background_mode=lambda: "local",
                           is_offline=lambda: False, claude_fallback=lambda: False)


async def test_the_model_may_only_reword_the_letter_and_keeps_every_number() -> None:
    out = bc.check_sample(DAY)
    kind = Model(lambda letter: letter.replace("Hello,", "Hello, and thank you for reading this,"))
    worded = await bc.word_with_model(brain(kind), out)
    assert worded["wording"] == "local" and "thank you for reading this" in worded["letter"]
    assert worded["flags"] == out["flags"] and worded["totals"] == out["totals"]  # sums and flags are untouched
    assert kind.seen and kind.seen[0][1] == out["letter"]  # it was shown only the finished letter


@pytest.mark.parametrize("answer, why", [
    (lambda t: t.replace("$10.00", "$11.00"), "a number the papers don't show"),
    (lambda t: t.replace("line 6", "line"), "left out a number"),
    (lambda t: t + "\nBy law you must fix this.", "used the word"),
    (lambda t: t + "\nThis is fraud.", "used the word"),
    ("", "No model reworded it"),  # an empty answer is no answer
])
async def test_a_model_wording_that_changes_a_number_or_claims_a_rule_is_not_used(answer: Any, why: str) -> None:
    out = bc.check_sample(DAY)
    worded = await bc.word_with_model(brain(Model(answer)), out)
    assert worded["wording"] == "template" and worded["letter"] == out["letter"] and why in worded["wording_note"]
    assert bc.wording_problem("   ", out["letter"]) == "it was empty"


async def test_with_the_model_off_the_plain_letter_is_written() -> None:
    out = bc.check_sample(DAY)
    worded = await bc.word_with_model(None, out)
    assert worded["letter"] == out["letter"] and worded["wording"] == "template" and "No model" in worded["wording_note"]
    stopped = run(*CASES["bill_does_not_add_up"][:2])
    model = Model("never asked")
    assert await bc.word_with_model(brain(model), stopped) == stopped and model.seen == []  # no letter, no model


# ---------------------------------------------------------------------------------------------- routes and the switch
async def client_for(basil: Any) -> TestClient:
    app = web.Application()
    bc.install(app, basil)
    client = TestClient(TestServer(app))
    await client.start_server()
    return client


def no_network(monkeypatch: Any) -> list[Any]:
    lookups: list[Any] = []
    real = socket.socket.connect

    def connect(self: Any, address: Any) -> Any:
        if not (isinstance(address, tuple) and str(address[0]).startswith("127.")):
            lookups.append(address)
        return real(self, address)
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: lookups.append(a) or [])
    return lookups


async def test_off_every_route_is_404_and_switching_on_needs_no_restart(monkeypatch: Any) -> None:
    monkeypatch.delenv(bc.ENV, raising=False)
    client = await client_for(SimpleNamespace(clock=None, brain=None))
    try:
        assert (await client.get("/api/bill-check")).status == 404
        assert (await client.get("/api/bill-check/sample")).status == 404
        assert (await client.post("/api/bill-check", json={"bill": {"text": "x"}})).status == 404
        monkeypatch.setenv(bc.ENV, "on")
        assert (await client.get("/api/bill-check")).status == 200
    finally:
        await client.close()


async def test_on_the_sample_and_a_typed_check_run_with_zero_outbound_calls(monkeypatch: Any) -> None:
    monkeypatch.setenv(bc.ENV, "on")
    clock = SimpleNamespace(now=lambda: SimpleNamespace(date=lambda: DAY))
    client = await client_for(SimpleNamespace(clock=clock, brain=None))
    try:
        lookups = no_network(monkeypatch)
        r = await client.get("/api/bill-check/sample")
        body = await r.json()
        assert r.status == 200 and len(body["flags"]) == 4 and body["letter"].startswith("2026-12-17")
        bill_text, eob_text, want = CASES["everything_at_once"]
        r = await client.post("/api/bill-check", json={"bill": {"name": "bill.txt", "text": bill_text},
                                                        "eob": {"name": "eob.csv", "text": eob_text},
                                                        "wording": "model"})
        body = await r.json()
        assert r.status == 200 and [f["kind"] for f in body["flags"]] == [k for k, _, _ in want["kinds"]]
        assert body["wording"] == "template"  # no model here: the plain letter
        assert (await client.post("/api/bill-check", json={"eob": {"text": eob_text}})).status == 422
        assert (await client.post("/api/bill-check", data=b"not json")).status == 422
        assert (await client.post("/api/bill-check", json={"bill": {"data": "%%%"}})).status == 422
        assert lookups == []  # reading, checking and the letter never left this PC
    finally:
        await client.close()


async def test_the_full_app_with_the_switch_off_is_as_before(api: Any, monkeypatch: Any) -> None:
    monkeypatch.delenv(bc.ENV, raising=False)
    flags = await (await api.get("/api/flags")).json()
    assert "bill_check" not in flags.get("cards", [])
    assert (await api.get("/api/bill-check")).status == 404
    assert (await api.get("/api/bill-check/sample")).status == 404
    monkeypatch.setenv(bc.ENV, "on")
    assert "bill_check" in (await (await api.get("/api/flags")).json())["cards"]
    assert (await api.get("/api/bill-check/sample")).status == 200


def test_the_life_admin_pack_switches_it_on_and_no_other_pack_does() -> None:
    # The owner's call (Dec 17): the bill checker is part of Life admin.
    assert [k for k, p in packs.PACKS.items() if bc.ENV in p["flags"]] == ["life_admin"]
    assert packs.FEATURES[bc.ENV] == ("Bill checker", "")  # read on each request: never asks for a restart
    assert not packs.wired_at_start(bc.ENV)
    env: dict[str, str] = {}
    packs.apply_env(["life_admin"], env)
    assert bc.enabled(env)
    packs.apply_env(["home_voice", "fitness"], env)  # Life admin taken back: off again
    assert not bc.enabled(env)
    env = {bc.ENV: "off"}
    packs.apply_env(["life_admin"], env)  # the owner's own "off" in .env is never touched
    assert not bc.enabled(env)
    assert not bc.enabled({})
    assert bc.enabled({bc.ENV: "on"}) and not bc.enabled({bc.ENV: "off"})


def test_a_file_too_big_is_refused_before_it_is_read(monkeypatch: Any) -> None:
    monkeypatch.setattr(bc, "MAX_BYTES", 10)
    with pytest.raises(ValueError, match="9 MB"):
        bc.paper_in("bill", {"name": "bill.csv", "data": base64.b64encode(b"x" * 11).decode()})
    big = bc.parse("bill", "\n".join(f"{i} 11/04/2026 99213 Visit $1.00" for i in range(1, 450)) + "\nTotal $449.00")
    assert big.lines == [] and not bc.check(big, None, DAY)["adds_up"]  # past 400 lines it isn't one bill
