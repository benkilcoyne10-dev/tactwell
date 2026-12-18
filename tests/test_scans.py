"""Scan with the tablet, extraction core: kind, dates, due date, amounts and total from a page's text."""
from __future__ import annotations

from basil.cos.scans import amounts_in, dates_in, kind_of, parse, register_scan_tools
from basil.skills.registry import ToolRegistry

BILL = """Acme Public Service
Account Number 1234-5678
Statement Date: 11/20/2026
Amount Due: $142.37
Due Date: December 10, 2026
Previous balance $120.00
"""

RECEIPT = """Fleet Farm Springfield
11/27/26 2:14 PM
Shovel        $34.99
Ice melt      $12.49
Subtotal      $47.48
Tax $2.61
Total $50.09
VISA ****
Thank you for shopping
"""

FORM = """Declaration of Membership EL-162
Print name ____________
Signature ____________
Must be filed by
Jan 5, 2027 5:00 PM
"""


def test_bill() -> None:
    p = parse(BILL)
    assert p["kind"] == "bill" and p["from"] == "Acme Public Service"
    assert p["dates"] == ["2026-11-20", "2026-12-10"] and p["due"] == "2026-12-10"
    assert p["total"] == 142.37 and p["amounts"] == [142.37, 120.0]


def test_receipt_total_not_subtotal() -> None:
    p = parse(RECEIPT)
    assert p["kind"] == "receipt" and p["dates"] == ["2026-11-27"] and p["due"] is None
    assert p["total"] == 50.09 and 47.48 in p["amounts"]


def test_form_due_on_the_next_line() -> None:
    p = parse(FORM)
    assert p["kind"] == "form" and p["due"] == "2027-01-05" and p["total"] is None and p["amounts"] == []


def test_never_guesses() -> None:
    p = parse("Hi the user, great to meet you at the Y. See you around!")
    assert p == {"kind": "letter", "from": "Hi the user, great to meet you at the Y. See you around!", "dates": [],
                 "due": None, "amounts": [], "total": None}
    assert dates_in("13/45/2026 and 2026-02-30") == []  # impossible dates are dropped
    assert parse("") ["from"] == ""


def test_pieces() -> None:
    assert [d for _, d in dates_in("on 2026-12-01, then 12/15/2026, then Sept. 3rd, 2027")] == [
        "2026-12-01", "2026-12-15", "2027-09-03"]
    assert [a for _, a in amounts_in("$1,250.00 and $ 9 and $3.5")] == [1250.0, 9.0, 3.0]
    assert kind_of("Form W-2 Wage and Tax Statement") == "tax form"


def test_store_files_by_date_and_kind(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from datetime import datetime

    import pytest

    from basil.cos.scans import ScanStore, summary

    class Clock:
        def now(self):  # type: ignore[no-untyped-def]
            return datetime(2026, 12, 1, 9, 0)

    store = ScanStore(tmp_path, Clock())
    jpg = b"\xff\xd8\xff\xe0" + b"0" * 100
    a = store.save(jpg, BILL)
    b = store.save(jpg, BILL)
    assert a["name"] == "2026-12-01_bill_1.jpg" and b["name"] == "2026-12-01_bill_2.jpg"
    assert "same_as" not in a and b["same_as"] == a["name"]  # the same bytes: said once, both kept
    assert "same as" not in summary(a) and summary(b).endswith("It's the same file as one I filed Tue Dec 1.")
    assert (tmp_path / "scans" / "2026-12-01_bill_1.jpg").read_bytes() == jpg
    listed = store.list()
    assert [m["name"] for m in listed] == ["2026-12-01_bill_2.jpg", "2026-12-01_bill_1.jpg"]
    assert listed[0]["due"] == "2026-12-10" and "text" not in listed[0]
    with pytest.raises(ValueError):
        store.save(b"MZ\x90\x00 not an image", BILL)  # checked by its bytes, not trusted
    with pytest.raises(ValueError):
        store.save(b"", BILL)
    assert "same_as" not in store.save(jpg + b"1", BILL)


async def test_tool_registered() -> None:
    reg = ToolRegistry()
    register_scan_tools(reg)
    tool = reg.get("scan_extract")
    out = await tool.handler({"text": BILL}, None)
    assert out["due"] == "2026-12-10" and out["total"] == 142.37


def test_the_total_is_not_the_old_balance_or_the_tax() -> None:
    assert parse("Previous Balance $50.00\nAmount Due $142.10")["total"] == 142.10
    assert parse("Total Tax $2.09\nTotal $40.09")["total"] == 40.09
