"""Bills and subscriptions radar: recurring charges from receipt mail; renewals on key dates once."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from basil.app import BasilApp
from basil.clock import Clock
from basil.cos.keydates import KeyDates
from basil.cos.subscriptions import SEEN, Subscriptions, parse_charge, recurring

CHI = ZoneInfo("America/Chicago")
TODAY = date(2026, 12, 3)


def mail(i: str, sender: str, day: str, amount: str, subject: str = "Your receipt") -> dict[str, Any]:
    return {"id": i, "from": f"{sender} <billing@example.com>", "subject": subject, "date": f"{day}T09:00:00-06:00",
            "snippet": f"Total charged: ${amount}"}


MAILS = [mail("a", "Tunes", "2026-10-15", "9.99"), mail("b", "Tunes", "2026-11-15", "11.99"),
         mail("c", "Hardware Shop", "2026-10-02", "40.00"), mail("d", "Hardware Shop", "2026-11-01", "212.50"),
         mail("e", "Domains", "2026-11-20", "21.00", "Subscription receipt")]
BODIES = {"e": "Your plan renews on November 20, 2027."}


class Mail:
    name = "google"

    async def emails(self, hours: float, limit: int, query: str) -> list[dict[str, Any]]:
        return MAILS

    async def message_text(self, msg_id: str, limit: int = 8000) -> str:
        return BODIES.get(msg_id, "")


def charges() -> list[dict[str, Any]]:
    return [c for m in MAILS if (c := parse_charge(m, BODIES.get(m["id"], ""), CHI))]


def test_only_labelled_charges_count() -> None:
    assert parse_charge(MAILS[0], "", CHI) == {"merchant": "Tunes", "amount": 9.99, "sent": "2026-10-15",
                                               "renews": "", "says_subscription": False, "monthly": True}
    assert parse_charge(mail("x", "Tunes", "2026-11-15", "9.99", "Refund receipt"), "", CHI) is None
    assert parse_charge(mail("x", "Acme Public Service", "2026-11-15", "80.00"), "", CHI) is None
    no_amount = {**MAILS[0], "snippet": "Thanks for being a member"}
    assert parse_charge(no_amount, "", CHI) is None


def test_a_rhythm_or_a_stated_renewal_makes_it_recurring() -> None:
    rows = recurring(charges(), TODAY)
    assert [(r["merchant"], r["every"], r["next"], r["before"]) for r in rows] == [
        ("Tunes", "month", "2026-12-15", 9.99), ("Domains", "year", "2027-11-20", None)]
    # two shop orders a month apart for very different amounts are two orders
    assert all(r["merchant"] != "Hardware Shop" for r in rows)
    assert [r["merchant"] for r in recurring(charges(), date(2027, 3, 1))] == ["Domains"]  # Tunes stopped


async def test_scan_answers_and_dates_a_renewal_once(db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 3, 12, 0, tzinfo=CHI))
    dates = KeyDates(tmp_path / "key_dates.yaml", clock)
    dates.path.write_text("[]", encoding="utf-8")
    subs = Subscriptions(db, clock, Mail(), dates)
    said = await subs.answer("Basil, what subscriptions do I have?")
    assert said == ("2 recurring in your receipts, $11.99 of it monthly: Tunes $11.99 a month, was $9.99, next "
                    "around Dec 15; Domains $21.00 a year, renews Nov 20, 2027.")
    assert [d["title"] for d in dates.all()] == ["Domains renews ($21.00)"]  # monthly ones aren't dated
    dates.remove("Domains renews")
    assert (await subs.scan())["added"] == 0
    assert dates.all() == []  # removed stays removed
    assert await subs.answer("what's for dinner") is None


async def test_no_gmail_says_so(db) -> None:  # type: ignore[no-untyped-def]
    subs = Subscriptions(db, Clock("America/Chicago"))
    assert "isn't connected" in (await subs.answer("what am I subscribed to?") or "")
    assert (await subs.scan())["ok"] is False


def test_a_notice_a_month_ahead_of_a_yearly_renewal_is_not_monthly() -> None:
    notice = {"from": "Club <billing@example.com>", "subject": "Your membership renews soon",
              "date": "2026-11-30T09:00:00-06:00",
              "snippet": "Your membership renews on December 30, 2026 and you will be charged $139.00"}
    [row] = recurring([parse_charge(notice, "", CHI)], TODAY)
    assert (row["every"], row["next"]) == ("", "2026-12-30")
    receipt = {**notice, "subject": "Your receipt",
               "snippet": "Total charged: $9.99. Membership renews on December 30, 2026"}
    assert recurring([parse_charge(receipt, "", CHI)], TODAY)[0]["every"] == "month"


def test_two_plans_and_a_second_mail_still_show_and_a_subtotal_is_not_the_charge() -> None:
    mails = [mail("1", "Apple", "2026-10-01", "2.99"), mail("2", "Apple", "2026-10-12", "10.99"),
             mail("3", "Apple", "2026-11-01", "2.99"), mail("4", "Apple", "2026-11-12", "10.99"),
             mail("5", "Films", "2026-10-20", "15.49"), mail("6", "Films", "2026-11-20", "15.49"),
             mail("7", "Films", "2026-11-22", "15.49", "Payment confirmation receipt")]
    rows = recurring([c for m in mails if (c := parse_charge(m, "", CHI))], TODAY)
    assert sorted((r["merchant"], r["amount"], r["every"]) for r in rows) == [
        ("Apple", 2.99, "month"), ("Apple", 10.99, "month"), ("Films", 15.49, "month")]
    taxed = {**mail("8", "Shop", "2026-11-20", "0.00"), "snippet": "Subtotal $20.00 Tax $1.10 Total $21.10"}
    assert parse_charge(taxed, "", CHI)["amount"] == 21.10


def test_a_renewal_notice_does_not_drop_a_monthly_subscription() -> None:
    notice = {**mail("n", "Tunes", "2026-11-24", "9.99", "Your membership renews soon"),
              "snippet": "Your membership renews on December 1, 2026. You will be charged $9.99"}
    mails = [mail("a", "Tunes", "2026-10-01", "9.99"), mail("b", "Tunes", "2026-11-01", "9.99"), notice]
    [row] = recurring([parse_charge(m, "", CHI) for m in mails], date(2026, 11, 25))
    assert (row["every"], row["next"]) == ("month", "2026-12-01")


def test_a_receipt_paid_by_card_or_autopay_counts_and_a_card_statement_does_not() -> None:
    paid = mail("c", "Tunes", "2026-11-15", "15.49")
    paid["snippet"] += " We charged your credit card by autopay."
    assert parse_charge(paid, "", CHI)["amount"] == 15.49
    assert parse_charge(mail("d", "Bank", "2026-11-15", "40.00", "Your credit card statement receipt"), "", CHI) is None


async def test_what_renews_this_month_totals_only_what_is_still_to_come(db) -> None:  # type: ignore[no-untyped-def]
    today = date(2026, 12, 13)
    rows = [{"merchant": m, "amount": a, "every": "month", "next": n, "stated": st, "before": None}
            for m, a, n, st in (("Gone", 3.0, "2026-12-05", True), ("Acme", 10.0, "2026-12-20", True),
                                ("Beta", 5.5, "2026-12-31", False), ("Later", 99.0, "2027-01-02", True))]
    clock = type("C", (), {"now": lambda self: datetime.combine(today, datetime.min.time())})()
    subs = Subscriptions(db, clock, google=object())
    subs.rows = lambda: rows  # type: ignore[method-assign]
    db.set_setting(SEEN, '["x"]')
    assert await subs.answer("Basil, what renews this month?") == (
        "Still to renew in December: Acme $10.00 on Dec 20; Beta $5.50 around Dec 31. That's $15.50.")
    rows.clear()
    assert await subs.answer("what's renewing this month") == "Nothing else in your email receipts renews in December."


async def test_renews_this_month_reaches_the_app(settings, fake_client, clock) -> None:  # type: ignore[no-untyped-def]
    app = BasilApp(settings, client=fake_client, clock=clock, background=False)
    said = await app.run_protocol_text("Basil, what renews this month?")  # type: ignore[attr-defined]
    assert said is not None and "receipts" in said
