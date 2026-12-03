"""Tax documents tracker: the forms for the user's return, ticked off as they arrive in his mail.

Rules only, no model call. In tax season (Dec 15 → Apr 20) Basil checks real Gmail a few times a day for
form notices ("Your 2026 Form 1098 is ready", "W-2 available", "1099-NEC") and keeps the parsed line (form,
who sent it, the tax year, the date, the subject), never the body. The simulator inbox never counts.

The checklist is the forms the user expects: two are known from his own year (the 1098 mortgage interest statement
from buying Maple Ave, and a 1098-T from your college for his coursework), and he can add or drop any
others by voice ("expect a W-2 from ..."). Each shows as arrived (from whom, when) or still waiting, with the
date the sender is legally due to send it by. Forms nobody expected that show up are listed too.

The only thing said unasked is a quiet heads-up line, from a week after a form's send-by date, naming what
still hasn't come: that's something the user can't see at a glance. No tax advice, just which papers are in.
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

KEY = "taxdocs.arrived"
EXPECT = "taxdocs.expected"
SEEN = "taxdocs.seen"

# form → (label, when senders must send it, as (month, day) of the filing year)
FORMS: dict[str, tuple[str, tuple[int, int]]] = {
    "W-2": ("W-2 wage statement", (1, 31)),
    "1099-NEC": ("1099-NEC contractor income", (1, 31)),
    "1099-K": ("1099-K card/app payments", (1, 31)),
    "1099-MISC": ("1099-MISC other income", (1, 31)),
    "1099-INT": ("1099-INT bank interest", (1, 31)),
    "1099-DIV": ("1099-DIV dividends", (1, 31)),
    "1099-B": ("1099-B brokerage sales", (2, 15)),
    "1099-R": ("1099-R retirement distribution", (1, 31)),
    "1099-G": ("1099-G government payments", (1, 31)),
    "1098": ("1098 mortgage interest", (1, 31)),
    "1098-T": ("1098-T tuition", (1, 31)),
    "1098-E": ("1098-E student loan interest", (1, 31)),
    "1095-A": ("1095-A marketplace health coverage", (1, 31)),
}
DEFAULT_EXPECTED = [
    {"form": "1098", "from": "your mortgage lender", "why": "you bought Maple Ave this year"},
    {"form": "1098-T", "from": "your college", "why": "your online coursework"},
]
FORM_RE = re.compile(r"\b(?:form\s+)?(W-?2|1099-?(?:NEC|K|MISC|INT|DIV|B|R|G)|1098-?[TE]?|1095-?A)\b", re.I)
READY = re.compile(r"\b(available|ready|now online|attached|enclosed|has been (posted|issued|sent)|view|download|"
                   r"access your|tax (form|document|statement)s?)\b", re.I)
YEAR = re.compile(r"\b(20\d\d)\b")
QUERY = ('("W-2" OR W2 OR 1099 OR 1098 OR 1095-A OR "tax form" OR "tax document" OR "tax statement") '
         '(available OR ready OR view OR download OR attached OR enclosed OR posted OR issued)')
SEASON = ((12, 15), (4, 20))  # Dec 15 → Apr 20
GRACE = 7  # days after a send-by date before a missing form is mentioned


def _norm_form(raw: str) -> str:
    f = raw.upper().replace("FORM", "").strip()
    if f.startswith("W") and "-" not in f:
        f = "W-2"
    elif re.fullmatch(r"109[958][A-Z]+", f):
        f = f[:4] + "-" + f[4:]
    return f


def in_season(day: date) -> bool:
    (m1, d1), (m2, d2) = SEASON
    return (day.month, day.day) >= (m1, d1) or (day.month, day.day) <= (m2, d2)


def filing_year(day: date) -> int:
    """The tax year being gathered on ``day``: last calendar year from January on, this one in December."""
    return day.year if day.month == 12 else day.year - 1


def gathering_year(day: date) -> int:
    """The year whose forms the checklist shows: once the filing season has closed, the current one."""
    return day.year if (day.month, day.day) > SEASON[1] else day.year - 1


def _a_form(source: str, m: re.Match[str], text: str) -> bool:
    """A form number, not money or a reference: "$1098.42" and "#1098" aren't one, and a bare 1098 needs tax words."""
    if source[:m.start(1)].rstrip().endswith(("$", "#")):
        return False
    bare = m[1] == "1098" and not m[0].lower().startswith("form")
    return not bare or re.search(r"mortgage interest|\btax", text, re.I) is not None


