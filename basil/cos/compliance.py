"""Business compliance calendar: the dates Acme Coaching has to hit, worked out and counted down.

Nothing is guessed from thin air. Each date comes from a fact Basil actually has:

* **LLC annual report** (Franklin DFI): due by the last day of the calendar quarter the LLC was formed in,
  every year starting the year after. The formation date is the day the user marked "File Acme Coaching LLC"
  done in the Fresh Start plan, or the date he tells Basil (DFI's approval date wins when he gives it).
* **Trainer liability insurance renewal**: the renewal date the user gives, or a year from the day he marked the
  insurance step done (shown as "about", until he confirms it from the policy).
* **Quarterly estimated tax** (federal 1040-ES; Franklin 1-ES uses the same dates): only once the user confirms he
  pays estimated tax. Due Apr 15, Jun 15, Sep 15 and Jan 15, moved to Monday when they land on a weekend.

The dates go into the key dates list (marked ``auto: compliance``, so the user's own entries are never touched), which
counts them down on Today and in heads-up. Deadlines only, never tax or financial advice.
"""
from __future__ import annotations

import calendar
import json
import logging
from datetime import date, datetime, timedelta
from typing import Any

from ..localpack import L

log = logging.getLogger(__name__)

KEY = "business.compliance"
ORIGIN = "compliance"
DFI_GUIDE = L("https://llc.example/annual-report/")
IRS_ES = "https://www.irs.gov/forms-pubs/about-form-1040-es"
LLC_STEP, INSURANCE_STEP = "llc", "liability_insurance"
HORIZON_DAYS = 400  # a year and a bit of dates at a time


