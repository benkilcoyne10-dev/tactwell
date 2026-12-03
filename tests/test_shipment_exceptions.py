"""Shipment exceptions: delayed / attempted / held mail becomes one heads-up line with the next window."""
from __future__ import annotations

import pytest

from basil.clock import Clock
from basil.cos.headsup import HeadsUp
from basil.cos.packages import Packages, parse_mail
from tests.test_packages import CHI, UPS, FakeGoogle, at, mail

GREEN_ID = "1Z999AA10123456784"
ATTEMPT = mail("e1", "UPS", "UPS Update: Delivery Attempted",
               f"We attempted to deliver your package from AMERIDROID LLC. We'll try again Monday. Tracking Number {GREEN_ID}",
               "Tue, 01 Dec 2026 15:10:00 -0600")
HELD = mail("e2", "UPS", "UPS Update: Your package is being held at a UPS Access Point",
            f"Your package from AMERIDROID LLC is ready for pickup. Tracking Number {GREEN_ID}",
            "Wed, 02 Dec 2026 09:00:00 -0600")
DELAYED = mail("e3", "Amazon.com", 'Delayed: "Schlage Connect Smart Deadbolt Lock"',
               "Your package is running late. Now arriving Dec 8 - Dec 9", "Thu, 03 Dec 2026 08:00:00 -0600")
LANDED = mail("e4", "UPS", "UPS Update: Your Package Has Been Delivered",
              f"Your package from AMERIDROID LLC was delivered. Tracking Number {GREEN_ID}",
              "Thu, 03 Dec 2026 12:00:00 -0600")


@pytest.mark.parametrize("subject,snippet,status,exception", [
    ("Your package couldn't be delivered", "Signature required.", "delayed", "attempted"),
    ("We missed you", "Leave a note for the driver.", "delayed", "attempted"),
    ("UPS Update: Delivery Attempted", "", "delayed", "attempted"),
    ("Package available for pickup", "At the post office.", "delayed", "held"),
    ("Address issue with your shipment", "Please confirm.", "delayed", "held"),
    ("Your package is delayed", "Weather in Chicago.", "delayed", "delayed"),
    # a delayed package that then lands is delivered, not an exception
    ("Your delayed package has been delivered", "", "delivered", None),
    ("Shipped: \"Kasa Smart Plug\"", "Arriving Friday.", "shipped", None),
])
def test_reading_exceptions(subject, snippet, status, exception) -> None:  # type: ignore[no-untyped-def]
    p = parse_mail(mail("x", "UPS", subject, snippet, "Tue, 01 Dec 2026 15:10:00 -0600"), CHI)
    assert (p["status"], p["exception"]) == (status, exception)


async def test_attempt_then_held_then_delivered(db, bus) -> None:  # type: ignore[no-untyped-def]
    clock = at(Clock("America/Chicago"), 2026, 11, 27, 10, 0)
    google = FakeGoogle()
    pk = Packages(db, clock, google, bus)
    hu = HeadsUp(clock, db)
    hu.packages = pk
    google.mails = [UPS]
    await pk.scan()
    assert pk.exceptions() == []  # moving fine: nothing to say

    at(clock, 2026, 12, 1, 16, 0)
    google.mails = [ATTEMPT]
    await pk.scan()
    [line] = [i for i in await hu.items() if i["kind"] == "package"]
    assert line["text"] == "UPS package from AMERIDROID LLC: delivery attempted · next window Mon"
    assert line["tone"] == "warn" and line["urgent"] is False
    [row] = pk.arriving()
    assert row["when"] == "Attempted · now Mon" and row["exception"] == "attempted"

    at(clock, 2026, 12, 2, 10, 0)
    google.mails = [HELD]
    await pk.scan()
    [line] = [i for i in await hu.items() if i["kind"] == "package"]
    # the held notice has no date of its own: the old "Monday" promise is kept as the window
    assert line["text"].startswith("UPS package from AMERIDROID LLC: held by the carrier · ")

    at(clock, 2026, 12, 3, 13, 0)
    google.mails = [LANDED]
    await pk.scan()
    assert pk.exceptions() == [] and [i for i in await hu.items() if i["kind"] == "package"] == []


async def test_delay_with_new_window_and_old_news_drops(db, bus) -> None:  # type: ignore[no-untyped-def]
    clock = at(Clock("America/Chicago"), 2026, 12, 3, 9, 0)
    google = FakeGoogle()
    pk = Packages(db, clock, google, bus)
    google.mails = [DELAYED]
    await pk.scan()
    [line] = pk.exceptions()
    assert line["text"] == "Schlage Connect Smart Deadbolt Lock (Amazon): delayed · next window Tue–Wed"
    assert line["key"].endswith(":delayed:2026-12-03")
    at(clock, 2026, 12, 7, 9, 0)  # four days on with no new mail: the package list still shows it, heads-up doesn't
    assert pk.exceptions() == []
    assert pk.arriving()[0]["when"] == "Delayed · now Tue–Wed"


async def test_attempt_with_no_date_says_so(db, bus) -> None:  # type: ignore[no-untyped-def]
    clock = at(Clock("America/Chicago"), 2026, 12, 1, 16, 0)
    google = FakeGoogle()
    pk = Packages(db, clock, google, bus)
    google.mails = [mail("e9", "FedEx", "Delivery exception", f"We were unable to deliver your package. Tracking "
                         f"{GREEN_ID}", "Tue, 01 Dec 2026 15:00:00 -0600")]
    await pk.scan()
    assert pk.exceptions()[0]["text"].endswith("delivery attempted · no new date yet")


def test_existing_database_gains_the_column(db, bus) -> None:  # type: ignore[no-untyped-def]
    db.execute("CREATE TABLE IF NOT EXISTS packages(id TEXT PRIMARY KEY, key TEXT UNIQUE, item TEXT, extra INTEGER "
               "DEFAULT 0, sender TEXT, status TEXT, expected TEXT, expected_end TEXT, order_id TEXT, tracking TEXT, "
               "delivered_on TEXT, last_mail TEXT, last_sent TEXT, first_seen TEXT, dismissed INTEGER DEFAULT 0)")
    Packages(db, Clock("America/Chicago"), None, bus)
    Packages(db, Clock("America/Chicago"), None, bus)  # twice is fine
    assert "exception" in {r["name"] for r in db.query("PRAGMA table_info(packages)")}
