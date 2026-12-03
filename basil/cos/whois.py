"""Who an email sender is to the user ("mom", "coaching lead", "VA"), shown beside the email's summary.

Only exact matches against his own records: a wrong label is worse than none, so a shared first name never counts.
People, clients and supporters match on the sender's display name, which anyone can type: the label says what the
name matches, not that the mail is really theirs. "VA" comes from the address alone.
"""
from __future__ import annotations

import logging
import re
from email.utils import parseaddr
from typing import Any

log = logging.getLogger(__name__)

CLIENT_WORDS = {"lead": "coaching lead", "trial": "trial client", "paying": "coaching client",
                "alumni": "former client"}


FAMILY_SURNAME = ""  # lowercase; set it if relatives share a surname, so a card holding only "Pat" matches "Pat Smith"


class WhoIs:
    def __init__(self, db: Any) -> None:
        self.db = db

    def __call__(self, sender: str, address: str = "") -> str:
        sender = str(sender or "").strip()
        if "<" in sender or re.fullmatch(r"\S+@\S+", sender):
            shown, addr = parseaddr(sender)
        else:  # a name alone, as the Gmail provider stores it (parseaddr would read "Pat Doe" as an address)
            shown, addr = sender.strip('"'), ""
        addr = address or addr
        if "," in shown:  # "Becker, Brady"
            last, _, first = shown.partition(",")
            shown = f"{first} {last}"
        name = " ".join(shown.split())
        if name:
            # a family card holds the first name only ("Pat"); the family surname makes it the same person
            first = name[:-len(FAMILY_SURNAME) - 1] if FAMILY_SURNAME and name.lower().endswith(" " + FAMILY_SURNAME) else name
            row = self._one("SELECT relation FROM people WHERE relation != '' AND (name=? OR name=?)", name, first)
            if row:
                return str(row["relation"])
            row = self._one("SELECT stage FROM clients WHERE name=? COLLATE NOCASE", name)
            if row and row["stage"] in CLIENT_WORDS:
                return CLIENT_WORDS[row["stage"]]
            if self._one("SELECT 1 AS x FROM supporters WHERE name=? COLLATE NOCASE AND status != 'declined'", name):
                return "campaign supporter"
        domain = addr.rpartition("@")[2].lower()
        return "VA" if domain == "va.gov" or domain.endswith(".va.gov") else ""

    def _one(self, sql: str, *args: Any) -> Any:
        try:
            return self.db.one(sql, args)
        except Exception:  # noqa: BLE001  (a store that isn't set up never hides the email)
            log.debug("whois lookup failed", exc_info=True)
            return None