def parse_tax_mail(mail: dict[str, Any], tz: Any = None) -> dict[str, Any] | None:
    sender, subject = str(mail.get("from") or ""), str(mail.get("subject") or "")
    snippet = str(mail.get("snippet") or "")
    text = f"{subject} {snippet}"
    m = next((m for source in (subject, snippet) for m in FORM_RE.finditer(source) if _a_form(source, m, text)), None)
    if m is None or not READY.search(text):
        return None
    form = _norm_form(m[1])
    if form not in FORMS:
        return None
    sent = _sent(mail.get("date"), tz)
    if sent is None:
        return None
    years = [int(y) for y in YEAR.findall(text) if sent.year - 2 <= int(y) <= sent.year]
    year = years[0] if years else filing_year(sent.date())
    return {"form": form, "from": sender.split("<")[0].strip().strip('"')[:60] or "unknown sender",
            "year": year, "subject": subject.strip()[:140], "sent": sent.isoformat(timespec="minutes"),
            "mail_id": str(mail.get("id") or "")}


class TaxDocs:
    def __init__(self, db: Any, clock: Any, google: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.google = google  # real Gmail only (the app passes None for the simulator)
        self._task: asyncio.Task[Any] | None = None

    # ---------------------------------------------------------------- state
    def _load(self, key: str, default: Any) -> Any:
        try:
            data = json.loads(self.db.get_setting(key, "") or "null")
        except ValueError:
            data = None
        return data if isinstance(data, type(default)) else default

    def arrived(self) -> list[dict[str, Any]]:
        return self._load(KEY, [])

    def expected(self) -> list[dict[str, Any]]:
        saved = self.db.get_setting(EXPECT)
        return self._load(EXPECT, []) if saved else [dict(e) for e in DEFAULT_EXPECTED]

    def expect(self, form: str, sender: str = "", why: str = "") -> dict[str, Any]:
        form = _norm_form(form)
        if form not in FORMS:
            raise ValueError(f"I don't track {form}; I know {', '.join(FORMS)}")
        items = [e for e in self.expected() if not (e["form"] == form and e.get("from", "").lower() == sender.lower())]
        item = {"form": form, "from": " ".join(sender.split())[:60], "why": " ".join(why.split())[:80]}
        self.db.set_setting(EXPECT, json.dumps(items + [item]))
        return item

    def unexpect(self, form: str, sender: str = "") -> int:
        form = _norm_form(form)
        items = self.expected()
        keep = [e for e in items if not (e["form"] == form and (not sender or sender.lower() in e.get("from", "").lower()))]
        self.db.set_setting(EXPECT, json.dumps(keep))
        return len(items) - len(keep)

    def ingest(self, mails: list[dict[str, Any]]) -> int:
        have = self.arrived()
        ids = {a.get("mail_id") for a in have if a.get("mail_id")}
        keys = {(a["form"], a["from"].lower(), a["year"]) for a in have}
        tz = self.clock.now().tzinfo
        added = 0
        for item in sorted(filter(None, (parse_tax_mail(m, tz) for m in mails)), key=lambda i: i["sent"]):
            k = (item["form"], item["from"].lower(), item["year"])
            if (item["mail_id"] and item["mail_id"] in ids) or k in keys:
                continue  # one sender's reminder mails for the same form count once
            have.append(item)
            ids.add(item["mail_id"])
            keys.add(k)
            added += 1
        if added:
            self.db.set_setting(KEY, json.dumps(have[-80:]))
        return added

    async def scan(self) -> dict[str, Any]:
        if self.google is None:
            return {"ok": False, "reason": "Gmail isn't connected"}
        today = self.clock.now().date()
        start = date(filing_year(today), 12, 1)
        hours = max(24, int((today - start).days * 24) + 24)
        mails = await self.google.emails(hours=hours, limit=60, query=QUERY)
        added = self.ingest(mails)
        self.db.set_setting(SEEN, self.clock.now().isoformat(timespec="minutes"))
        return {"ok": True, "added": added}

    # ---------------------------------------------------------------- the checklist
    def checklist(self) -> dict[str, Any]:
        today = self.clock.now().date()
        year = gathering_year(today)
        got = [a for a in self.arrived() if int(a.get("year") or 0) == year]
        used: set[int] = set()
        rows = []
        expected = self.expected()
        # a named sender's own form first, across all rows; then the rest, never another expected sender's
        words = [(e.get("from") or "").lower().split()[:1] if not (e.get("from") or "").lower().startswith("your ")
                 else [] for e in expected]
        matches: list[int | None] = []
        for e, word in zip(expected, words):
            named = [i for i, a in enumerate(got) if i not in used and a["form"] == e["form"]
                     and word and word[0] in a["from"].lower()]
            matches.append(named[0] if named else None)
            used.update(named[:1])
        for n, e in enumerate(expected):
            if matches[n] is not None:
                continue
            others = [w[0] for o, w in zip(expected, words) if w and o is not e and o["form"] == e["form"]]
            spare = [i for i, a in enumerate(got) if i not in used and a["form"] == e["form"]
                     and not any(o in a["from"].lower() for o in others)]
            matches[n] = spare[0] if spare else None
            used.update(spare[:1])
        for e, match in zip(expected, matches):
            label, (m, d) = FORMS[e["form"]]
            send_by = date(year + 1, m, d)
            row = {"form": e["form"], "label": label, "from": e.get("from", ""), "why": e.get("why", ""),
                   "send_by": send_by.isoformat()}
            if match is not None:
                a = got[match]
                row.update(status="arrived", arrived_from=a["from"], arrived=a["sent"][:10], subject=a["subject"])
            else:
                row.update(status="late" if today > send_by + timedelta(days=GRACE) else "waiting")
            rows.append(row)
        extra = [{"form": a["form"], "label": FORMS[a["form"]][0], "status": "arrived", "arrived_from": a["from"],
                  "arrived": a["sent"][:10], "subject": a["subject"], "unexpected": True}
                 for i, a in enumerate(got) if i not in used]
        waiting = [r for r in rows if r["status"] != "arrived"]
        return {"year": year, "expected": rows, "also_arrived": extra, "in": len(rows) - len(waiting) + len(extra),
                "waiting": len(waiting), "all_in": bool(rows) and not waiting,
                "connected": self.google is not None, "last_scan": self.db.get_setting(SEEN)}

    def heads_up(self) -> list[dict[str, Any]]:
        today = self.clock.now().date()
        if not in_season(today) or today.month == 12:
            return []
        late = [r for r in self.checklist()["expected"] if r["status"] == "late"]
        if not late:
            return []
        names = [f"{r['form']} from {r['from']}" if r.get("from") else r["form"] for r in late]
        by = date.fromisoformat(late[0]["send_by"])
        text = (f"Still no {', '.join(names[:3])} in your email; senders had to send by {by:%b} {by.day}")
        return [{"key": f"taxdocs:late:{today:%Y-%m-%d}", "kind": "taxes", "icon": "mail", "text": text,
                 "tone": "", "rank": 7, "urgent": False}]

    # ---------------------------------------------------------------- loop
    def start(self, every_h: float = 6) -> None:
        async def loop() -> None:
            await asyncio.sleep(90)
            while True:
                if in_season(self.clock.now().date()):
                    try:
                        await self.scan()
                    except Exception:  # noqa: BLE001
                        log.exception("tax documents scan failed")
                await asyncio.sleep(every_h * 3600)

        if self.google is not None:
            self._task = asyncio.get_running_loop().create_task(loop(), name="taxdocs")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)


