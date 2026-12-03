"""Read-only questions Basil answers in code, with no model call (BACKLOG §23 "Try phrases stay true").

Each one was a morning-demo "Try:" phrase that needed the model although the answer was already computed in plain
code. Nothing here changes anything, and everything is private to the user's own words (``person``).
"""
from __future__ import annotations

import json
import re
from typing import Any

from .familyrhythm import FamilyRhythm
from .monthlyletter import compose
from .odds import HIST_KEY, board_odds

MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december")


def _rx(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.I)


class Demos:
    def __init__(self, app: Any) -> None:
        self.app = app
        self.routes = [
            (_rx(r"(?:show (?:me )?|what(?:'s| is) in )?my operating manual"), self._manual),
            (_rx(r"(?:when(?:'s| is) )?my (?:best )?focus window(?: today)?"), self._focus),
            (_rx(r"where does your code connect(?: to)?"), self._outbound),
            (_rx(rf"(?:write|read) me (?P<month>{'|'.join(MONTHS)})(?:'s)? letter"), self._letter),
            (_rx(r"what are my odds(?: on (?:each|every) mission| on my missions)?"), self._odds),
            (_rx(r"how am i doing with my family"), self._family),
            (_rx(r"clean slate"), self._clean_slate),
            (_rx(r"(?:are there )?any (?:upcoming )?school board meetings(?: coming up)?"), self._meetings),
            (_rx(r"how(?:'s| is| has) (?:the |my )?(?P<mission>school board campaign|campaign|coaching(?: business)?|"
                 r"maple ave|strength(?: training)?) (?:been )?going"), self._journal),
            (_rx(r"what did i promise (?:people |anyone )?(?:in|over) (?:my )?e-?mail"), self._promises),
            (_rx(r"are (?:calls and texts|texts and calls) set up"), self._phone),
        ]

    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        if not person:
            return None
        for rx, answer in self.routes:
            m = rx.fullmatch(t)
            if m:
                return await answer(m), answer.__name__.strip("_")
        return None

    def _history(self) -> dict[str, Any]:
        try:
            data = json.loads(self.app.db.get_setting(HIST_KEY, "") or "{}")
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    async def _manual(self, m: re.Match[str]) -> str:
        lines = self.app.opmanual.lines()
        if not lines:
            return "Your operating manual is empty so far. Tell me how you work best and I'll write it down."
        more = f" Plus {len(lines) - 6} more on the page." if len(lines) > 6 else ""
        return "Your operating manual. " + " ".join(x.rstrip(".") + "." for x in lines[:6]) + more

    async def _focus(self, m: re.Match[str]) -> str:
        out = await self.app.focuswindow.today()
        w = out.get("window")
        if not w:
            return "I can't find a focus window today from your calendar."
        return f"{w['start']} to {w['end']}: {out['why']}."

    async def _outbound(self, m: re.Match[str]) -> str:
        snap = self.app.outbound.snapshot()
        outside = [r["host"] for r in snap["hosts"] if not r.get("local")][:5]
        return snap["summary"] + (f" Most recent: {', '.join(outside)}." if outside else "")

    async def _letter(self, m: re.Match[str]) -> str:
        today = self.app.clock.now().date()
        month = MONTHS.index(m.group("month").lower()) + 1
        year = today.year if month <= today.month else today.year - 1
        # the kept letter when there is one; else the plain template, not saved (a month still running stays unwritten)
        out = self.app.letters.saved(f"{year:04d}-{month:02d}") or compose(
            self.app.missions.board()["missions"], self._history(), year, month)
        return out["text"]

    async def _odds(self, m: re.Match[str]) -> str:
        rows = board_odds(self.app.missions.board()["missions"], self._history(), self.app.clock.now().date())
        return " ".join(r["line"] for r in rows) or "No missions to put odds on."

    async def _family(self, m: re.Match[str]) -> str:
        return FamilyRhythm(self.app.people).view()["line"] or "Nothing about your family is in my notes yet."

    async def _clean_slate(self, m: re.Match[str]) -> str:
        line = self.app.cleanslate.plan()["line"]
        return line if line.startswith("Already") else f"{line} Say \"apply the clean slate\" and I'll do it."

    async def _meetings(self, m: re.Match[str]) -> str:
        out = self.app.agenda_radar.upcoming()
        if not out["meetings"]:
            checked = "" if out["last_check"] else " I haven't checked BoardBook yet."
            return f"I have no upcoming school board meeting with an agenda.{checked}"
        return " ".join(f"{r['title']}, {r['when']}: {r['line']}" for r in out["meetings"][:3])

    async def _journal(self, m: re.Match[str]) -> str:
        out = self.app.journal.entries(m.group("mission"), 4)
        if not out["entries"]:
            return out["note"]
        return f"{out['mission']}, newest first. " + " ".join(
            f"{e['day']}: {e['text'].rstrip('.')}." for e in out["entries"])

    async def _promises(self, m: re.Match[str]) -> str:
        rows = self.app.sent_promises.promised()
        if not rows:
            return "Nothing you promised in sent mail is open."
        more = f" Plus {len(rows) - 5} more." if len(rows) > 5 else ""
        return "Open from your sent mail: " + "; ".join(
            f"{r['what']}" + (f" ({r['who']}, due {r['due']})" if r["due"] else f" ({r['who']})")
            for r in rows[:5]) + "." + more

    async def _phone(self, m: re.Match[str]) -> str:
        if self.app.telephony.driver.linked():
            return "Yes: calls and texts go through Phone Link on DUMMY, from your own number. Each one waits for your yes."
        return "Not yet: Phone Link on DUMMY isn't linked to your phone."
