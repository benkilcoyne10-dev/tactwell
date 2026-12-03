"""Feature flags: every overnight feature can be switched off in one tap from the morning reveal.

A flag is the item id from the roadmap (``21-what-i-keep``). Flags are on unless the user switches one off; the
off list lives in the settings table (``flags.off``). ``SWITCHES`` says what switching each one off does, so
the reveal only offers the button where it means something; fixes that only make things safer or more
readable (labels, contrast, the flags themselves) stay on.

Switching a feature off never deletes its data and never weakens a safety gate: it hides the feature
(HUD) and refuses its routes (server) until the user turns it back on.
"""
from __future__ import annotations

import json
from typing import Any

from . import generic
from . import paid
from .hal.offline import CHOICE_KEY

KEY = "flags.off"
OFF_IN_FRESH_STORE = ["23-local-events-radar", "23-news-radar", "23-price-watch", "23-program-radar", "23-connectivity-probe",
                     "23-google-workspace", "23-spotify", "23-phone-link", "23-bluetooth-presence", "23-house-automations",
                     "23-package-check", "23-agenda-radar"]  # polls the web, so a clean/demo profile starts without it

# id → what turning it off does (shown under the button), plus the API path prefixes it gates
SWITCHES: dict[str, dict[str, Any]] = {
    "21-one-settings-page": {"label": "Settings page", "off": "Hides Basil → Settings. Your saved settings stay in effect.",
                             "routes": []},
    "21-today-stays-fast": {"label": "Lazy Today", "off": "Today loads every card at once again, like before.",
                            "routes": []},
    "23-local-events-radar": {"label": "Local events radar", "off": "Basil stops looking up local events on the web. Nothing is deleted. New installs start with this off.", "routes": []},
    "23-news-radar": {"label": "News radar", "off": "Basil stops looking up local news. Nothing is deleted. New installs start with this off.", "routes": []},
    "23-price-watch": {"label": "Price watch", "off": "Basil stops checking prices on the pages you watch. Watches are kept. New installs start with this off.", "routes": []},
    "23-program-radar": {"label": "Program radar", "off": "Basil stops looking up grant and program pages. Nothing is deleted. New installs start with this off.", "routes": []},
    "23-connectivity-probe": {"label": "Connectivity check", "off": "Basil stops testing whether the internet is up, so offline mode and the internet-down alert never trigger. New installs start with this off.", "routes": []},
    "23-google-workspace": {"label": "Google Gmail and Calendar (optional)", "off": "Basil makes no call to Google: no mail or calendar reads or writes. Your sign-in is kept. New installs start with this off.", "routes": []},
    "23-spotify": {"label": "Spotify (optional)", "off": "Basil makes no call to Spotify, so no music control. Your sign-in is kept. New installs start with this off.", "routes": []},
    "23-phone-link": {"label": "Phone Link calls and texts (optional)", "off": "Basil doesn't drive Phone Link, so no calls or texts and no contact lookups. New installs start with this off.", "routes": []},
    "23-bluetooth-presence": {"label": "Bluetooth and presence (optional)", "off": "Basil stops scanning Bluetooth, so it can't tell your phone is near or which speaker is connected. New installs start with this off.", "routes": []},
    "23-house-automations": {"label": "House automations (optional)", "off": "Basil makes no call to Home Assistant: no house reads or device commands. New installs start with this off.", "routes": []},
    "23-package-check": {"label": "Package vulnerability check (optional)", "off": "When on, once a week the name and version of every installed Python package and of the screen's npm packages is sent to api.osv.dev. Off: nothing is sent. New installs start with this off.", "routes": []},
    "23-agenda-radar": {"label": "School board agenda radar (optional)", "off": "When on, Basil reads one school district's public meeting list on meetings.boardbook.org every 6 hours. Off: no request. New installs start with this off.", "routes": []},
    "23-watch-any-page": {"label": "Page watches", "off": "Basil stops checking the pages you asked him to watch. "
                          "The watches are kept and pick up again when it's back on.", "routes": ["/api/page-watches"]},
    "23-project-files": {"label": "Project files", "off": "Hides the Project files card. The folders and Basil's "
                         "project tools stay.", "routes": ["/api/projects"]},
    "23-one-conversation-everywhere": {"label": "One conversation", "off": "Phone voice, chat and the wall tablets "
                                       "go back to separate conversations, and a chat opens empty. Nothing is "
                                       "deleted.", "routes": ["/api/thread"]},
    "23-instant-commands": {"label": "Instant commands", "off": "Time, timers, reminders, tasks, lights and the "
                            "thermostat go back through the model (slower, same result).", "routes": []},
    "23-offer-builder": {"label": "Offer builder", "off": "Hides the coaching offer card. Your edits are kept.",
                         "routes": ["/api/offer"]},
    "23-lead-pipeline": {"label": "Lead pipeline", "off": "Hides the pipeline strip and stops the one-sentence lead "
                         "capture. Clients and their notes stay.", "routes": ["/api/pipeline"]},
    "23-client-progress-reports": {"label": "Progress reports", "off": "Hides the progress report on the coaching "
                                   "card. Sessions and your notes on each page are kept.",
                                   "routes": ["/api/client-report"]},
    "23-skill-writer": {"label": "Skill writer", "off": "Basil stops writing skills from what you do by hand. Skills already written stay.",
                        "routes": []},
    "23-campaign-war-room": {"label": "Campaign war room", "off": "\"War room\" goes back to the brain and the "
                             "readout route is refused. The campaign data stays.", "routes": ["/api/warroom"]},
    "23-forum-and-debate-prep": {"label": "Forum and debate prep", "off": "\"Forum prep\" goes back to the brain and "
                                 "the practice panel hides. Saved practice answers stay.", "routes": ["/api/forumprep"]},
    "23-network-map-for-the-missions": {"label": "Network map", "off": "Hides the network card on Missions and "
                                        "\"who can help with…\" goes back to the brain. Nobody's record changes.",
                                        "routes": ["/api/network"]},
    "23-wakes-when-you-walk-up": {"label": "Wakes when you walk up", "off": "The station tablet stops using its "
                                  "front camera; the screen stays at full brightness and wakes on touch and house "
                                  "motion only.", "routes": []},
    "23-since-you-slept": {"label": "Since you slept", "off": "Hides the morning band of what moved overnight and "
                           "\"what moved overnight?\" goes back to the brain. The 10 PM readings stay.",
                           "routes": ["/api/since-slept"]},
    "23-hours-into-missions": {"label": "Hours into missions", "off": "Hides the hours-this-week card on Missions "
                               "and \"where did my hours go?\" goes back to the brain.",
                               "routes": ["/api/mission-hours"]},
    "23-captain-s-log": {"label": "Captain's log", "off": "Hides the captain's log on Memory and \"what did I do "
                         "last Tuesday?\" goes back to the brain. Entries already written stay.",
                         "routes": ["/api/captains-log"]},
    "23-monthly-letter-from-basil": {"label": "Monthly letter", "off": "Hides the monthly letter on Memory. Letters "
                                     "already written stay, and you can still ask for one.", "routes": ["/api/letter"]},
    "23-war-council-by-voice": {"label": "War council by voice", "off": "\"War council\" goes back to reading the "
                                "summary in one go; bets you already took stay taken.", "routes": []},
    "21-what-i-keep": {"label": "What I keep", "off": "Hides What I keep and refuses its export and delete.",
                       "routes": ["/api/keep"]},
    "23-guest-protocol": {"label": "Guest mode", "off": "Takes the guest curtain down and \"guest mode\" goes "
                          "back to the brain.", "routes": ["/api/guest"]},
}


