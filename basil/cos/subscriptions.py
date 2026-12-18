"""Bills and subscriptions radar: recurring charges found in email receipts, renewal dates on key dates.

Rules only, no model call. A charge counts when a receipt-like mail labels its amount. It is recurring only when the
same sender charged about the same on a monthly or yearly rhythm, or one receipt states its next renewal date. Only
merchant, amount and dates are kept, never the body. Yearly and stated yearly-or-unknown renewals go on key dates once
(removing one there keeps it removed); monthly charges don't, they'd be noise. Utilities are cos/bills.py's.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any

from .utilities import SERVICES, _sent

log = logging.getLogger(__name__)
KEY = "subscriptions.charges"
SEEN = "subscriptions.seen"
DATED = "subscriptions.dated"
KEEP = 300
QUERY = ('(subscription OR membership OR renews OR renewal OR "next billing" OR "your receipt") '
         '(receipt OR invoice OR charged OR payment OR renews) -in:sent')
RECEIPT = re.compile(r"\b(receipt|invoice|subscription|membership|renew(?:s|al|ed)?|you(?:'ve| have)? paid|"
                     r"charged)\b", re.I)
NOT_A_CHARGE = re.compile(r"refund|payment (?:failed|declined)|declined|% off|\bsave \$|\boffer\b|\bsale\b|"
                          r"statement is (?:ready|available)|credit card (?:statement|bill|payment)|minimum payment|"
                          r"autopay (?:reminder|scheduled|enrollment)", re.I)
SUBSCRIPTION = re.compile(r"subscription|membership|renew|next billing|billed (?:monthly|annually|yearly)", re.I)
_MONEY = r"(?:USD\s?)?\$\s?(\d[\d,]*\.\d{2})"
AMOUNTS = (re.compile(rf"\b(?:total(?: charged| paid)?|amount (?:charged|paid|billed)|you(?:'ve| have)? paid|"
                      rf"you were charged|charged)\b[^$\n]{{0,40}}{_MONEY}", re.I),
           re.compile(rf"{_MONEY}\s*(?:/|per |a )(?:month|mo\b|year|yr\b)", re.I))
_DATE = r"((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? \d{1,2},? \d{4}|\d{4}-\d{2}-\d{2})"
RENEWS = re.compile(rf"(?:renews?(?: automatically)?|next (?:billing|payment|charge)(?: date)?|will be charged"
                    rf"(?: again)?)\b[^.\n\d]{{0,30}}?{_DATE}", re.I)
_ASK = re.compile(r"^(?:(?:what|which) subscriptions (?:do i have|am i paying(?: for)?)|what am i subscribed to|"
                  r"(?:show me )?my subscriptions|(?:what|which) subscriptions renew(?: soon| next)?|what renews soon)$",
                  re.I)
_MONTH_ASK = re.compile(r"^(?:what(?:'s| is)?|which subscriptions?) (?:renews?|renewing) this month$", re.I)

# one mail a month ahead of its date means "monthly" only when it says so, or it's the receipt for a charge
MONTHLY = re.compile(r"\bmonthly\b|(?:/|per |a |each |every )\s?(?:month\b|mo\b)", re.I)
PAID = re.compile(r"\b(?:receipt|invoice|you(?:'ve| have)? paid|payment received)\b", re.I)


def _day(text: str) -> date | None:
    t = text.replace(".", "").replace(",", "")
    for fmt in ("%Y-%m-%d", "%b %d %Y", "%B %d %Y"):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            continue
    return None


def parse_charge(mail: dict[str, Any], body: str = "", tz: Any = None) -> dict[str, Any] | None:
    sender = str(mail.get("from") or "")
    head = f"{mail.get('subject') or ''} {mail.get('snippet') or ''}"
    sent = _sent(mail.get("date"), tz)
    if sent is None or not RECEIPT.search(head) or NOT_A_CHARGE.search(head):
        return None
    if any(SERVICES[k][1].search(sender) for k in ("power", "water", "trash")):
        return None
    text = f"{head}\n{body}"
    found = next((m for p in AMOUNTS if (m := p.search(text))), None)
    amount = float(found[1].replace(",", "")) if found else 0.0
    if not amount:
        return None
    renews = RENEWS.search(text)
    day = _day(renews[1]) if renews else None
    merchant = sender.split("<")[0].strip(' "')[:60] or sender[:60]
    return {"merchant": merchant, "amount": amount, "sent": sent.date().isoformat(),
            "renews": day.isoformat() if day and day > sent.date() else "",
            "says_subscription": bool(SUBSCRIPTION.search(text)),
            "monthly": bool(MONTHLY.search(text) or PAID.search(head))}


def _rhythm(gap: int) -> str:
    return "month" if 26 <= gap <= 35 else "year" if 350 <= gap <= 380 else ""


def _series(charges: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Each merchant's charges split by amount (two plans are two series; a price rise stays in its own), with the
    second mail about one charge (an invoice, then its payment confirmation) folded into it."""
    out: list[list[dict[str, Any]]] = []
    for c in sorted(charges, key=lambda c: c["sent"]):
        near = [s for s in out if s[-1]["merchant"].lower() == c["merchant"].lower()
                and abs(c["amount"] - s[-1]["amount"]) <= 0.35 * s[-1]["amount"]]
        if not near:
            out.append([c])
            continue
        series = min(near, key=lambda s: abs(c["amount"] - s[-1]["amount"]))
        last = series[-1]
        gap = (date.fromisoformat(c["sent"]) - date.fromisoformat(last["sent"])).days
        if gap <= 5 and abs(c["amount"] - last["amount"]) < 0.01:
            series[-1] = {**c, "sent": last["sent"], "renews": c["renews"] or last["renews"],
                          "says_subscription": c["says_subscription"] or last["says_subscription"],
                          "monthly": bool(c.get("monthly") or last.get("monthly"))}
        else:
            series.append(c)
    return out


