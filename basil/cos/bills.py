"""Energy and utility bills from the user's mail: what each month cost, what was used, and which way it's going.

Rules only, no model call. A mail counts when a utility sends it (matched on the sender, so a bank's "your ACMEPS
payment" doesn't) and it reads like a bill. Amounts and usage are taken only where the mail labels them; nothing is
estimated. Only the parsed numbers are kept, never the body. Real Gmail only; the simulator inbox is made up.
Internet and phone carriers are left out: their mail can't be told apart from a phone bill.
"""
from __future__ import annotations

from ..localpack import L

import asyncio
import json
import logging
import re
from datetime import date
from typing import Any

from .utilities import SERVICES, _sent

log = logging.getLogger(__name__)
KEY = "utilities.bills"
SEEN = "utilities.bills.seen"
KINDS = ("power", "water", "trash")
KEEP = 120

BILL = re.compile(r"\b(bill|statement|invoice|amount due)\b", re.I)
NOT_A_BILL = re.compile(r"payment (was |has been )?(received|confirm|processed|successful|posted)|"
                        r"thank(s| you) for (your )?payment|\bestimate\b|\bquote\b", re.I)
MONEY = r"\$\s?(\d[\d,]*\.\d{2})"
# this period's charges first: "amount due" can include an unpaid balance
AMOUNTS = [re.compile(rf"(?:current|new) charges[^$]{{0,60}}{MONEY}", re.I),
           re.compile(rf"(?:amount due|total due|total amount|bill amount|your bill (?:is|of)|statement balance|"
                      rf"balance due)[^$]{{0,60}}{MONEY}", re.I),
           re.compile(rf"{MONEY}\s+(?:is )?due\b", re.I)]
EARLIER = re.compile(r"\b(previous|prior|last (month|bill|statement))\b", re.I)
USAGE = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(kwh|therms?|gallons)\b(\s*(?:per day|/\s?day|a day))?", re.I)
NOT_THIS_PERIOD = re.compile(r"average|daily|per day|last (month|year)|previous|prior", re.I)
UNITS = {"kwh": "kWh", "therm": "therms", "therms": "therms", "gallons": "gallons"}
QUERY = (L('(from:acmepublicservice OR from:acmeps OR from:"Acme Energies" OR from:northpower OR from:eastpower OR '
         'from:sewerage OR from:water OR from:"Waste Management" OR from:wm OR from:gfl OR from:acmehaulers OR '
         'from:republicservices) (bill OR statement OR invoice OR "amount due")'))
ASK = re.compile(r"^(hey |ok )?(basil[,:]? )?(how (are|'?re) (my |the )?(utility|energy|power) bills|"
                 r"(what (are|'?re) )?(my |the )?(utility|energy|power) bills)( looking| lately)?[?.! ]*$", re.I)


def _amount(text: str) -> float | None:
    for pattern in AMOUNTS:
        for m in pattern.finditer(text):
            label = text[max(0, m.start() - 30):m.start()] + m[0].split("$")[0]
            if not EARLIER.search(re.split(r"[.;\n]\s", label)[-1]):  # "previous statement balance: $80"
                return float(m[1].replace(",", "")) or None
    return None


def _usage(text: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for m in USAGE.finditer(text):
        lead = re.split(r"[.;\n]\s", text[max(0, m.start() - 40):m.start()])[-1]  # this sentence only
        if m[3] or NOT_THIS_PERIOD.search(lead):
            continue
        out.setdefault(UNITS[m[2].lower()], float(m[1].replace(",", "")))
    return out


def bill_sender(mail: dict[str, Any]) -> str | None:
    """The utility kind when this mail is a utility's bill, judged on sender, subject and snippet."""
    sender = str(mail.get("from") or "")
    head = f"{mail.get('subject') or ''} {mail.get('snippet') or ''}"
    if not BILL.search(head) or NOT_A_BILL.search(head):
        return None
    return next((k for k in KINDS if SERVICES[k][1].search(sender)), None)


def parse_bill(mail: dict[str, Any], body: str = "", tz: Any = None) -> dict[str, Any] | None:
    kind = bill_sender(mail)
    sent = _sent(mail.get("date"), tz)
    if kind is None or sent is None:
        return None
    text = f"{mail.get('subject') or ''}\n{body or mail.get('snippet') or ''}"
    sender = str(mail.get("from") or "")
    return {"kind": kind, "provider": sender.split("<")[0].strip(' "')[:60] or kind,
            "month": f"{sent:%Y-%m}", "sent": sent.date().isoformat(), "amount": _amount(text), "usage": _usage(text)}


def _day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%b} {d.day}"


def _month(ym: str, this_year: str) -> str:
    d = date.fromisoformat(f"{ym}-01")
    return f"{d:%B}" if ym[:4] == this_year else f"{d:%B %Y}"


def _against(now: dict[str, Any], then: dict[str, Any]) -> str:
    gap = now["amount"] - then["amount"]
    when = _month(then["month"], now["month"][:4])
    if abs(gap) < 0.005:
        return f"the same as {when}"
    return f"${abs(gap):,.2f} {'more' if gap > 0 else 'less'} than {when}'s ${then['amount']:,.2f}"


