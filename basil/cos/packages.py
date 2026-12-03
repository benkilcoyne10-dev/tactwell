"""Packages: what's on its way to the user, read from the order and shipping emails retailers and carriers send.

Every half hour Basil asks Gmail for recent order and shipping mail (sender, subject and the short snippet,
never the body) and reads it with plain rules: no model call, nothing leaves the PC. One row per package:
what it is, who it's from, where it stands (ordered, shipped, out for delivery, delivered) and when it's
due. Today shows what's arriving and the evening look-ahead says what lands tomorrow. A package past its
date and still not delivered is flagged late, the one thing no single tracking email tells you.

Amazon orders placed in November or December also put Amazon's holiday return deadline (Jan 31) on the key
dates, since that's when anything that didn't fit has to go back.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any

log = logging.getLogger(__name__)

SHIP_QUERY = ('(subject:(shipped OR delivered OR "out for delivery" OR arriving OR "on the way" OR "on its way" '
              'OR shipment OR ordered OR "order confirmed" OR "scheduled for delivery" OR "expected delivery") '
              'OR from:(amazon.com OR ups.com OR fedex.com OR usps.com)) '
              '-category:promotions -category:social -category:forums')

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS packages(
    id TEXT PRIMARY KEY, key TEXT UNIQUE, item TEXT, extra INTEGER DEFAULT 0, sender TEXT, status TEXT,
    expected TEXT, expected_end TEXT, order_id TEXT, tracking TEXT, delivered_on TEXT, last_mail TEXT,
    last_sent TEXT, first_seen TEXT, dismissed INTEGER DEFAULT 0);
"""

STAGES = {"ordered": 0, "shipped": 1, "delayed": 1, "out_for_delivery": 2, "delivered": 3, "cancelled": 4}
LABELS = {"ordered": "Ordered", "shipped": "Shipped", "delayed": "Delayed", "out_for_delivery": "Out for delivery"}

# "will be delivered Saturday" is a promise, not a delivery
_NOT_YET = re.compile(r"\b(will|to|should|could|can|may|must) be delivered\b|\bdelivery (date|window|estimate)\b", re.I)
# Carrier exceptions: what went wrong, checked before "delivered" ("couldn't be delivered" isn't a delivery).
# Plain "delayed" stays after "delivered", so "your delayed package was delivered" still counts as landed.
_EXCEPTIONS = [
    ("attempted", re.compile(r"\b(delivery )?attempt(ed)? (to deliver|delivery)\b|\bdelivery attempt(ed)?\b|"
                             r"\bcould(n'?t| not) (be )?deliver(ed)?\b|\bunable to deliver\b|\bwe missed you\b|"
                             r"\bmissed (your )?delivery\b|\bno one (was )?(available|home)\b", re.I)),
    ("held", re.compile(r"\b(being )?held (at|for)\b|\bon hold\b|\bready for pick ?up\b|\bavailable for pick ?up\b|"
                        r"\bhold (at|for) (pick ?up|location)\b|\baddress (issue|problem)\b|"
                        r"\b(incomplete|insufficient|incorrect) address\b|\breturn(ed|ing) to sender\b", re.I)),
]
# "we'll email when it's ready for pickup" is a promise, not a hold
_PICKUP_LATER = re.compile(r"\b(?:when|once|until|will be|we(?:'|’)?ll)\b[^.!?]{0,60}?"
                           r"\b(?:ready|available) for pick ?up\b", re.I)
