"""Campaign money log (BACKLOG §23): what came in, went out and is owed for the school board race, said in a sentence
("log a $50 campaign donation from Pat", "I spent $120 on yard signs for the campaign") or taken from a receipt he
just scanned ("log that receipt for the campaign"), and the year's total against
Franklin's filing-exemption threshold.

Fr. Stat. § 11.0104(1)(a): a local committee's exemption from reports covers contributions, disbursements and
obligations "in an aggregate amount" not exceeding $2,500 in a calendar year; the Ethics Commission counts the
candidate's own money and loans (both pages read on CHECKED). Plain code; it records and adds, and files nothing.
"""
from __future__ import annotations

from ..localpack import L

import re
import time
from datetime import date
from typing import Any

THRESHOLD = 2500_00  # cents
NEAR = 2000_00       # 80%: the one line starts here
CHECKED = "Nov 30, 2026"
SOURCE = L("https://ethics.example/exemption")
KINDS = {"in": "raised", "out": "spent", "owed": "owed"}
SCHEMA = """CREATE TABLE IF NOT EXISTS campaign_money(
  id INTEGER PRIMARY KEY, day TEXT NOT NULL, kind TEXT NOT NULL, cents INTEGER NOT NULL,
  who TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL);"""

_AMT = r"\$?(?P<amt>\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d{1,6}(?:\.\d{1,2})?)(?: dollars?| bucks)?"
_LEAD = r"^(?:basil[, ]+)?(?:log|add|record) (?:a |an )?" + _AMT + " "
_FOR_RACE = r"(?:the |my )?(?:campaign|race)"
_PATTERNS = (
    ("in", re.compile(_LEAD + r"campaign (?:donation|contribution)(?: from (?P<who>.+))?$", re.I)),
    ("out", re.compile(_LEAD + r"campaign expense(?: (?:for|on) (?P<who>.+))?$", re.I)),
    ("owed", re.compile(_LEAD + r"campaign (?:bill|debt)(?: (?:for|to|from) (?P<who>.+))?$", re.I)),
    ("out", re.compile(r"^(?:basil[, ]+)?(?:i )?(?:just )?(?:spent|paid) " + _AMT + r" (?:on|for) (?P<who>.+?) for "
                       + _FOR_RACE + "$", re.I)),
    ("in", re.compile(r"^(?:basil[, ]+)?(?P<who>.+?) (?:gave|donated) " + _AMT + r" (?:to|for) " + _FOR_RACE + "$",
                      re.I)),
)
_ASK = re.compile(r"^(?:basil[, ]+)?(?:campaign (?:money|finances?|spending)(?: log)?|"
                  r"how much (?:have i|has the campaign) (?:raised|spent)(?: (?:on|for) " + _FOR_RACE + r")?)$", re.I)
_UNDO = re.compile(r"^(?:basil[, ]+)?(?:undo|delete|remove) (?:the )?last campaign (?:money )?entry$", re.I)

_PAID = re.compile(r"^(?:basil[, ]+)?(?:yes[, ]+)?that (?:paid|settled|covered) (?:the )?campaign (?:bill|debt)$", re.I)

_SCAN = re.compile(r"^(?:basil[, ]+)?(?:log|add|record) (?:that|this|the(?: last)?) (?:receipt|bill|scan) "
                   r"(?:for|to|on|under) " + _FOR_RACE + "$", re.I)
SCAN_AGE_S = 86400  # "that receipt" is one scanned in the last day


def dollars(cents: int) -> str:
    return f"${cents / 100:,.2f}".removesuffix(".00")


def parse(text: str) -> tuple[str, int, str] | None:
    """(kind, cents, who or what for) from a sentence that logs campaign money; None for anything else."""
    t = " ".join(str(text or "").split()).rstrip(" .!")
    for kind, pattern in _PATTERNS:
        m = pattern.match(t)
        if m:
            return kind, round(float(m["amt"].replace(",", "")) * 100), (m["who"] or "").strip()
    return None