class UtilityBills:
    def __init__(self, db: Any, clock: Any, google: Any = None, days: int = 400) -> None:
        self.db = db
        self.clock = clock
        self.google = google  # real Gmail only (the app passes None for the simulator)
        self.days = days
        self._task: asyncio.Task[Any] | None = None

    def _load(self, key: str, empty: Any) -> Any:
        try:
            data = json.loads(self.db.get_setting(key, "") or "null")
        except ValueError:
            return empty
        return data if isinstance(data, type(empty)) else empty

    def ingest(self, bill: dict[str, Any]) -> bool:
        """One bill per provider per month; the newest wins, but never loses an amount to a mail without one.
        shortcut: two accounts at one provider share a slot, key by account number if the user ever has two."""
        bills = self._load(KEY, {})
        slot = f"{bill['kind']}|{bill['provider'].lower()}|{bill['month']}"
        cur = bills.get(slot)
        if cur and (cur["amount"] is not None, cur["sent"]) > (bill["amount"] is not None, bill["sent"]):
            return False
        if cur == bill:
            return False
        bills[slot] = bill
        newest = sorted(bills.items(), key=lambda kv: kv[1]["sent"])[-KEEP:]
        self.db.set_setting(KEY, json.dumps(dict(newest)))
        return True

    async def scan(self) -> dict[str, Any]:
        if self.google is None:
            return {"ok": False, "reason": "Gmail isn't connected"}
        mails = await self.google.emails(hours=24 * self.days, limit=60, query=QUERY)
        seen: list[str] = self._load(SEEN, [])
        changed = 0
        for mail in mails:
            msg_id = str(mail.get("id") or "")
            if msg_id in seen or bill_sender(mail) is None:
                continue
            try:
                body = await self.google.message_text(msg_id)
            except Exception:  # noqa: BLE001  not marked seen, so the next scan tries again
                log.warning("couldn't read bill mail %s", msg_id, exc_info=True)
                continue
            bill = parse_bill(mail, body, self.clock.now().tzinfo)
            if bill:
                changed += self.ingest(bill)
            seen.append(msg_id)
        self.db.set_setting(SEEN, json.dumps(seen[-300:]))
        return {"ok": True, "changed": changed}

    def trend(self) -> list[dict[str, Any]]:
        """Each provider's latest bill, compared with the one before it and the same month a year earlier."""
        series: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for bill in self._load(KEY, {}).values():
            series.setdefault((bill["kind"], bill["provider"].lower()), []).append(bill)
        out = []
        for (kind, _), bills in sorted(series.items()):
            bills.sort(key=lambda b: b["month"])
            last = bills[-1]
            label = SERVICES[kind][0]
            if last["amount"] is None:
                line = f"{label}: {last['provider']} sent a bill {_day(last['sent'])}; the email shows no amount"
            else:
                line = f"{label}: ${last['amount']:,.2f} from {last['provider']} on {_day(last['sent'])}"
                if last["usage"]:
                    line += " for " + " and ".join(f"{v:,.0f} {u}" for u, v in last["usage"].items())
                priced = [b for b in bills[:-1] if b["amount"] is not None]
                year_ago = f"{int(last['month'][:4]) - 1}{last['month'][4:]}"
                compare = priced[-1:] + [b for b in priced[:-1] if b["month"] == year_ago]
                if compare:
                    line += ", " + " and ".join(_against(last, b) for b in compare)
            out.append({"kind": kind, "label": label, "line": line, "history": bills[-13:]})
        return out

    def answer(self, text: str) -> str:
        """'utility bills' answered from the parsed mail, with no model call."""
        if not ASK.match(text.strip()):
            return ""
        if self.google is None:
            return "Gmail isn't connected, so I can't read your bills."
        rows = self.trend()
        if not rows:
            return "No power, water or trash bills found in your email yet."
        return ". ".join(r["line"] for r in rows) + "."

    def start(self, every_hours: float = 12) -> None:
        async def loop() -> None:
            await asyncio.sleep(90)
            while True:
                try:
                    await self.scan()
                except Exception:  # noqa: BLE001
                    log.exception("bill scan failed")
                await asyncio.sleep(every_hours * 3600)

        if self.google is not None:
            self._task = asyncio.get_running_loop().create_task(loop(), name="utility-bills")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)


def register_bill_tools(registry: Any, bills: UtilityBills) -> None:
    from ..skills.registry import Tool, obj_schema

    async def utility_bills(a: dict[str, Any], c: Any) -> Any:
        if bills.google is not None:
            await bills.scan()
        return {"services": bills.trend(), "connected": bills.google is not None,
                "note": "Parsed from bill emails; a service that isn't listed has sent none Basil could read."}

    registry.register(Tool(
        "utility_bills", "Power and gas, water and sewer, and trash bills from the user's email: each latest amount and "
        "usage, the change from the bill before and from a year earlier, and up to 13 months of history.",
        obj_schema({}), utility_bills, category="google"))