EXCEPTION_WORDS = {"attempted": "delivery attempted", "held": "held by the carrier", "delayed": "delayed"}
_STATUS = [
    ("cancelled", re.compile(r"\bcancel+ed\b|\border cancel", re.I)),
    ("delivered", re.compile(r"\bdelivered\b", re.I)),
    ("out_for_delivery", re.compile(r"\bout for delivery\b", re.I)),
    ("delayed", re.compile(r"\bdelayed\b|\brunning late\b|\bdelivery (exception|attempt(ed)?)\b|\bcouldn'?t (be )?deliver",
                           re.I)),
    ("shipped", re.compile(r"\bshipped\b|\bon (its|the|their) way\b|\bin transit\b|\bscheduled for delivery\b|"
                           r"\bexpected delivery\b|\bshipment\b|\barriv(ing|es)\b|\bdelivery (today|tomorrow)\b", re.I)),
    ("ordered", re.compile(r"\bordered\b|\border (confirmed|confirmation|received|placed)\b|\bthanks? for your order\b|"
                           r"\bwe('ve| have)? received your order\b", re.I)),
]
# deals, review requests and digests mention shipping words too; they aren't packages
_SKIP = re.compile(r"\b\d+% off\b|\bsale\b|\bdeals?\b|\bcoupon\b|\brate (your|this)\b|\breview\b|\bhow (was|did)\b|"
                   r"\bfeedback\b|\bdaily digest\b|\brecommend|\bsubscribe & save\b|\bprice drop\b|\bback in stock\b",
                   re.I)
_SENDERS = [("amazon", "Amazon"), ("ups", "UPS"), ("fedex", "FedEx"), ("usps", "USPS"), ("walmart", "Walmart"),
            ("target", "Target"), ("best buy", "Best Buy"), ("bestbuy", "Best Buy"), ("home depot", "Home Depot"),
            ("homedepot", "Home Depot"), ("costco", "Costco"), ("lowe", "Lowe's"), ("ameridroid", "ameriDroid"),
            ("veterans affairs", "VA"), ("va.gov", "VA"), ("fragrancenet", "FragranceNet"), ("4over4", "4over4")]
CARRIERS = {"UPS", "FedEx", "USPS"}
_QUOTED = re.compile(r"[\"“”]\s*(?P<item>[^\"“”]{3,}?)\s*(?:…|\.\.\.)?\s*[\"“”]")
# Amazon, 2026: "Ordered 1 item: Light Bulbs" / "Shipped 3 items: Smart Lock, Motion Sensor and 1 more"
_ITEMS = re.compile(r"\b(?P<count>\d+)\s+items?:\s*(?P<names>.+)$", re.I)
_MORE = re.compile(r"\band (\d+) more items?\b", re.I)
_AMAZON_ORDER = re.compile(r"\b(\d{3}-\d{7}-\d{7})\b")
_ORDER = re.compile(r"\border\s*(?:number|no\.?|#)?\s*#?\s*(\d{5,})\b|#(\d{4,})\b", re.I)
_SUBJECT_NOISE = {"great", "news", "your", "you", "our", "we", "the", "a", "an", "has", "have", "been", "is", "was",
                  "are", "just", "now", "early", "update", "order", "orders", "item", "items", "shipped", "delivered",
                  "delivery", "out", "for", "on", "its", "way", "arriving", "arrives", "today", "tomorrow", "shipment",
                  "confirmed", "confirmation", "received", "placed", "thank", "thanks", "good", "here", "it", "got"}
_INVISIBLE = dict.fromkeys((0x34F, 0x200B, 0x200C, 0x200D, 0xFEFF, 0xAD))  # padding mail clients don't show
_TRACKING = [re.compile(r"\b(1Z[0-9A-Z]{16})\b"), re.compile(r"\b(9[2-5]\d{18,24})\b")]
_FROM_SHIPPER = re.compile(r"\bfrom ([A-Z][A-Za-z0-9&.'-]*(?: [A-Z][A-Za-z0-9&.'-]*){0,3})")

_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                        "dec"), 1)}
_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_DATE_PATTERNS = [
    ("range", re.compile(rf"\b{_MONTH}\s+(\d{{1,2}})\s*[-–]\s*(\d{{1,2}})\b", re.I)),
    ("month", re.compile(rf"\b{_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s*(\d{{4}}))?", re.I)),
    ("numeric", re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b")),
    ("relative", re.compile(r"\b(today|tonight|tomorrow)\b", re.I)),
    ("weekday", re.compile(r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tue|tues|wed|thu|thurs|"
                           r"fri|sat|sun)\b", re.I)),
]
_CUES = (re.compile(r"\b(arriv\w*|deliver\w*|redeliver\w*|expected|estimated|scheduled|get it|eta|"
                    r"try again|(re)?attempt\w*|pick ?up)\b", re.I),
         re.compile(r"\bby\b", re.I))  # "by" only when no stronger word gives a date ("Sold by…" is common)
_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48]