class CampaignMoney:
    def __init__(self, db: Any, clock: Any) -> None:
        self.db, self.clock = db, clock
        self.scans: Any = None  # the tablet's filed scans (cos/scans.ScanStore), set by the app
        db.conn.executescript(SCHEMA)

    def add(self, kind: str, cents: int, who: str = "", day: str = "") -> dict[str, Any]:
        if kind not in KINDS:
            raise ValueError("kind is in (a contribution), out (spending) or owed (a bill not yet paid)")
        if not 1 <= int(cents) <= 1_000_000_00:
            raise ValueError("an amount over zero and under a million dollars")
        day = date.fromisoformat(day).isoformat() if day else self.clock.now().date().isoformat()
        self.db.conn.execute("INSERT INTO campaign_money(day, kind, cents, who, created_at) VALUES (?,?,?,?,?)",
                             (day, kind, int(cents), " ".join(str(who).split())[:80], time.time()))
        view = self.view(int(day[:4]))
        pair = self.open_bill()
        if kind == "out" and pair and pair["payment"] == self.db.one("SELECT MAX(id) AS id FROM campaign_money")["id"]:
            view["may_double"] = (f" The {self._bill(pair)} is still logged as owed, so this may be counted twice. "
                                  "If this paid it, say “that paid the campaign bill”.")
        return view

    def open_bill(self) -> Any:
        """The newest payment matching a bill logged earlier that year and still owed (the oldest such bill)."""
        return self.db.one(
            "SELECT o.id AS bill, p.id AS payment, o.day, o.cents, o.who FROM campaign_money p "
            "JOIN campaign_money o ON o.kind = 'owed' AND o.cents = p.cents AND o.id < p.id "
            "AND substr(o.day, 1, 4) = substr(p.day, 1, 4) WHERE p.kind = 'out' AND NOT EXISTS "
            "(SELECT 1 FROM campaign_money s WHERE s.kind = 'settled:' || p.id) ORDER BY p.id DESC, o.id LIMIT 1")

    @staticmethod
    def _bill(pair: Any) -> str:
        day = date.fromisoformat(pair["day"])
        who = f" ({pair['who']})" if pair["who"] else ""
        return f"{dollars(pair['cents'])} bill from {day:%b} {day.day}{who}"

    def settle(self) -> str:
        """The user says a payment paid a bill: keep both rows, count the money once."""
        pair = self.open_bill()
        if not pair:
            return "No owed campaign bill matches a payment logged after it, so I changed nothing."
        self.db.conn.execute("UPDATE campaign_money SET kind = ? WHERE id = ?",
                             (f"settled:{pair['payment']}", pair["bill"]))
        return f"Marked the {self._bill(pair)} paid, so it counts once. {self.view(int(pair['day'][:4]))['line']}"

    def undo(self) -> dict[str, Any] | None:
        """Remove the entry logged last, and return it; None when the log is empty."""
        row = self.db.one("SELECT * FROM campaign_money ORDER BY id DESC LIMIT 1")
        if not row:
            return None
        self.db.conn.execute("DELETE FROM campaign_money WHERE id = ?", (row["id"],))
        # the bill this payment settled is owed again
        self.db.conn.execute("UPDATE campaign_money SET kind = 'owed' WHERE kind = ?", (f"settled:{row['id']}",))
        return dict(row)

    def view(self, year: int | None = None) -> dict[str, Any]:
        year = year or self.clock.now().year
        rows = [dict(r) for r in self.db.query(
            "SELECT day, kind, cents, who FROM campaign_money WHERE day LIKE ? ORDER BY day, id", (f"{year}-%",))]
        for r in rows:
            r["kind"] = r["kind"].split(":")[0]  # a settled bill stays listed and is left out of the totals
        totals = {k: sum(r["cents"] for r in rows if r["kind"] == k) for k in KINDS}
        total = sum(totals.values())
        if rows:
            bits = ", ".join(f"{dollars(v)} {KINDS[k]}" for k, v in totals.items() if v)
            room = (f"{dollars(THRESHOLD - total)} under the" if total <= THRESHOLD
                    else f"{dollars(total - THRESHOLD)} over the")
            line = (f"Campaign money {year}: {bits}; together {dollars(total)}, {room} {dollars(THRESHOLD)} a year "
                    f"the state's report exemption covers.")
        else:
            line = f"No campaign money logged for {year}."
        return {"year": year, "totals": totals, "total": total, "threshold": THRESHOLD, "entries": rows,
                "line": line, "rule": L(f"Fr. Stat. 11.0104, checked {CHECKED}"), "source": SOURCE}

    def log_scan(self) -> str:
        """Log the newest scanned page's labeled total (a receipt as spent, a bill as owed), once per page."""
        pages = []
        if self.scans is not None:
            for meta in self.scans.list():
                image = self.scans.dir / str(meta.get("name", ""))
                if image.is_file():
                    pages.append((image.stat().st_mtime, meta))
        at, meta = max(pages, key=lambda p: p[0], default=(0.0, {}))
        if time.time() - at > SCAN_AGE_S:
            return "I have no page scanned in the last day. Scan the receipt on the tablet, then say it again."
        kind = {"receipt": "out", "bill": "owed"}.get(str(meta.get("kind")))
        if kind is None or not meta.get("total"):
            return ("The last page I scanned isn't a receipt or bill with a labeled total, so I logged nothing. "
                    "Say the amount: \u201cI spent $40 on stamps for the campaign\u201d.")
        who = f"{str(meta.get('from') or 'scan')[:40]} \u00b7 {meta['name']}"
        if self.db.one("SELECT id FROM campaign_money WHERE who = ?", (who,)):
            return "That page is already in the campaign money log."
        cents = round(float(meta["total"]) * 100)
        v = self.add(kind, cents, who)
        return (f"Logged {dollars(cents)} {KINDS[kind]} from the {meta['kind']} you scanned. {v['line']}"
                f"{v.get('may_double', '')}")

    def heads_up(self, now: Any = None) -> list[dict[str, Any]]:
        """One line once the year's combined total is near the threshold, and one when it's past it."""
        v = self.view()
        if v["total"] < NEAR:
            return []
        over = v["total"] > THRESHOLD
        text = (f"Campaign money is at {dollars(v['total'])} for {v['year']}, "
                + (f"past the {dollars(THRESHOLD)} a year the state's report exemption covers: reports are then due"
                   if over else f"{dollars(THRESHOLD - v['total'])} under the {dollars(THRESHOLD)} where the "
                                "state's report exemption ends"))
        return [{"key": f"cmoney:{'over' if over else 'near'}:{v['year']}", "kind": "date", "icon": "flag",
                 "tone": "warn", "text": text, "short": f"Campaign money: {dollars(v['total'])}", "rank": 2,
                 "urgent": False}]

    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        text = " ".join(str(t or "").split()).rstrip(" .!?")
        if _ASK.match(text):
            return self.view()["line"], "campaign_money"
        if not person:
            return None
        if _UNDO.match(text):
            row = self.undo()
            return (f"Removed {dollars(row['cents'])} {KINDS[row['kind']]} from {row['day']}." if row
                    else "The campaign money log is empty."), "campaign_money_undo"
        if _PAID.match(text):
            return self.settle(), "campaign_money_paid"
        if _SCAN.match(text):
            return self.log_scan(), "campaign_money_scan"
        found = parse(text)
        if found is None:
            return None
        kind, cents, who = found
        try:
            v = self.add(kind, cents, who)
        except ValueError as exc:
            return f"I didn't log that: it takes {exc}.", "campaign_money_log"
        return f"Logged {dollars(cents)} {KINDS[kind]}. {v['line']}{v.get('may_double', '')}", "campaign_money_log"


