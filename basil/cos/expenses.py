"""Business receipts and expenses: the user says which vendors are business ("Squarespace is a business expense"),
and Basil totals their email receipts by month. Read-only on Gmail, rules only, no model call, no tax advice.

Only a vendor the user named is ever counted, and only a receipt mail that labels its amount (the same reader as the
subscriptions radar), so the total says it comes from receipt emails: a cash or card charge with no mail isn't in it.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, timedelta
from typing import Any

from .subscriptions import _series, parse_charge

log = logging.getLogger(__name__)
KEY = "expenses.vendors"
_VENDOR = r"(?P<vendor>[a-z0-9][a-z0-9 .&'-]{1,39}?)"
_TAG = (re.compile(rf"^{_VENDOR} is (?:a )?business (?:expense|vendor)$", re.I),
        re.compile(rf"^(?:tag|count|mark) {_VENDOR} as (?:a )?business(?: expense| vendor)?$", re.I))
_UNTAG = (re.compile(rf"^{_VENDOR} (?:is not|isn't) (?:a )?business (?:expense|vendor)$", re.I),
          re.compile(rf"^(?:untag|stop counting) {_VENDOR}(?: as (?:a )?business(?: expense| vendor)?)?$", re.I))
_ASK = re.compile(r"^(?:(?:what(?:'s| are| were)|how much (?:are|were)|show(?: me)?) )?(?:my )?business "
                  r"(?:expenses|receipts)(?: (?P<when>this month|last month|this year))?$", re.I)
_VAGUE = {"that", "this", "it", "that one", "this one", "everything", "nothing", "what", "which"}


class Expenses:
    def __init__(self, db: Any, clock: Any, google: Any = None) -> None:
        self.db, self.clock = db, clock
        self.undo: Any = None  # set by the app
        self.google = google  # real Gmail only (the app passes None for the simulator)

    def vendors(self) -> list[str]:
        try:
            return list(json.loads(self.db.get_setting(KEY, "[]") or "[]"))
        except ValueError:
            return []

    def tag(self, vendor: str, on: bool = True) -> bool:
        """True when the list changed."""
        name = " ".join(re.sub(r"[^a-z0-9 .&'-]", " ", vendor.lower()).split())[:40]
        if len(name) < 2 or name in _VAGUE:
            raise ValueError("name the vendor, like \"Squarespace is a business expense\"")
        have = self.vendors()
        if on == (name in have):
            return False
        self.db.set_setting(KEY, json.dumps(sorted([*have, name]) if on else [v for v in have if v != name]))
        return True

    async def charges(self, start: date, end: date) -> list[dict[str, Any]]:
        """Receipts from the named vendors sent between the two days."""
        now = self.clock.now()
        hours = 24 * ((now.date() - start).days + 1)
        found: list[dict[str, Any]] = []
        seen: set[str] = set()
        for vendor in self.vendors():
            query = f'from:"{vendor}" (receipt OR invoice OR charged OR payment) -in:sent'
            for mail in await self.google.emails(hours=hours, limit=100, query=query):
                msg_id = str(mail.get("id") or "")
                if msg_id in seen or vendor not in str(mail.get("from") or "").lower():
                    continue
                seen.add(msg_id)
                charge = parse_charge(mail, await self.google.message_text(msg_id), now.tzinfo)
                if charge and start.isoformat() <= charge["sent"] <= end.isoformat():
                    found.append(charge)
        # an invoice and then its payment confirmation are one charge
        return sorted((c for series in _series(found) for c in series), key=lambda c: c["sent"])

    def period(self, when: str) -> tuple[date, date, str]:
        today = self.clock.now().date()
        if when == "this year":
            return date(today.year, 1, 1), today, f"in {today.year}"
        if when == "last month":
            end = today.replace(day=1) - timedelta(days=1)
            return end.replace(day=1), end, f"in {end:%B}"
        return today.replace(day=1), today, f"in {today:%B} so far"

    async def summary(self, when: str = "this month") -> str:
        if not self.vendors():
            return ("No business vendors named yet. Tell me one, like \"Squarespace is a business expense\", and "
                    "I'll total its receipts.")
        if self.google is None:
            return "Gmail isn't connected, so I can't read your receipts."
        start, end, label = self.period(when)
        try:
            rows = await self.charges(start, end)
        except Exception:  # noqa: BLE001  a half-read total would be wrong, so say nothing but this
            log.warning("expense receipts couldn't be read", exc_info=True)
            return "I couldn't read your receipts just now."
        if not rows:
            return f"No receipt emails from your business vendors {label}."
        by: dict[str, float] = {}
        for c in rows:
            by[c["merchant"]] = by.get(c["merchant"], 0.0) + c["amount"]
        parts = "; ".join(f"{m} ${v:,.2f}" for m, v in sorted(by.items(), key=lambda kv: -kv[1]))
        count = f"{len(rows)} receipt{'' if len(rows) == 1 else 's'}"
        return f"Business expenses {label}: ${sum(by.values()):,.2f} from {count} in your email. {parts}."

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        if not person:
            return None
        t = re.sub(r"^\s*(?:hey |ok |okay )?basil[, ]+", "", text.strip().replace("’", "'"), flags=re.I).rstrip("?.! ")
        if m := _ASK.match(t):
            return await self.summary((m.group("when") or "this month").lower()), "business_expenses"
        for patterns, on in ((_UNTAG, False), (_TAG, True)):
            if m := next(filter(None, (p.match(t) for p in patterns)), None):
                vendor = m.group("vendor")
                old = self.db.get_setting(KEY)
                try:
                    changed = self.tag(vendor, on)
                except ValueError:
                    return None  # "that is a business expense": the brain knows what "that" was
                if self.undo is not None:
                    await self.undo.record_setting(KEY, old, f"business vendor change: {vendor}")
                if on:
                    said = f"{vendor} counts as business now." if changed else f"{vendor} already counts."
                else:
                    said = f"I stopped counting {vendor}." if changed else f"{vendor} wasn't being counted."
                return said, "business_expenses"
        return None


def register_expense_tools(registry: Any, expenses: Expenses) -> None:
    from ..skills.registry import Tool, obj_schema

    async def handle(a: dict[str, Any], c: Any) -> Any:
        action = str(a.get("action") or "total")
        if action in ("tag", "untag"):
            try:
                expenses.tag(str(a.get("vendor") or ""), action == "tag")
            except ValueError as exc:
                return {"error": str(exc)}
            return {"vendors": expenses.vendors()}
        return {"summary": await expenses.summary(str(a.get("when") or "this month")), "vendors": expenses.vendors(),
                "note": "From receipt emails of vendors the user named. Report, don't give tax advice."}

    registry.register(Tool(
        "business_expenses",
        "The user's business receipts: total their email receipts from the vendors they marked as business. Actions: total "
        "(when: this month, last month, this year), tag or untag (vendor).",
        obj_schema({"action": {"type": "string", "enum": ["total", "tag", "untag"]}, "vendor": {"type": "string"},
                    "when": {"type": "string", "enum": ["this month", "last month", "this year"]}}),
        handle, category="google"))