def _sender(raw: str) -> str:
    low = raw.lower()
    for needle, name in _SENDERS:
        if re.search(rf"\b{re.escape(needle)}\b", low):
            return name
    name = re.sub(r"\s*(<[^>]*>|\([^)]*\))\s*", " ", raw).strip(' "')
    name = re.sub(r"\b(customer service|support|team|store|shop|orders?|notifications?|no-?reply)\b", "", name,
                  flags=re.I)
    return " ".join(name.split()).strip(" -|,")[:30] or raw[:30]


def _short(name: str) -> str:
    """A product title cut to what a person would call it: "Schlage Connect Smart Deadbolt Lock"."""
    name = " ".join(name.split()).strip(" .…-|,")
    for cut in (" | ", ", ", " - ", " – ", " — ", " (", ": ", " with ", " for "):
        head = name.split(cut)[0].strip()
        if cut in name and len(head) >= 12 and (len(name) > 30 or cut in (" | ", " (")):
            name = head
    if len(name) > 44:
        name = name[:44].rsplit(" ", 1)[0].rstrip(",;:-") + "…"
    return name


def _sent(value: Any, tz: Any) -> datetime | None:
    """The email's Date header (RFC 2822 from Gmail, ISO from the fixtures) in the user's time zone."""
    if not value:
        return None
    try:
        when = datetime.fromisoformat(str(value))
    except ValueError:
        try:
            when = parsedate_to_datetime(str(value))
        except (TypeError, ValueError):
            return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=tz)
    return when.astimezone(tz) if tz else when


def _dates_in(window: str, sent: date) -> list[date]:
    """Every date mentioned in a short stretch of text, in the order written, read relative to the send day."""
    found: list[tuple[int, date]] = []

    def keep(pos: int, value: date | None) -> None:
        if value is not None and sent - timedelta(days=1) <= value <= sent + timedelta(days=60):
            found.append((pos, value))

    def on(month: int, day: int, year: int | None = None) -> date | None:
        try:
            value = date(year or sent.year, month, day)
        except ValueError:
            return None
        if year is None and value < sent - timedelta(days=60):  # "Jan 3" in a December email
            value = date(sent.year + 1, month, day)
        return value

    for kind, rx in _DATE_PATTERNS:
        for m in rx.finditer(window):
            if kind == "range":
                month = _MONTHS[m.group(1)[:3].lower()]
                keep(m.start(), on(month, int(m.group(2))))
                keep(m.start() + 1, on(month, int(m.group(3))))
            elif kind == "month":
                keep(m.start(), on(_MONTHS[m.group(1)[:3].lower()], int(m.group(2)),
                                   int(m.group(3)) if m.group(3) else None))
            elif kind == "numeric":
                year = int(m.group(3)) if m.group(3) else None
                if year is not None and year < 100:
                    year += 2000
                keep(m.start(), on(int(m.group(1)), int(m.group(2)), year))
            elif kind == "relative":
                keep(m.start(), sent + timedelta(days=1 if m.group(1).lower() == "tomorrow" else 0))
            else:
                ahead = (_WEEKDAYS.index(m.group(1)[:3].lower()) - sent.weekday()) % 7
                keep(m.start(), sent + timedelta(days=ahead))
    out: list[date] = []
    for _pos, value in sorted(found, key=lambda f: f[0]):
        if value not in out:
            out.append(value)
    return out


def _expected(text: str, sent: date) -> tuple[date | None, date | None]:
    """The delivery date or window: dates that follow a delivery word ("Arriving", "Scheduled for", "by")."""
    for rx in _CUES:
        for cue in rx.finditer(text):
            dates = _dates_in(text[cue.end():cue.end() + 48], sent)
            if dates:
                # "Arriving Thursday. Ordered on Nov 29": an earlier second date is not the window's end
                return dates[0], (dates[-1] if len(dates) > 1 and dates[-1] > dates[0] else None)
    return None, None


def _exception(subject: str, snippet: str) -> str | None:
    """'attempted' or 'held' when a carrier says so (subject first), else None."""
    for text in (_PICKUP_LATER.sub(" ", subject), _PICKUP_LATER.sub(" ", snippet)):
        for name, rx in _EXCEPTIONS:
            if rx.search(text):
                return name
    return None