def register_taxdoc_tools(registry: Any, docs: TaxDocs) -> None:
    from ..skills.registry import Tool, obj_schema

    async def listing(a: dict[str, Any], c: Any) -> Any:
        return {**docs.checklist(), "note": "Only what the emails said; papers that came by post aren't seen. "
                                            "Which forms are in, not tax advice."}

    async def expecting(a: dict[str, Any], c: Any) -> Any:
        if a.get("remove"):
            return {"removed": docs.unexpect(str(a["form"]), str(a.get("from") or ""))}
        return {"expecting": docs.expect(str(a["form"]), str(a.get("from") or ""), str(a.get("why") or ""))}

    registry.register(Tool("tax_documents", "the user's tax-form checklist for this filing season: which expected forms "
                                            "(W-2, 1099s, 1098 mortgage interest, 1098-T) have arrived by email, "
                                            "from whom, and which are still waiting past their send-by date.",
                           obj_schema(), listing, category="google"))
    registry.register(Tool("tax_document_expect", "Add a form the user expects (e.g. a W-2 from an employer, a 1099-K "
                                                  "from Stripe) to the checklist, or remove one with remove=true.",
                           obj_schema({"form": {"type": "string"}, "from": {"type": "string"},
                                       "why": {"type": "string"}, "remove": {"type": "boolean"}}, ["form"]),
                           expecting, category="google"))
