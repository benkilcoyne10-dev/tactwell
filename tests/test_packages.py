"""Packages: shipping emails become one row per package, and Today shows what's arriving."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from basil.clock import Clock
from basil.cos.headsup import HeadsUp
from basil.cos.packages import SHIP_QUERY, Packages, parse_mail, register_package_tools
from basil.skills.registry import ToolContext, ToolRegistry

CHI = ZoneInfo("America/Chicago")


def mail(mid: str, sender: str, subject: str, snippet: str, when: str) -> dict:
    return {"id": mid, "from": sender, "subject": subject, "snippet": snippet, "date": when}


ORDERED = mail("m1", "Amazon.com",
               'Ordered: "Schlage Connect Smart Deadbolt Lock with Century Trim, Satin Nickel..." and 1 more item',
               "Thanks for your order, Benjamin! Arriving Dec 5 - Dec 6 Order # 113-1234567-1234567",
               "Thu, 26 Nov 2026 20:10:00 -0600")
PROMO = mail("m2", "Amazon.com", "Black Friday deals on smart home", "Save on Echo and Ring. Arriving soon",
             "Thu, 26 Nov 2026 18:00:00 -0600")
REVIEW = mail("m3", "Amazon.com", "Rate your purchase", "How did the item meet your expectations? It was delivered",
              "Thu, 26 Nov 2026 17:00:00 -0600")
SENSORS = '"THIRDREALITY Zigbee Motion Sensor 4 Pack, Zigbee Hub Required"'
SHIPPED = mail("m4", "Amazon.com", f"Shipped: {SENSORS}", "Your package has shipped. Arriving Saturday.",
               "Fri, 27 Nov 2026 08:00:00 -0600")
UPS = mail("m5", "UPS", "UPS Update: Package Scheduled for Delivery Tomorrow",
           "Hello, your package from AMERIDROID LLC is scheduled for delivery tomorrow. Tracking Number "
           "1Z999AA10123456784", "Fri, 27 Nov 2026 09:00:00 -0600")
OUT = mail("m6", "Amazon.com", f"Out for delivery: {SENSORS}", "Arriving today by 8 PM", "Sat, 28 Nov 2026 07:00:00 -0600")
DELIVERED = mail("m7", "Amazon.com", f"Delivered: {SENSORS}",
                 "Your package was delivered. It was left near the front door or porch.", "Sat, 28 Nov 2026 14:00:00 -0600")
OLD_NEWS = mail("m8", "Amazon.com", f"Shipped: {SENSORS}", "Arriving Saturday.", "Fri, 27 Nov 2026 07:00:00 -0600")


def at(clock: Clock, *when: int) -> Clock:
    clock.freeze(datetime(*when, tzinfo=CHI))
    return clock


class FakeGoogle:
    def __init__(self) -> None:
        self.mails: list[dict] = []
        self.queries: list[tuple] = []
        self.bodies: dict[str, str] = {}
        self.read: list[str] = []

    async def emails(self, hours: float, limit: int, query: str = "") -> list[dict]:
        self.queries.append((hours, limit, query))
        return list(self.mails)

    async def message_text(self, msg_id: str, limit: int = 8000) -> str:
        self.read.append(msg_id)
        return self.bodies.get(msg_id, "")


class FakeKeyDates:
    def __init__(self) -> None:
        self.items: list[dict] = []

    def all(self) -> list[dict]:
        return list(self.items)

    def add(self, day, title, time_="", warn_days=7, tag="", source=""):
        self.items.append({"date": day, "title": title, "warn_days": warn_days})
        return self.items[-1]


def test_reading_order_and_shipping_emails():
    o = parse_mail(ORDERED, CHI)
    assert (o["item"], o["extra"], o["status"], o["sender"]) == ("Schlage Connect Smart Deadbolt Lock", 1, "ordered", "Amazon")
    assert (o["expected"], o["expected_end"], o["order_id"]) == ("2026-12-05", "2026-12-06", "113-1234567-1234567")
    shipped = parse_mail(SHIPPED, CHI)
    assert shipped["status"] == "shipped" and shipped["expected"] == "2026-11-28"  # "Saturday" in a Friday email
    ups = parse_mail(UPS, CHI)
    assert (ups["item"], ups["expected"], ups["tracking"]) == ("UPS package from AMERIDROID LLC", "2026-11-28",
                                                               "1Z999AA10123456784")
    out = parse_mail(OUT, CHI)
    assert out["status"] == "out_for_delivery" and out["expected"] == "2026-11-28"
    assert parse_mail(DELIVERED, CHI)["status"] == "delivered"
    promise = parse_mail(mail("x", "Amazon.com", 'Shipped: "Home Assistant Green | Smart Home hub"',
                              "Your package will be delivered Monday", "Fri, 27 Nov 2026 10:00:00 -0600"), CHI)
    assert (promise["item"], promise["status"], promise["expected"]) == ("Home Assistant Green", "shipped", "2026-11-30")
    usps = parse_mail(mail("y", "USPS Informed Delivery", "USPS® Expected Delivery on Saturday, November 28, 2026 "
                           "arriving by 9:00pm 9400111899223333444455", "", "Fri, 27 Nov 2026 06:00:00 -0600"), CHI)
    assert (usps["sender"], usps["expected"], usps["tracking"]) == ("USPS", "2026-11-28", "9400111899223333444455")
    shop = parse_mail(mail("z", "ameriDroid", "A shipment from order #1043 is on the way", "Your order is on the way.",
                           "2026-11-27T11:00:00-06:00"), CHI)
    assert (shop["item"], shop["key"], shop["sender"]) == ("Order #1043", "order:1043", "ameriDroid")
    noise = [PROMO, REVIEW, {**SHIPPED, "from_me": True},
             mail("d", "USPS", "Your Daily Digest", "Mail arriving today", "Fri, 27 Nov 2026 06:00:00 -0600")]
    assert [parse_mail(m, CHI) for m in noise] == [None] * 4


async def test_a_black_friday_week_from_order_to_doorstep(db, bus):
    clock = at(Clock("America/Chicago"), 2026, 11, 26, 21, 0)
    google, keys = FakeGoogle(), FakeKeyDates()
    pk = Packages(db, clock, google, bus)
    pk.keydates = keys
    google.mails = [ORDERED, PROMO, REVIEW]
    assert await pk.scan() == {"ok": True, "read": 3, "updates": 1, "arriving": 1}
    assert google.queries[0] == (24 * 21, 40, SHIP_QUERY)
    [lock] = pk.arriving()
    assert (lock["label"], lock["sender"], lock["when"]) == ("Schlage Connect Smart Deadbolt Lock +1", "Amazon",
                                                             "Arriving Dec 5–6")
    assert keys.items == [{"date": "2027-01-31", "title": "Amazon holiday return window closes", "warn_days": 7}]

    at(clock, 2026, 11, 27, 10, 0)
    google.mails = [SHIPPED, UPS, ORDERED, PROMO, REVIEW]
    assert (await pk.scan())["updates"] == 2  # mail already read isn't read twice
    assert [(p["label"], p["when"]) for p in pk.arriving()] == [
        ("THIRDREALITY Zigbee Motion Sensor 4 Pack", "Arriving tomorrow"),
        ("UPS package from AMERIDROID LLC", "Arriving tomorrow"),
        ("Schlage Connect Smart Deadbolt Lock +1", "Arriving Dec 5–6")]
    hu = HeadsUp(clock, db)
    hu.packages = pk
    assert "Arriving tomorrow: THIRDREALITY Zigbee Motion Sensor 4 Pack and UPS package from AMERIDROID LLC." \
        in await hu.evening()
    assert len(keys.items) == 1  # the return deadline goes on the key dates once

    at(clock, 2026, 11, 28, 15, 0)
    google.mails = [OUT, DELIVERED]
    await pk.scan()
    google.mails = [OLD_NEWS]  # an older "shipped" email read last never un-delivers a package
    await pk.scan()
    whens = {p["label"]: p["when"] for p in pk.arriving()}
    assert whens["THIRDREALITY Zigbee Motion Sensor 4 Pack"] == "Delivered today"
    assert whens["UPS package from AMERIDROID LLC"] == "Arriving today"
    assert pk.arriving()[-1]["status"] == "delivered"  # what landed sits at the end

    at(clock, 2026, 11, 30, 9, 0)
    now = pk.arriving()
    assert (now[0]["label"], now[0]["when"], now[0]["tone"]) == ("UPS package from AMERIDROID LLC",
                                                                 "Late · was due Nov 28", "warn")
    assert not any(p["status"] == "delivered" for p in now)  # delivered two days ago: off the card
    assert pk.dismiss(now[0]["id"]) and all(p["id"] != now[0]["id"] for p in pk.arriving())


PAD = (chr(0x34F) + " ") * 6  # Amazon pads its snippets with invisible characters


async def test_the_real_2026_formats_in_owners_inbox(db, bus):
    """Amazon's "Ordered 1 item: …" subjects (date only in the body), the VA's prescription mail, a store
    whose delivered email has no order number, and an order number written without "#"."""
    clock = at(Clock("America/Chicago"), 2026, 11, 21, 9, 0)
    google = FakeGoogle()
    pk = Packages(db, clock, google, bus)
    google.mails = [
        mail("a1", "Amazon.com", "Ordered 1 item: Light Bulbs", f"Ordered 1 item: Light Bulbs{PAD}", "Fri, 20 Nov 2026 18:17:06 -0600"),
        mail("v1", "U.S. Department of Veterans Affairs", "Prescription package shipped",
             "# Prescription package shipped We shipped your prescription package. Be sure to request any refills",
             "Wed, 18 Nov 2026 14:51:10 -0600"),
        mail("f1", "FragranceNet.com", "FragranceNet.com tracking number - order shipped - Order # 416192281", "",
             "Mon, 16 Nov 2026 10:00:00 -0600"),
        mail("o1", "4over4", "Your Order 608468 Has Shipped Early", "", "Mon, 9 Nov 2026 10:00:00 -0600")]
    google.bodies = {"a1": "Thanks for your order, Benjamin. Sold by Amazon on Nov 20. Arriving Sunday Order # 112-0000000-0000000"}
    await pk.scan()
    rows = {p["label"]: p for p in pk.arriving()}
    assert rows["Light Bulbs"]["sender"] == "Amazon" and rows["Light Bulbs"]["when"] == "Arriving tomorrow"  # Sun, from the body
    assert google.read == ["f1", "v1", "a1"]  # dateless and recent; the 12-day-old one isn't opened
    assert rows["Prescription package"]["sender"] == "VA" and rows["Prescription package"]["when"] == "Shipped"
    assert rows["Order #416192281"]["sender"] == "FragranceNet"
    assert "Order #608468" not in rows  # shipped twelve days ago with no date and no news since: off the card

    at(clock, 2026, 11, 22, 16, 0)
    google.mails = [mail("a2", "Amazon.com", "Delivered 1 item: Light Bulbs", f"Delivered 1 item: Light Bulbs{PAD}",
                         "Sun, 22 Nov 2026 13:03:00 -0600"),
                    mail("f2", "FragranceNet.com", "Great news! Your order has been delivered!", "",
                         "Sun, 22 Nov 2026 11:00:00 -0600")]
    await pk.scan()
    rows = {p["label"]: p["when"] for p in pk.arriving()}
    assert rows["Light Bulbs"] == "Delivered today" and rows["Order #416192281"] == "Delivered today"  # matched by sender
    assert len(pk.arriving()) == 3

    at(clock, 2026, 12, 3, 9, 0)  # the same thing ordered again later is a new package, not old news
    google.mails = [mail("a3", "Amazon.com", "Ordered 1 item: Light Bulbs", f"Ordered 1 item: Light Bulbs{PAD}",
                         "Thu, 3 Dec 2026 08:00:00 -0600")]
    await pk.scan()
    assert [(p["label"], p["status"]) for p in pk.arriving()] == [("Light Bulbs", "ordered")]


async def test_basil_can_list_and_hide_packages(db, bus):
    clock = at(Clock("America/Chicago"), 2026, 11, 27, 10, 0)
    google = FakeGoogle()
    google.mails = [SHIPPED]
    pk = Packages(db, clock, google, bus)
    await pk.scan()
    reg = ToolRegistry()
    register_package_tools(reg, pk)
    listed = (await reg.execute("packages", {}, ToolContext())).data
    assert listed["arriving"][0]["when"] == "Arriving tomorrow" and listed["last_scan"].startswith("2026-11-27T10:00")
    pid = listed["arriving"][0]["id"]
    assert (await reg.execute("package_dismiss", {"id": pid}, ToolContext())).data == {"dismissed": True}
    assert (await reg.execute("packages", {}, ToolContext())).data["arriving"] == []
    assert (await pk.rebuild())["updates"] == 1 and len(pk.arriving()) == 1  # re-read from scratch
    assert await Packages(db, clock, None).scan() == {"ok": False, "reason": "Gmail isn't connected"}


def test_reading_a_message_body():
    import base64

    from basil.integrations.google import message_body_text

    def part(mime: str, text: str) -> dict:
        return {"mimeType": mime, "body": {"data": base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")}}

    html = ('<html><head><style>.a{color:red}</style></head><body><p>Arriving&nbsp;<b>Saturday</b></p>'
            '<script>x()</script>' + chr(0x34F) + ' ' + chr(0x34F) + '</body></html>')
    assert message_body_text({"mimeType": "multipart/alternative", "parts": [part("text/html", html)]}) == "Arriving Saturday"
    both = {"parts": [part("text/plain", "Arriving Sunday\n\nThanks"), part("text/html", html)]}
    assert message_body_text(both) == "Arriving Sunday Thanks"  # plain text wins when there is some


def test_a_promise_to_deliver_in_the_subject_is_not_a_delivery() -> None:
    from basil.cos.packages import _status

    assert _status("Your package will be delivered today", "") != "delivered"
    assert _status("Your package was delivered", "") == "delivered"


def test_a_promise_of_pickup_is_not_a_hold() -> None:
    from basil.cos.packages import _exception

    assert _exception("Order #1234 confirmed", "We'll email when it's ready for pickup.") is None
    assert _exception("Your order", "It will be available for pickup soon") is None
    assert _exception("Your package is ready for pickup", "") == "held"