def _status(subject: str, snippet: str) -> str | None:
    if _exception(subject, snippet):
        return "delayed"
    for text in (_NOT_YET.sub(" ", subject), _NOT_YET.sub(" ", snippet)):
        for name, rx in _STATUS:
            if rx.search(text):
                return name
    return None


def parse_mail(mail: dict[str, Any], tz: Any = None) -> dict[str, Any] | None:
    """One order or shipping email as a package update, or None when it isn't one."""
    subject = str(mail.get("subject") or "").translate(_INVISIBLE).strip()
    snippet = " ".join(str(mail.get("snippet") or "").translate(_INVISIBLE).split())
    if mail.get("from_me") or _SKIP.search(subject):
        return None
    status = _status(subject, snippet)
    sent = _sent(mail.get("date"), tz)
    if status is None or sent is None:
        return None
    sender = _sender(str(mail.get("from") or ""))
    text = f"{subject} {snippet}"
    quoted = _QUOTED.search(subject) or _QUOTED.search(snippet)
    listed = _ITEMS.search(subject)
    more = _MORE.search(subject) or _MORE.search(snippet)
    amazon = _AMAZON_ORDER.search(text)
    order_m = _ORDER.search(text)
    order = amazon.group(1) if amazon else (next(g for g in order_m.groups() if g) if order_m else "")
    tracking = next((m.group(1) for rx in _TRACKING for m in [rx.search(text)] if m), "")
    extra = int(more.group(1)) if more else 0
    weak = False  # no item, order or tracking number: matched to the sender's open package instead
    if quoted:
        item = _short(quoted.group("item"))
        key = f"{sender.lower()}:{_slug(item)}"
    elif listed:
        listing = listed.group("names").strip(" .")
        # one item is one name, however many "and"s it has ("Black and Decker Drill")
        names = [n.strip() for n in (re.split(r",\s*|\s+and\s+", listing) if int(listed.group("count")) > 1
                                     else [listing]) if n.strip()]
        names = [n for n in names if not re.fullmatch(r"\d+ more( items?)?", n, re.I)]
        item = _short(names[0]) if names else f"{sender} order"
        extra = max(int(listed.group("count")) - 1, extra)
        key = f"{sender.lower()}:{_slug(item)}"
    elif order:
        item, key = f"Order #{order}", f"order:{order}"
    elif sender in CARRIERS:
        shipper = _FROM_SHIPPER.search(snippet)
        item = f"{sender} package" + (f" from {shipper.group(1).strip()}" if shipper else "")
        key = f"track:{tracking}" if tracking else f"{sender.lower()}:{sent.date().isoformat()}"
        weak = not tracking
    else:
        words = [w for w in re.findall(r"[A-Za-z][A-Za-z'-]*", subject) if w.lower() not in _SUBJECT_NOISE]
        named = " ".join(words)
        item = named[:1].upper() + named[1:].lower() if 3 <= len(named) <= 30 else f"{sender} order"
        key = f"track:{tracking}" if tracking else f"{sender.lower()}:{_slug(item)}:{sent.date().isoformat()}"
        weak = not tracking
    expected, expected_end = _expected(text, sent.date())
    if status == "out_for_delivery" and expected is None:
        expected = sent.date()
    exception = (_exception(subject, snippet) or "delayed") if status == "delayed" else None
    return {"key": key, "item": item, "extra": extra, "sender": sender, "status": status, "exception": exception,
            "expected": expected.isoformat() if expected else None,
            "expected_end": expected_end.isoformat() if expected_end else None, "order_id": order,
            "tracking": tracking, "sent": sent.isoformat(timespec="minutes"), "mail_id": str(mail.get("id") or ""),
            "weak": weak}


def _day(value: date, today: date) -> str:
    if 0 <= (value - today).days <= 6:
        return value.strftime("%a")
    return value.strftime("%b ") + str(value.day)


def _span(start: date, end: date | None, today: date) -> str:
    if end is None or end == start:
        return _day(start, today)
    if start.month == end.month and (start - today).days > 6:
        return f"{start.strftime('%b')} {start.day}–{end.day}"
    return f"{_day(start, today)}–{_day(end, today)}"


