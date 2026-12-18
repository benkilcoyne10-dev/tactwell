"""Move-in week runway: utility and internet confirmations pulled from the user's mail as they arrive.

Rules only, no model call: a provider match (sender or subject) plus a status word (confirmed, install
scheduled, action needed). Real Gmail only; the simulator inbox is made up. Only the parsed line is kept
(provider, status, date, subject), never the body. The move-in card shows each service the user needs at the
new place (power and gas, internet, water and sewer, trash) as confirmed, booked for a date, waiting on
him, or not heard from yet. That last one is information he can't easily see; it's shown, never pushed.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from typing import Any

from ..localpack import L, own

log = logging.getLogger(__name__)
KEY = "movein.utilities"
SEEN = "movein.utilities.seen"

# kind → (label, provider pattern matched against sender + subject)
SERVICES: dict[str, tuple[str, re.Pattern[str]]] = {
    "power": ("Power & gas", re.compile(L(r"acme public service|\bacmeps\b|acme energies|acme energy group|northpower|eastpower"), re.I)),
    "internet": ("Internet", re.compile(L(r"spectrum|charter|xfinity|comcast|at&t|\batt\b|t-mobile|verizon|starlink|"
                                        r"frontier|acme wireless|acmecell|tds telecom"), re.I)),
    "water": ("Water & sewer", re.compile(own("utilities.water", r"(metropolitan )?sewerage|sanitary district|"
                                                              r"water utility"), re.I)),
    "trash": ("Trash", re.compile(L(r"waste management|\bwm\.com|acmehauler'?s|gfl environmental|republic services"), re.I)),
}
NEEDS = re.compile(r"action (required|needed)|verify|complete your|finish (setting|your)|missing|"
                   r"couldn'?t|unable to|declined|past due", re.I)
INSTALL = re.compile(r"install|appointment|technician|tech visit|scheduled", re.I)
CONFIRMED = re.compile(r"confirm|welcome|start(s|ing)? service|service (is )?(set|active|scheduled)|order (received|placed)|"
                       r"you'?re all set|account (created|opened)|activated|is on", re.I)
MONTH = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})\b", re.I)
SLASH = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b")
MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                          "nov", "dec"])}
QUERY = (L('(Spectrum OR Xfinity OR "AT&T" OR T-Mobile OR Verizon OR Starlink OR "Acme Public Service" OR ACMEPS '
         'OR "Acme Energies" OR sewerage OR "water utility" OR "Waste Management" OR GFL) '
         '(confirm OR confirmation OR scheduled OR appointment OR install OR welcome OR "start service" OR action)'))


def _sent(value: Any, tz: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        try:
            moment = parsedate_to_datetime(text)
        except (TypeError, ValueError):
            return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=tz)
    return moment.astimezone(tz) if tz is not None else moment


def _when(text: str, sent: date) -> str | None:
    """The first future-ish date in the text (May 2, 5/02), placed in the right year."""
    m = MONTH.search(text)
    if m:
        month, day = MONTHS[m[1].lower()[:3]], int(m[2])
    else:
        s = SLASH.search(text)
        if not s:
            return None
        month, day = int(s[1]), int(s[2])
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    year = sent.year + (1 if month < sent.month - 1 else 0)  # a January date in a December mail is next year
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def parse_utility(mail: dict[str, Any], tz: Any = None) -> dict[str, Any] | None:
    sender, subject = str(mail.get("from") or ""), str(mail.get("subject") or "")
    snippet = str(mail.get("snippet") or "")
    head = f"{sender} {subject}"
    kind = next((k for k, (_, pat) in SERVICES.items() if pat.search(head)), None)
    if kind is None:
        return None
    text = f"{subject} {snippet}"
    sent = _sent(mail.get("date"), tz)
    if sent is None:
        return None
    if NEEDS.search(text):
        status = "needs_you"
    elif INSTALL.search(text):
        status = "booked"
    elif CONFIRMED.search(text):
        status = "confirmed"
    else:
        return None  # a bill or a promo from the provider, not a setup step
    return {"kind": kind, "status": status, "provider": sender.split("<")[0].strip()[:60] or kind,
            "subject": subject.strip()[:140], "on": _when(text, sent.date()) if status == "booked" else None,
            "sent": sent.isoformat(timespec="minutes"), "mail_id": str(mail.get("id") or "")}


RANK = {"needs_you": 3, "booked": 2, "confirmed": 1}


class MoveInUtilities:
    def __init__(self, db: Any, clock: Any, google: Any = None, bus: Any = None, days: int = 45) -> None:
        self.db = db
        self.clock = clock
        self.google = google  # real Gmail only (the app passes None for the simulator)
        self.bus = bus
        self.days = days
        self._task: asyncio.Task[Any] | None = None

    def _state(self) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(KEY, "{}") or "{}")
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}

    def ingest(self, mails: list[dict[str, Any]]) -> int:
        """Fold parsed mails into the per-service state; the newest mail for a service wins."""
        state = self._state()
        tz = self.clock.now().tzinfo
        changed = 0
        for item in sorted(filter(None, (parse_utility(m, tz) for m in mails)), key=lambda i: i["sent"]):
            cur = state.get(item["kind"])
            if cur and cur.get("sent", "") > item["sent"]:
                continue
            if cur == item:
                continue
            state[item["kind"]] = item
            changed += 1
        if changed:
            self.db.set_setting(KEY, json.dumps(state))
        return changed

    async def scan(self) -> dict[str, Any]:
        if self.google is None:
            return {"ok": False, "reason": "Gmail isn't connected"}
        mails = await self.google.emails(hours=24 * self.days, limit=40, query=QUERY)
        changed = self.ingest(mails)
        self.db.set_setting(SEEN, self.clock.now().isoformat(timespec="minutes"))
        if changed and self.bus is not None:
            await self.bus.publish("freshstart.utilities", {"changed": changed})
        return {"ok": True, "changed": changed}

    def runway(self) -> dict[str, Any]:
        state = self._state()
        today = self.clock.now().date()
        services = []
        for kind, (label, _) in SERVICES.items():
            item = state.get(kind)
            if item is None:
                services.append({"kind": kind, "label": label, "status": "unknown", "line": f"{label}: nothing in email yet"})
                continue
            line = f"{label}: "
            if item["status"] == "needs_you":
                line += f"{item['provider']} needs something from you (“{item['subject']}”)"
            elif item["status"] == "booked":
                when = ""
                if item.get("on"):
                    d = date.fromisoformat(item["on"])
                    when = " today" if d == today else f" {d:%a %b} {d.day}"
                line += f"{item['provider']} install booked{when}"
            else:
                line += f"{item['provider']} confirmed"
            services.append({"kind": kind, "label": label, **item, "line": line})
        heard = [s for s in services if s["status"] != "unknown"]
        return {"services": services, "confirmed": sum(1 for s in services if s["status"] in ("confirmed", "booked")),
                "needs_you": sum(1 for s in services if s["status"] == "needs_you"), "heard": len(heard),
                "connected": self.google is not None, "last_scan": self.db.get_setting(SEEN)}

    def start(self, every_min: float = 30) -> None:
        async def loop() -> None:
            await asyncio.sleep(30)
            while True:
                try:
                    await self.scan()
                except Exception:  # noqa: BLE001
                    log.exception("utilities scan failed")
                await asyncio.sleep(every_min * 60)

        if self.google is not None:
            self._task = asyncio.get_running_loop().create_task(loop(), name="movein-utilities")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)


def register_utility_tools(registry: Any, util: MoveInUtilities) -> None:
    from ..skills.registry import Tool, obj_schema

    async def runway(a: dict[str, Any], c: Any) -> Any:
        return {**util.runway(), "note": "Only what the emails said; 'nothing in email yet' is not 'not set up'."}

    registry.register(Tool(
        "move_in_utilities",
        "Power and gas, internet, water and sewer, and trash for the new place: what the confirmation emails "
        "say (confirmed, install booked for a date, needs the user) or that nothing has arrived yet.",
        obj_schema({}), runway, category="google"))