def seed_fresh_store(db: Any) -> None:
    """Brand-new store (no settings at all): start with the network-polling features off. Existing stores are untouched."""
    if not db.query("SELECT 1 FROM settings LIMIT 1"):
        db.set_setting(KEY, json.dumps(OFF_IN_FRESH_STORE))
        db.set_setting(paid.KEY, "off")  # nothing nobody asked for costs money
        db.set_setting(CHOICE_KEY, "off")  # no pretend house until asked for (unless HARDWARE_MODE says)
        db.set_setting(generic.MARK, "1")  # none of the first owner's own life on it


class Flags:
    def __init__(self, db: Any, hide_owner: bool = False) -> None:
        self.db = db
        self.hidden = (generic.FLAG, *generic.SWITCHES_OFF) if hide_owner else ()

    def off(self) -> list[str]:
        return sorted({*self._chosen(), *self.hidden})

    def _chosen(self) -> list[str]:
        try:
            data = json.loads(self.db.get_setting(KEY, "[]") or "[]")
        except ValueError:
            return []
        return sorted({str(x) for x in data if isinstance(x, str)}) if isinstance(data, list) else []

    def is_on(self, flag: str) -> bool:
        return flag not in self.off()

    def set(self, flag: str, on: bool) -> dict[str, Any]:
        if flag not in SWITCHES or flag in self.hidden:
            raise ValueError(f"{flag!r} can't be switched off (it isn't a feature with a switch)")
        current = set(self._chosen())
        (current.discard if on else current.add)(flag)
        self.db.set_setting(KEY, json.dumps(sorted(current)))
        return {"id": flag, "on": on}

    def blocks(self, path: str) -> str:
        """The flag that switches this API path off right now, or ''."""
        if self.hidden and generic.hidden_route(path):
            return generic.FLAG
        off = self.off()
        for flag in off:
            for prefix in SWITCHES.get(flag, {}).get("routes", []):
                if path == prefix or path.startswith(prefix + "/"):
                    return flag
        return ""

    def page(self) -> dict[str, Any]:
        off = set(self.off())
        return {"off": sorted(off),
                "switches": [{"id": k, "label": v["label"], "off_does": v["off"], "on": k not in off}
                             for k, v in SWITCHES.items() if k not in self.hidden]}