def quarter_end(d: date) -> date:
    month = ((d.month - 1) // 3 + 1) * 3
    return date(d.year, month, calendar.monthrange(d.year, month)[1])


def _holidays(year: int) -> set[date]:
    """The holidays that can land on an estimated-tax date: MLK Day (third Monday of January) and DC
    Emancipation Day (Apr 16, observed on the nearest weekday), which the IRS honours for April deadlines."""
    jan1 = date(year, 1, 1)
    mlk = jan1 + timedelta(days=(0 - jan1.weekday()) % 7 + 14)
    eman = date(year, 4, 16)
    if eman.weekday() == 5:
        eman -= timedelta(days=1)
    elif eman.weekday() == 6:
        eman += timedelta(days=1)
    return {mlk, eman}


def _weekday(d: date) -> date:
    """Weekend and holiday deadlines move to the next business day."""
    while d.weekday() >= 5 or d in _holidays(d.year):
        d += timedelta(days=1)
    return d


def _plus_year(d: date) -> date:
    try:
        return d.replace(year=d.year + 1)
    except ValueError:  # Feb 29
        return date(d.year + 1, 2, 28)


def _roll(d: date, today: date) -> date:
    """The next yearly occurrence of ``d`` on or after ``today``."""
    while d < today:
        d = _plus_year(d)
    return d


def annual_report_due(formed: date, today: date) -> date:
    """The next annual report due date on or after ``today``: formation quarter's end, from the year after."""
    year = formed.year + 1
    while True:
        end = quarter_end(date(year, formed.month, 1))
        if end >= today:
            return end
        year += 1


def estimated_tax_dates(today: date, horizon: int = HORIZON_DAYS) -> list[tuple[date, str]]:
    out = []
    for year in (today.year, today.year + 1, today.year + 2):
        for d, label in ((date(year, 1, 15), f"Q4 {year - 1}"), (date(year, 4, 15), f"Q1 {year}"),
                         (date(year, 6, 15), f"Q2 {year}"), (date(year, 9, 15), f"Q3 {year}")):
            due = _weekday(d)
            if today <= due <= today + timedelta(days=horizon):
                out.append((due, label))
    return sorted(out)


class BusinessCompliance:
    def __init__(self, db: Any, clock: Any, keydates: Any, fresh: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.keydates = keydates
        self.fresh = fresh

    # ---------------------------------------------------------------- facts
    def facts(self) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(KEY, "{}") or "{}")
        except json.JSONDecodeError:
            data = {}
        return data if isinstance(data, dict) else {}

    def set_facts(self, formed: str = "", insurance_renews: str = "", estimated_tax: bool | None = None) -> dict[str, Any]:
        data = self.facts()
        for name, value in (("formed", formed), ("insurance_renews", insurance_renews)):
            if value:
                data[name] = date.fromisoformat(str(value)[:10]).isoformat()  # validates
        if estimated_tax is not None:
            data["estimated_tax"] = bool(estimated_tax)
        self.db.set_setting(KEY, json.dumps(data))
        self.sync()
        return data

    def _step_done(self, key: str) -> date | None:
        if self.fresh is None or not getattr(self.fresh, "available", False):
            return None
        try:
            v = (self.fresh._status() or {}).get(key) or {}
        except Exception:  # noqa: BLE001
            return None
        if v.get("status") != "done" or not v.get("at"):
            return None
        return datetime.fromtimestamp(float(v["at"]), tz=self.clock.now().tzinfo).date()

    def formed(self) -> tuple[date | None, str]:
        given = self.facts().get("formed")
        if given:
            return date.fromisoformat(given), "the date you gave me"
        done = self._step_done(LLC_STEP)
        return (done, "the day you marked the LLC filed") if done else (None, "")

    # ---------------------------------------------------------------- the calendar
    def obligations(self) -> list[dict[str, Any]]:
        today = self.clock.now().date()
        facts = self.facts()
        out: list[dict[str, Any]] = []

        formed, basis = self.formed()
        if formed is not None:
            due = annual_report_due(formed, today)
            out.append({"key": "llc_annual_report", "date": due.isoformat(), "warn_days": 30, "tag": "business",
                        "title": L("Acme Coaching LLC annual report due (DFI)"), "source": DFI_GUIDE,
                        "basis": f"formed {formed:%b} {formed.day}, {formed.year} ({basis}); due by the end of that "
                                 f"quarter each year", "confirmed": bool(facts.get("formed"))})

        renews = facts.get("insurance_renews")
        if renews:
            d = _roll(date.fromisoformat(renews), today)
            out.append({"key": "insurance_renewal", "date": d.isoformat(), "warn_days": 30, "tag": "business",
                        "title": "Trainer liability insurance renews", "basis": "the renewal date you gave me",
                        "confirmed": True})
        else:
            bought = self._step_done(INSURANCE_STEP)
            if bought is not None:
                d = _roll(_plus_year(bought), today)
                out.append({"key": "insurance_renewal", "date": d.isoformat(), "warn_days": 30, "tag": "business",
                            "title": "Trainer liability insurance renews (about; check the policy)",
                            "basis": f"a year from {bought:%b} {bought.day}, when you marked it done",
                            "confirmed": False})

        if facts.get("estimated_tax"):
            for due, label in estimated_tax_dates(today):
                out.append({"key": f"estimated_tax:{label}", "date": due.isoformat(), "warn_days": 10,
                            "tag": "business", "source": IRS_ES,
                            "title": L(f"Estimated tax payment due, {label} (federal 1040-ES and Franklin 1-ES)"),
                            "basis": "you said you pay quarterly estimated tax", "confirmed": True})
        return sorted(out, key=lambda o: o["date"])

    def missing(self) -> list[str]:
        """What Basil still can't date, said plainly (for the tool and the card, never spoken unasked)."""
        facts = self.facts()
        gaps = []
        if self.formed()[0] is None:
            gaps.append("LLC formation date (comes in when you mark the LLC filed, or tell me DFI's approval date)")
        if not facts.get("insurance_renews") and self._step_done(INSURANCE_STEP) is None:
            gaps.append("insurance renewal date (once you have the policy)")
        if "estimated_tax" not in facts:
            gaps.append("whether you'll pay quarterly estimated tax (say so and I'll add the four dates)")
        return gaps

    def sync(self) -> int:
        """Write the worked-out dates into key dates. Returns how many there are."""
        if self.keydates is None:
            return 0
        rows = [{k: o[k] for k in ("date", "title", "warn_days", "tag") if k in o}
                | ({"source": o["source"]} if o.get("source") else {}) for o in self.obligations()]
        try:
            return self.keydates.replace_auto(ORIGIN, rows)
        except Exception:  # noqa: BLE001
            log.exception("business compliance: writing key dates failed")
            return 0

    async def on_plan(self, event: Any) -> int:
        """Bus handler for freshstart.changed: the LLC or insurance step changing moves the dates."""
        data = getattr(event, "data", event) or {}
        key = str((data.get("item") or {}).get("key") or "")
        if key and key not in (LLC_STEP, INSURANCE_STEP):
            return 0
        return self.sync()

    def snapshot(self) -> dict[str, Any]:
        return {"dates": self.obligations(), "missing": self.missing(),
                "note": L("Deadlines only; the LLC report rule is Franklin DFI's, tax dates are the IRS's.")}


def register_compliance_tools(registry: Any, comp: BusinessCompliance) -> None:
    from ..skills.registry import Tool, obj_schema

    async def listing(a: dict[str, Any], c: Any) -> Any:
        return comp.snapshot()

    async def setting(a: dict[str, Any], c: Any) -> Any:
        est = a.get("estimated_tax")
        comp.set_facts(str(a.get("formed") or ""), str(a.get("insurance_renews") or ""),
                       None if est is None else bool(est))
        return comp.snapshot()

    registry.register(Tool("business_compliance", L("Acme Coaching's compliance calendar: LLC annual report, ") +
                                                  "insurance renewal and (if the user pays them) quarterly estimated tax "
                                                  "dates, with how each was worked out and what's still unknown.",
                           obj_schema(), listing, category="reminders"))
    registry.register(Tool("business_compliance_set", "Record a business fact the user told you so the compliance dates "
                                                      "follow: the LLC's DFI formation date, the insurance renewal "
                                                      "date, or whether he pays quarterly estimated tax.",
                           obj_schema({"formed": {"type": "string", "description": "YYYY-MM-DD"},
                                       "insurance_renews": {"type": "string", "description": "YYYY-MM-DD"},
                                       "estimated_tax": {"type": "boolean"}}), setting, category="reminders"))