def recurring(charges: list[dict[str, Any]], today: date) -> list[dict[str, Any]]:
    """One row per merchant that charges on a rhythm (or states its renewal), still current as of ``today``."""
    out = []
    for rows in _series(charges):
        last = rows[-1]
        sent = date.fromisoformat(last["sent"])
        every, before = "", None
        if len(rows) > 1:
            prev = rows[-2]
            every = _rhythm((sent - date.fromisoformat(prev["sent"])).days)
            if every and abs(last["amount"] - prev["amount"]) >= 0.01:
                before = prev["amount"]
        nxt = last["renews"]
        if not every and nxt and len(rows) > 1:  # a notice ahead of the date: the receipt before it sets the rhythm
            every = _rhythm((date.fromisoformat(nxt) - date.fromisoformat(rows[-2]["sent"])).days)
        if not every and not (nxt and last["says_subscription"]):
            continue
        if not every and nxt:
            every = _rhythm((date.fromisoformat(nxt) - sent).days)
            if every == "month" and not last.get("monthly"):
                every = ""  # a renewal notice sent a month ahead: how often it renews isn't known
        if not nxt and every:
            nxt = (sent + timedelta(days=30 if every == "month" else 365)).isoformat()
        if date.fromisoformat(nxt) < today - timedelta(days=10):
            continue  # no charge when one was due: it ended, or the receipt stopped coming
        out.append({"merchant": last["merchant"], "amount": last["amount"], "every": every, "next": nxt,
                    "stated": bool(last["renews"]), "before": before})
    return sorted(out, key=lambda r: r["next"])


def _short(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%b} {d.day}"


def line(r: dict[str, Any]) -> str:
    rate = f" a {r['every']}" if r["every"] else ""
    changed = f", was ${r['before']:,.2f}" if r["before"] else ""
    year = f", {r['next'][:4]}" if r["every"] == "year" else ""
    due = f"{'renews' if r['stated'] else 'next around'} {_short(r['next'])}{year}"
    return f"{r['merchant']} ${r['amount']:,.2f}{rate}{changed}, {due}"


