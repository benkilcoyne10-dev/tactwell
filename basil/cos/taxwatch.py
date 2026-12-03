"""Property tax assessments and insurance renewals from the user's mail, each against the year before.

Rules only. An amount is taken only where the mail labels it (premium, assessed value, tax); the year before comes
from the same mail when it says, else from the same sender's notice about a year earlier. Only the sender's name, the
date and the numbers are kept. Heads-up speaks once there's a change to show. Real Gmail only.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any

from .utilities import _sent

log = logging.getLogger(__name__)
KEY = "taxwatch.notices"
SEEN = "taxwatch.seen"
EVERY = timedelta(hours=12)
FRESH_DAYS = 7  # how long a new notice stays in heads-up
YEAR = (240, 550)  # days apart for two notices to count as one year and the next
QUERY = ('{"property tax" reassessment "assessed value" "notice of assessment" "policy renewal" '
         '"renewal premium" "your renewal"}')
MONEY = r"\$\s?(\d{1,3}(?:,\d{3})+(?:\.\d{2})?|\d+(?:\.\d{2})?)"
KINDS = {
    "assessment": ("assessed value", re.compile(r"(?:re)?assess(?:ment|ed value)", re.I),
                   r"(?:assessed value|total assessment|new assessment)"),
    "property tax": ("property tax", re.compile(r"property tax", re.I),
                     r"(?:property tax(?:es)?(?: bill| amount| due)?|total tax(?:es)?(?: due)?)"),
    "insurance": ("insurance premium",
                  re.compile(r"(?=.*renew)(?=.*(?:\binsur(?:ance|er|ed)\b|(?<!privacy )(?<!refund )(?<!cancellation )"
                             r"\bpolicy\b))", re.I | re.S),
                  r"(?:premium)"),
}
POLICY = re.compile(r"\b(auto|car|vehicle|home(?:owners?)?|renters?|life|motorcycle|boat|umbrella)\b", re.I)
SAME_POLICY = {"car": "auto", "vehicle": "auto", "homeowner": "home", "homeowners": "home", "renter": "renters"}
ADS = re.compile(r"\bquote\b|\bsave (?:up to|\$|on)|\boffer\b|\bswitch (?:and|to)\b|starting at|as low as", re.I)
OLD = r"(?:previous|prior|last year'?s?|expiring)"
# "increased by $120": the size of the change, never the new figure
CHANGE_BY = rf"(?:(?:increas|decreas|chang|rais|lower|reduc)\w*|went (?:up|down)|rose|up|down)\s+by\s+{MONEY}"
_ASK = re.compile(r"^(?:(?:how(?:'s| are| is) |what(?:'s| is| are) )my |(?:my |the )?)(?:property tax(?:es)?|(?:home|auto|renters)?"
                  r" ?insurance renewals?|tax and insurance(?: notices)?|assessment)(?: changed?| looking)?$", re.I)


def _number(pattern: str, text: str) -> float | None:
    m = re.search(pattern, text, re.I)
    return float(m[1].replace(",", "")) if m else None


def parse_notice(mail: dict[str, Any], body: str = "", tz: Any = None) -> dict[str, Any] | None:
    subject = str(mail.get("subject") or "")
    head = f"{subject} {mail.get('snippet') or ''}"
    sent = _sent(mail.get("date"), tz)
    who = f"{head} {mail.get('from') or ''}"  # "State Farm Insurance" may be the only place it says so
    kind = next((k for k, (_, about, _) in KINDS.items() if about.search(who)), None)
    if kind is None or sent is None or ADS.search(head):
        return None
    text = " ".join(f"{subject}. {body or mail.get('snippet') or ''}".split())
    label = KINDS[kind][2]
    # "previous premium $900" is last year's figure, so it's taken out before this year's is read
    old_rx = rf"{OLD}\s+(?:annual |total )?{label}[^$.]{{0,40}}{MONEY}"
    previous = _number(old_rx, text)
    rest = re.sub(CHANGE_BY, " ", re.sub(old_rx, " ", text, flags=re.I), flags=re.I)
    moved = re.search(rf"{label}[^$.]{{0,60}}?\bfrom\s+{MONEY}\s+to\s+{MONEY}", rest, re.I)
    if moved:
        previous, amount = (float(moved[i].replace(",", "")) for i in (1, 2))
    else:
        amount = _number(rf"\bnew\s+(?:annual |total )?{label}[^$.]{{0,60}}{MONEY}", rest)
        if amount is None:
            amount = _number(rf"{label}[^$.]{{0,60}}{MONEY}", rest)
    if amount is None:
        return None
    sender = str(mail.get("from") or "").split("<")[0].strip(' "')[:60] or "an unnamed sender"
    found = POLICY.search(head) if kind == "insurance" else None
    policy = SAME_POLICY.get(found[1].lower(), found[1].lower()) if found else ""
    return {"id": str(mail.get("id") or ""), "kind": kind, "sender": sender, "sent": sent.date().isoformat(),
            "amount": amount, "previous": previous, "policy": policy}


def _money(value: float) -> str:
    return f"${value:,.0f}" if value == int(value) else f"${value:,.2f}"


class TaxWatch:
    def __init__(self, db: Any, clock: Any, google: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.google = google  # real Gmail only (the app passes None for the simulator)
        self.checked: datetime | None = None

    def _load(self, key: str) -> list[Any]:
        try:
            data = json.loads(self.db.get_setting(key, "") or "[]")
        except ValueError:
            return []
        return data if isinstance(data, list) else []

    async def scan(self) -> None:
        now = self.clock.now()
        if self.google is None or (self.checked is not None and now - self.checked < EVERY):
            return
        seen: list[str] = self._load(SEEN)
        for mail in await self.google.emails(hours=24 * 800, limit=40, query=QUERY):
            msg_id = str(mail.get("id") or "")
            if msg_id in seen:
                continue
            head = f"{mail.get('subject') or ''} {mail.get('snippet') or ''}"
            who = f"{head} {mail.get('from') or ''}"
            if not ADS.search(head) and any(about.search(who) for _, about, _ in KINDS.values()):
                try:
                    body = await self.google.message_text(msg_id)
                except Exception:  # noqa: BLE001 - not marked seen, so the next scan tries it again
                    log.warning("couldn't read notice mail %s", msg_id, exc_info=True)
                    continue
                notice = parse_notice(mail, body, now.tzinfo)
                if notice:
                    others = [n for n in self._load(KEY) if n["id"] != msg_id]  # two scans can overlap
                    self.db.set_setting(KEY, json.dumps((others + [notice])[-60:]))
            seen.append(msg_id)
            self.db.set_setting(SEEN, json.dumps(seen[-200:]))  # each one kept, so a cut-off scan resumes
        self.checked = now

    def notices(self) -> list[dict[str, Any]]:
        """The latest notice per kind, sender and policy, with the year before it and the change when both are known."""
        series: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
        for n in sorted(self._load(KEY), key=lambda n: n["sent"]):
            series.setdefault((n["kind"], n["sender"].lower(), n.get("policy", "")), []).append(n)
        out = []
        for rows in series.values():
            last = dict(rows[-1])
            if last["previous"] is None:
                day = date.fromisoformat(last["sent"])
                last["previous"] = next(
                    (r["amount"] for r in reversed(rows[:-1])
                     if YEAR[0] <= (day - date.fromisoformat(r["sent"])).days <= YEAR[1]), None)
            sent = date.fromisoformat(last["sent"])
            line = (f"{last['sender']}, {sent:%b} {sent.day}: {KINDS[last['kind']][0]} {_money(last['amount'])}")
            last["change"] = None
            if last["previous"]:
                gap = last["amount"] - last["previous"]
                last["change"] = gap
                line += (", the same as the year before" if abs(gap) < 0.005 else
                         f", {'up' if gap > 0 else 'down'} {_money(abs(gap))} ({abs(gap) / last['previous']:.0%}) "
                         f"from {_money(last['previous'])}")
            else:
                line += ", with no figure from the year before"
            out.append({**last, "line": line})
        return sorted(out, key=lambda n: n["sent"], reverse=True)

    async def heads_up(self, now: datetime) -> list[dict[str, Any]]:
        try:
            await asyncio.wait_for(self.scan(), 8)
        except Exception:  # noqa: BLE001 - what's already saved still shows
            log.debug("tax and insurance mail scan failed", exc_info=True)
        since = (now.date() - timedelta(days=FRESH_DAYS)).isoformat()
        return [{"key": f"taxwatch:{n['id']}", "kind": "deadline", "icon": "tasks",
                 "tone": "warn" if n["change"] > 0 else "", "text": n["line"], "rank": 6, "urgent": False}
                for n in self.notices() if n["sent"] >= since and n["change"]][:2]

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        if not person or not _ASK.match(text.strip().rstrip("?.! ")):
            return None
        if self.google is None:
            return "Gmail isn't connected, so I can't read those notices.", "taxwatch"
        try:
            await asyncio.wait_for(self.scan(), 8)
        except Exception:  # noqa: BLE001
            log.debug("tax and insurance mail scan failed", exc_info=True)
            if not self._load(KEY):
                return "I couldn't check your mail just now.", "taxwatch"
        rows = self.notices()
        if not rows:
            return "No property tax, assessment or insurance renewal amount found in your email.", "taxwatch"
        return ". ".join(n["line"] for n in rows[:4]) + ".", "taxwatch"


def register_taxwatch_tools(registry: Any, watch: TaxWatch) -> None:
    from ..skills.registry import Tool, obj_schema

    async def listing(a: dict[str, Any], c: Any) -> Any:
        await watch.scan()
        return {"notices": watch.notices(), "mail_connected": watch.google is not None}

    registry.register(Tool(
        "tax_insurance_notices", "Property tax, assessment and insurance renewal amounts found in the user's mail, each "
        "against the year before.", obj_schema(), listing, category="cos", meta={"untrusted": True}))
