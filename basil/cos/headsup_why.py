""""Why did you tell me that?": the data and the rule behind a heads-up, read off its key and kind.

The numbers are already in the line; this adds where they came from and what made Basil bring it up. The rules
restate the sources in ``headsup.py``: change them there and here together. Plain code, no model call.
"""
from __future__ import annotations

from typing import Any

from ..localpack import L
from ._extra import extra

# (key prefix, reason). First match wins, so the longer prefixes come before "wx:".
BY_KEY: tuple[tuple[str, str], ...] = extra("headsup_why.by_key", ()) + (
    ("wx:cold:", "The weather forecast: it feels like 10°F or colder right now."),
    ("wx:wind:", "The weather forecast: wind is 20 mph or more right now."),
    ("wx:plan:", "Your calendar against the hourly forecast: an event in the next 12 hours is outdoors or needs a "
                 "drive, and the weather at that hour affects it."),
    ("cal:flight:", "A flight on your calendar in the next 36 hours; the airport time is two hours before it "
                    "leaves."),
    ("cal:soon:", "Your calendar: this starts within 45 minutes."),
    ("conflict:", "Your calendar, key dates and plan steps: two things today or tomorrow clash."),
    ("health:low:", "Your Garmin numbers: readiness is under 55 today."),
    ("protein:", "Your food log against the protein target you gave me: a session is logged today, nothing is logged "
                 "from 5 PM on, and you're 20 g or more short."),
    ("freeze:", "The forecast for your house: a low of 0°F or less, or 10°F with 15 mph wind, in the next few "
                "nights."),
    ("snow:", "The forecast for your house shows 3 inches or more overnight; I set it against your first thing "
              "in the morning and the drive time you gave me."),
    ("date:", "Your key dates list: this one is inside the warning window set for it."),
    ("plan:", "Your move plan: a step is due by tomorrow or late, or the move-in day is within two weeks."),
    ("clash:", "Your own records compared: key dates, your calendar, mission deadlines or an email give two different "
               "days or times for the same thing. I say it on the day I first find it."),
    ("moment:", "Something you told me one of your people has coming; it's the day before, the day of or the day "
                "after."),
    ("warranty:", "The warranty end date you told me for it: it's 30 days away or less."),
    ("paper:", "A paper you filed states its own expiry date: it's 30 days away or less."),
    ("census:", "Home Assistant answered for the first time, and I listed what it reported."),
    ("camera:", "The frame rate Frigate reports for each camera: this one sat at zero for two minutes or more, or "
                "has just come back from that."),
    ("sensor:battery:", "The battery level Home Assistant reports: this one is under 15%. I say it on the day I "
                        "first find it."),
    ("sensor:silent:", "What Home Assistant last heard from each motion and door sensor: this one is unavailable, or "
                       "has been quiet for two days while others reported. I say it on the day I first find it."),
    ("sensor:", "What Home Assistant reports about your sensors."),
    ("train:swap:", "Your Garmin numbers against your calendar: readiness is low on a day with a heavy session of "
                    "your own. Nothing on the calendar changes."),
    ("fit:", "Your plan steps and coursework against the free waking hours on your calendar: the work due doesn't fit "
             "before its deadline."),
    ("course:", "Your course calendar: this is due within two days."),
    ("coursestart:", "Your course calendar and the size of the assignment: today is the day to start it to finish "
                     "in time."),
    ("taxwatch:", "An email in your Gmail with a tax, assessment or insurance premium amount, set against the same "
                  "sender's figure from the year before. It shows for a week."),
    ("termcert:", "The first day of a term you gave me and your Gmail: no VA or school email about the enrollment "
                  "certification has turned up, and the term starts within two weeks."),
    ("bluetooth:low:", "This PC's Bluetooth list: a device used in the last day is at 20 percent or less."),
    ("anniv:", "A date counted from the day you set me up or the day you moved in."),
    ("caldefense:", "Your calendar: a timed event overlaps a block held for a mission in the next seven days."),
    ("eventsradar:", "A public local calendar or race listing: an event that serves one of your missions and isn't on yours."),
    ("newsradar:", "A public local news feed: a recent headline that matches one of your missions."),
    ("github:issue:", "Tactwell's public GitHub page: someone other than you opened an issue or pull request in the last three days."),
    ("github:comment:", "Tactwell's public GitHub page: someone other than you replied in the last three days."),
    ("github:page:", "Tactwell's public download page and GitHub releases, read once a day: they named different "
                     "versions two checks in a row."),
    ("github:dead:", "Tactwell's README on GitHub, read once a day: this link or download failed two checks in a row."),
    ("hn:", "Hacker News's public search: a post or comment with the word Tactwell in the last three days."),
    ("gift:", "A birthday on your people list against how long your own packages have taken to arrive (a week until "
              "three have been timed)."),
    ("usps:", "Today's USPS Informed Delivery email."),
    ("pkg:", "A shipping email from the carrier or store: it says delayed, attempted or held."),
    ("home:", "Your upkeep list: counted from the date you last did this job, and it's due within seven days or past."),
    ("nightshift:", "Work you queued for the night shift finished, and it's in your workspace."),
    ("program:", "A weekly read of Grants.gov and public program pages: a veteran-business program I hadn't told you "
                 "about."),
    ("job:", L("The weekly web search for part-time coaching and training jobs near Springfield: a listing I hadn't told ") +
             "you about."),
    ("missionflip:", "A mission's own numbers: its status changed today."),
    ("taxdocs:", "Your tax-form list against your mail: a form is a week past its send-by date with no notice."),
    ("trial:", "A coaching trial you logged: today is its day 3 check-in or day 10 conversation, or that one is "
               "still open."),
    ("idle:", "Your plan: nothing recorded on it for three days or more during a deadline stretch."),
    ("touch:", "A stay-in-touch rhythm you set for this person has passed."),
)
BY_KIND = {
    "weather": "The weather forecast: snow or ice shows up in the coming hours.",
    "route_weather": "The forecast at an airport on your trip, at the hour you're there: weather that can delay "
                     "flights.",
    "birthday": "The people notes you've given me: a birthday is within a week.",
}


def why(item: dict[str, Any]) -> str:
    """The reason for one heads-up; says so when there's nothing more than the line itself."""
    key, kind = str(item.get("key") or ""), str(item.get("kind") or "")
    if kind == "route_weather":
        return BY_KIND[kind]
    if key.startswith("github:") and key.endswith(":again"):
        return ("Tactwell's public GitHub page: someone else wrote three or more days ago and I see no answer from "
                "you. It shows for one day, once.")
    for prefix, reason in BY_KEY:
        if key.startswith(prefix):
            return reason
    return BY_KIND.get(kind) or (f"It came from your {kind.replace('_', ' ') or 'saved'} data; I have nothing on "
                                 f"it beyond the line itself.")