class Subscriptions:
    def __init__(self, db: Any, clock: Any, google: Any = None, keydates: Any = None, days: int = 400) -> None:
        self.db = db
        self.clock = clock
        self.google = google  # real Gmail only (the app passes None for the simulator)
        self.keydates = keydates
        self.days = days
        self._task: asyncio.Task[Any] | None = None

    def _load(self, key: str) -> list[Any]:
        try:
            data = json.loads(self.db.get_setting(key, "[]") or "[]")
        except ValueError:
            return []
        return data if isinstance(data, list) else []

    async def scan(self) -> dict[str, Any]:
        if self.google is None:
            return {"ok": False, "reason": "Gmail isn't connected"}
        mails = await self.google.emails(hours=24 * self.days, limit=120, query=QUERY)
        seen: list[str] = self._load(SEEN)
        charges: list[dict[str, Any]] = self._load(KEY)
        added = 0
        for mail in mails:
            msg_id = str(mail.get("id") or "")
            if msg_id in seen:
                continue
            try:
                body = await self.google.message_text(msg_id)
            except Exception:  # noqa: BLE001  not marked seen, so the next scan tries again
                log.warning("couldn't read receipt mail %s", msg_id, exc_info=True)
                continue
            charge = parse_charge(mail, body, self.clock.now().tzinfo)
            if charge and charge not in charges:
                charges.append(charge)
                added += 1
            seen.append(msg_id)
        self.db.set_setting(KEY, json.dumps(sorted(charges, key=lambda c: c["sent"])[-KEEP:]))
        self.db.set_setting(SEEN, json.dumps(seen[-600:]))
        self._date_renewals()
        return {"ok": True, "added": added}

    def rows(self) -> list[dict[str, Any]]:
        return recurring(self._load(KEY), self.clock.now().date())

    def _date_renewals(self) -> None:
        """A coming renewal that isn't monthly goes on key dates, once per merchant and date."""
        if self.keydates is None:
            return
        dated: list[str] = self._load(DATED)
        today = self.clock.now().date().isoformat()
        for r in self.rows():
            key = f"{r['merchant'].lower()}|{r['next']}"
            if r["every"] == "month" or r["next"] < today or key in dated:
                continue
            self.keydates.add(r["next"], f"{r['merchant']} renews (${r['amount']:,.2f})", warn_days=14,
                              tag="subscription", source="email receipt")
            dated.append(key)
        self.db.set_setting(DATED, json.dumps(dated[-100:]))

    def summary(self) -> str:
        rows = self.rows()
        if not rows:
            return "No recurring charges found in your email receipts yet."
        monthly = sum(r["amount"] for r in rows if r["every"] == "month")
        head = f"{len(rows)} recurring in your receipts" + (f", ${monthly:,.2f} of it monthly" if monthly else "")
        more = f"; and {len(rows) - 6} more" if len(rows) > 6 else ""
        return f"{head}: " + "; ".join(line(r) for r in rows[:6]) + more + "."

    def this_month(self) -> str:
        """What is still to renew between today and the end of the month, with its total."""
        today = self.clock.now().date()
        due = [r for r in self.rows() if r["next"][:7] == f"{today:%Y-%m}" and r["next"] >= today.isoformat()]
        if not due:
            return f"Nothing else in your email receipts renews in {today:%B}."
        parts = "; ".join(f"{r['merchant']} ${r['amount']:,.2f} {'on' if r['stated'] else 'around'} {_short(r['next'])}"
                          for r in due)
        return f"Still to renew in {today:%B}: {parts}. That's ${sum(r['amount'] for r in due):,.2f}."

    async def answer(self, text: str) -> str | None:
        t = re.sub(r"^\s*(?:hey |ok |okay )?basil[, ]+", "", text.strip(), flags=re.I).rstrip("?.! ")
        month = bool(_MONTH_ASK.match(t))
        if not month and not _ASK.match(t):
            return None
        if self.google is None:
            return "Gmail isn't connected, so I can't read your receipts."
        if not self._load(SEEN):
            try:
                await self.scan()
            except Exception:  # noqa: BLE001
                log.warning("subscription scan failed", exc_info=True)
                return "I couldn't read your receipts just now."
        return self.this_month() if month else self.summary()

    def start(self, every_hours: float = 24) -> None:
        async def loop() -> None:
            await asyncio.sleep(150)
            while True:
                try:
                    await self.scan()
                except Exception:  # noqa: BLE001
                    log.exception("subscription scan failed")
                await asyncio.sleep(every_hours * 3600)

        if self.google is not None:
            self._task = asyncio.get_running_loop().create_task(loop(), name="subscriptions")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)


def register_subscription_tools(registry: Any, subs: Subscriptions) -> None:
    from ..skills.registry import Tool, obj_schema

    async def subscriptions(a: dict[str, Any], c: Any) -> Any:
        if subs.google is not None:
            await subs.scan()
        return {"recurring": subs.rows(), "connected": subs.google is not None,
                "note": "Parsed from receipt emails only; a charge with no receipt isn't here. Report, don't advise."}

    registry.register(Tool(
        "subscriptions", "Recurring charges and subscriptions found in the user's email receipts: amount, monthly or "
        "yearly, next renewal, and a price that changed.", obj_schema({}), subscriptions, category="google"))