def register_campaign_money_tools(registry: Any, money: CampaignMoney) -> None:
    from ..skills.registry import Tool, obj_schema

    async def show(a: dict[str, Any], c: Any) -> Any:
        return money.view(int(a["year"]) if a.get("year") else None)

    async def log(a: dict[str, Any], c: Any) -> Any:
        try:
            return money.add(str(a.get("kind") or ""), round(float(a.get("amount") or 0) * 100),
                             str(a.get("who") or ""), str(a.get("day") or ""))
        except (ValueError, OverflowError) as exc:
            return {"error": str(exc)}

    registry.register(Tool(
        "campaign_money", L("The school board campaign's money log for a year: contributions, spending and bills, the "
                          "combined total, and where it stands against Franklin's report-exemption threshold."),
        obj_schema({"year": {"type": "integer"}}), show, category="info", timeout_s=10))
    registry.register(Tool(
        "log_campaign_money", "Record campaign money the user tells you about. kind: in (contribution, his own money "
                              "included) | out (spending) | owed (unpaid bill); amount in dollars; who: the giver "
                              "or what it was for; day: YYYY-MM-DD, today if left out. Only a record.",
        obj_schema({"kind": {"type": "string"}, "amount": {"type": "number"}, "who": {"type": "string"},
                    "day": {"type": "string"}}, required=["kind", "amount"]), log, category="general",
        timeout_s=10))