class Packages:
    def __init__(self, db: Any, clock: Any, google: Any = None, bus: Any = None, days: int = 21, limit: int = 40) -> None:
        self.db = db
        self.clock = clock
        self.google = google
        self.bus = bus
        self.days = days
        self.limit = limit
        self.keydates: Any = None  # set by the app: Amazon holiday orders add the Jan 31 return deadline
        self._task: asyncio.Task[Any] | None = None
        db.conn.executescript(SCHEMA_SQL)
        cols = {r["name"] for r in db.query("PRAGMA table_info(packages)")}
        if "exception" not in cols:  # what went wrong: attempted, held or delayed (None when moving fine)
            db.execute("ALTER TABLE packages ADD COLUMN exception TEXT")

    # ------------------------------------------------------------------ reading mail
    async def scan(self) -> dict[str, Any]:
        if self.google is None:
            return {"ok": False, "reason": "Gmail isn't connected"}
        mails = await self.google.emails(hours=24 * self.days, limit=self.limit, query=SHIP_QUERY)
        seen = set(json.loads(self.db.get_setting("packages.seen", "[]") or "[]"))
        fresh = [m for m in mails if str(m.get("id")) not in seen]
        tz = self.clock.now().tzinfo
        parsed = sorted((p for p in (parse_mail(m, tz) for m in fresh) if p), key=lambda p: p["sent"])
        reads = 0
        for update in parsed:
            # Amazon's 2026 emails keep "Arriving Saturday" out of the subject and snippet: read the body
            # (locally, never stored) for the few still-moving packages whose date isn't in the metadata
            recent = (self.clock.now() - datetime.fromisoformat(update["sent"])).days <= 10
            if update["expected"] is None and update["status"] in ("ordered", "shipped", "delayed") and recent \
                    and reads < 10:
                reads += 1
                try:
                    body = await self.google.message_text(update["mail_id"])
                except Exception:  # noqa: BLE001
                    log.info("couldn't read %s for a delivery date", update["mail_id"], exc_info=True)
                    body = ""
                sent_day = datetime.fromisoformat(update["sent"]).date()
                exp, end = _expected(body, sent_day)
                if exp is not None:
                    update["expected"], update["expected_end"] = exp.isoformat(), end.isoformat() if end else None
            self._apply(update)
        self.db.set_setting("packages.seen", json.dumps((sorted(seen) + [str(m.get("id")) for m in fresh])[-800:]))
        self.db.set_setting("packages.last_scan", self.clock.now().isoformat(timespec="minutes"))
        self._holiday_returns(parsed)
        if parsed and self.bus is not None:
            await self.bus.publish("packages.updated", {"updates": len(parsed)})
        return {"ok": True, "read": len(fresh), "updates": len(parsed), "arriving": len(self.arriving())}

    def _apply(self, p: dict[str, Any]) -> None:
        pid = hashlib.sha1(p["key"].encode()).hexdigest()[:10]
        if p.get("weak") and p["status"] in ("delivered", "out_for_delivery", "delayed"):
            # "Your order has been delivered!" with no order number: it's the sender's newest open package
            open_rows = self.db.query("SELECT id FROM packages WHERE sender=? AND status NOT IN ('delivered','cancelled') "
                                      "AND dismissed=0 AND last_sent<=? ORDER BY last_sent DESC LIMIT 1",
                                      (p["sender"], p["sent"]))
            if open_rows:
                pid = open_rows[0]["id"]
        rows = self.db.query("SELECT * FROM packages WHERE id=?", (pid,))
        delivered_on = p["sent"][:10] if p["status"] == "delivered" else None
        if rows and rows[0]["status"] in ("delivered", "cancelled") and STAGES[p["status"]] < STAGES[rows[0]["status"]] \
                and p["sent"][:10] > (rows[0]["delivered_on"] or rows[0]["last_sent"][:10]):
            # the same thing ordered again after the last one landed: a new package, not old news
            self.db.execute("DELETE FROM packages WHERE id=?", (pid,))
            rows = []
        if not rows:
            self.db.execute(
                "INSERT INTO packages(id, key, item, extra, sender, status, expected, expected_end, order_id, tracking, "
                "delivered_on, last_mail, last_sent, first_seen, exception) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (pid, p["key"], p["item"], p["extra"], p["sender"], p["status"], p["expected"], p["expected_end"],
                 p["order_id"], p["tracking"], delivered_on, p["mail_id"], p["sent"], p["sent"], p.get("exception")))
            return
        old = rows[0]
        if old["last_sent"] and p["sent"] < old["last_sent"]:  # older news: only fill in what's missing
            self.db.execute("UPDATE packages SET expected=COALESCE(expected, ?), order_id=COALESCE(NULLIF(order_id,''), ?), "
                            "tracking=COALESCE(NULLIF(tracking,''), ?) WHERE id=?",
                            (p["expected"], p["order_id"], p["tracking"], pid))
            return
        status = p["status"]
        if STAGES.get(old["status"], 0) >= STAGES["delivered"] and STAGES[status] < STAGES[old["status"]]:
            status = old["status"]  # a late "shipped" email never un-delivers a package
        expected = p["expected"] or old["expected"]
        expected_end = p["expected_end"] if p["expected"] else old["expected_end"]
        self.db.execute(
            "UPDATE packages SET status=?, expected=?, expected_end=?, extra=?, order_id=COALESCE(NULLIF(?,''), order_id), "
            "tracking=COALESCE(NULLIF(?,''), tracking), delivered_on=COALESCE(?, delivered_on), last_mail=?, last_sent=?, "
            "exception=? WHERE id=?",
            (status, expected, expected_end, p["extra"] or old["extra"], p["order_id"], p["tracking"], delivered_on,
             p["mail_id"], p["sent"], p.get("exception") if status == "delayed" else None, pid))

    def _holiday_returns(self, parsed: list[dict[str, Any]]) -> None:
        if self.keydates is None:
            return
        for p in parsed:
            sent = datetime.fromisoformat(p["sent"])
            if p["sender"] == "Amazon" and p["status"] != "cancelled" and sent.month in (11, 12):
                day, title = f"{sent.year + 1}-01-31", "Amazon holiday return window closes"
                if not any(i["date"] == day and i["title"] == title for i in self.keydates.all()):
                    try:
                        self.keydates.add(day, title, warn_days=7, tag="money",
                                          source="Amazon's holiday returns for Nov–Dec orders, shown on the user's order page")
                    except ValueError:  # the key dates file doesn't read: the mail scan carries on
                        log.warning("holiday return date not saved", exc_info=True)
                return

    # ------------------------------------------------------------------ what the user sees
    def arriving(self, today: date | None = None) -> list[dict[str, Any]]:
        """Packages worth a glance, most pressing first: late ones, today's, then by date; delivered ones
        stay a day so he knows they landed. Anything quiet for weeks drops off."""
        today = today or self.clock.now().date()
        out = []
        for r in self.db.query("SELECT * FROM packages WHERE dismissed=0"):
            status = r["status"]
            last = date.fromisoformat(r["last_sent"][:10])
            exp = date.fromisoformat(r["expected"]) if r["expected"] else None
            end = date.fromisoformat(r["expected_end"]) if r["expected_end"] else exp
            if status == "cancelled":
                continue
            if status == "delivered":
                on = date.fromisoformat(r["delivered_on"]) if r["delivered_on"] else last
                if (today - on).days > 1:
                    continue
                when, tone, rank = ("Delivered today" if on == today else "Delivered yesterday"), "done", 9
            elif (today - last).days > 21 or (exp is None and (today - last).days > (14 if status == "ordered" else 7)):
                continue  # gone quiet: a dateless shipment with a week of silence has almost surely landed
            elif end is not None and end < today:
                if (today - end).days > 7:
                    continue
                when, tone, rank = f"Late · was due {_day(end, today)}", "warn", 0
            elif status == "delayed":
                what = {"attempted": "Attempted", "held": "Held"}.get(r["exception"] or "", "Delayed")
                when, tone, rank = (f"{what} · now {_span(exp, end, today)}" if exp else what), "warn", 1
            elif exp == today:
                when, tone, rank = ("Out for delivery" if status == "out_for_delivery" else "Arriving today"), "glow", 1
            elif exp == today + timedelta(days=1):
                when, tone, rank = "Arriving tomorrow", "", 2
            elif exp is not None:
                when, tone, rank = f"Arriving {_span(exp, end, today)}", "", 3
            else:
                when, tone, rank = LABELS.get(status, status.title()), "", 4
            label = r["item"] + (f" +{r['extra']}" if r["extra"] else "")
            out.append({"id": r["id"], "label": label, "item": r["item"], "extra": r["extra"], "sender": r["sender"],
                        "status": status, "when": when, "tone": tone, "expected": r["expected"],
                        "expected_end": r["expected_end"], "exception": r["exception"] if status == "delayed" else None,
                        "_rank": rank})
        out.sort(key=lambda p: (p["_rank"], p["expected"] or "9999", p["label"]))
        return [{k: v for k, v in p.items() if k != "_rank"} for p in out]

    def exceptions(self, today: date | None = None) -> list[dict[str, Any]]:
        """Carrier trouble from the last three days as heads-up lines: what happened and the next window.
        'Home Assistant Green (UPS): delivery attempted · next window Mon'."""
        today = today or self.clock.now().date()
        out = []
        for r in self.db.query("SELECT * FROM packages WHERE dismissed=0 AND status='delayed' AND exception IS NOT NULL"):
            sent = date.fromisoformat(r["last_sent"][:10])
            if (today - sent).days > 3:
                continue  # old news: the package list still shows it
            exp = date.fromisoformat(r["expected"]) if r["expected"] else None
            end = date.fromisoformat(r["expected_end"]) if r["expected_end"] else exp
            label = r["item"] + (f" +{r['extra']}" if r["extra"] else "")
            who = f" ({r['sender']})" if r["sender"] and r["sender"].lower() not in r["item"].lower() else ""
            happened = EXCEPTION_WORDS.get(r["exception"], "delayed")
            if exp is not None and (end or exp) >= today:
                nxt = f"next window {_span(exp, end, today)}" if end and end != exp else \
                    f"next window {'today' if exp == today else 'tomorrow' if exp == today + timedelta(days=1) else _day(exp, today)}"
            else:
                nxt = "no new date yet"
            text = f"{label}{who}: {happened} · {nxt}"
            out.append({"key": f"pkg:{r['id']}:{r['exception']}:{r['last_sent'][:10]}", "kind": "package",
                        "icon": "package", "tone": "warn", "text": text, "short": f"{label}: {happened}",
                        "rank": 1, "urgent": False, "say": f"Heads up: {text}."})
        return out

    def dismiss(self, package_id: str) -> bool:
        return self.db.execute("UPDATE packages SET dismissed=1 WHERE id=?", (package_id,)).rowcount > 0

    async def rebuild(self) -> dict[str, Any]:
        """Forget every package and re-read the mail from scratch (after the reading rules improve).
        Hidden packages come back if they're still current."""
        self.db.execute("DELETE FROM packages")
        self.db.set_setting("packages.seen", "[]")
        return await self.scan()

    # ------------------------------------------------------------------ the loop
    def start(self, every_min: float = 30) -> None:
        async def loop() -> None:
            await asyncio.sleep(20)  # let startup settle first
            while True:
                try:
                    await self.scan()
                except Exception:  # noqa: BLE001
                    log.exception("package scan failed")
                await asyncio.sleep(every_min * 60)

        self._task = asyncio.get_running_loop().create_task(loop(), name="packages")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)


def register_package_tools(registry: Any, packages: Packages) -> None:
    from ..skills.registry import Tool, obj_schema

    async def listing(a: dict[str, Any], c: Any) -> Any:
        return {"arriving": packages.arriving(), "last_scan": packages.db.get_setting("packages.last_scan")}

    async def dismissing(a: dict[str, Any], c: Any) -> Any:
        return {"dismissed": packages.dismiss(str(a["id"]))}

    registry.register(Tool("packages", "What's on its way to the user: orders and deliveries read from shipping emails "
                                       "(item, sender, status, when it's due, late ones flagged).",
                           obj_schema({}), listing, category="google"))
    registry.register(Tool("package_dismiss", "Hide a package that was misread or isn't the user's, by its id.",
                           obj_schema({"id": {"type": "string"}}, ["id"]), dismissing, category="google"))
