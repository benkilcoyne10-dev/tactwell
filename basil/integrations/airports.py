"""A small built-in airport table: names and IATA codes to coordinates.

Kept local on purpose: looking up a city name online would send the user's travel plans to a third party,
while sending an airport's public coordinates to the weather service reveals nothing personal.
"""
from __future__ import annotations

import re

from ..localpack import PACK

# code: (name, lat, lon, words that identify it in a calendar title or location)
AIRPORTS: dict[str, tuple[str, float, float, tuple[str, ...]]] = {
    "ORD": ("O'Hare", 41.9786, -87.9048, ("o'hare", "ohare", "o hare")),
    "MDW": ("Midway", 41.7868, -87.7522, ("midway",)),
    "SGF": ("Springfield", 37.2457, -93.3886, ("springfield",)),
    "ATL": ("Atlanta", 33.6407, -84.4277, ("atlanta",)),
    "DFW": ("Dallas", 32.8998, -97.0403, ("dallas", "fort worth")),
    "DEN": ("Denver", 39.8561, -104.6737, ("denver",)),
    "DTW": ("Detroit", 42.2162, -83.3554, ("detroit",)),
    "CLT": ("Charlotte", 35.2144, -80.9473, ("charlotte",)),
    "PHX": ("Phoenix", 33.4342, -112.0116, ("phoenix",)),
    "LAS": ("Las Vegas", 36.0840, -115.1537, ("las vegas", "vegas")),
    "LAX": ("Los Angeles", 33.9416, -118.4085, ("los angeles",)),
    "SFO": ("San Francisco", 37.6213, -122.3790, ("san francisco",)),
    "SEA": ("Seattle", 47.4502, -122.3088, ("seattle",)),
    "JFK": ("JFK", 40.6413, -73.7781, ("jfk", "kennedy")),
    "LGA": ("LaGuardia", 40.7769, -73.8740, ("laguardia",)),
    "EWR": ("Newark", 40.6895, -74.1745, ("newark",)),
    "BOS": ("Boston", 42.3656, -71.0096, ("boston",)),
    "MCO": ("Orlando", 28.4312, -81.3081, ("orlando",)),
    "IAH": ("Houston", 29.9902, -95.3368, ("houston",)),
}
# airports near home come from data/local_places.yaml
AIRPORTS.update({c: (a[0], a[1], a[2], tuple(a[3])) for c, a in (PACK.get("airports") or {}).items()})


def find(text: str) -> str | None:
    """The airport a piece of calendar text refers to (an IATA code or a known name), or None."""
    low = (text or "").lower()
    for code in re.findall(r"\b([A-Z]{3})\b", text or ""):
        if code in AIRPORTS:
            return code
    named = [(low.find(w), code) for code, (_name, _lat, _lon, words) in AIRPORTS.items() for w in words if w in low]
    return min(named)[1] if named else None


# the word, or an airline's own code: any two capitals made "CS 101" and "PT 0600" flights
FLIGHT_RE = re.compile(r"(?i:\b(?:flight|flying)\b|\bfly (?:to|out|home|back|into)\b)|(?i:\bfly) [A-Z]{3}\b|"  # not "Fly fishing"
                       r"\b(?:AA|UA|DL|WN|AS|B6|F9|NK|G4|SY|HA|AC|BA|LH|AF|KL|WS)\s?\d{3,4}\b")
_CODE_RE = re.compile(r"\b([A-Z]{2})\s?(\d{3,4})\b")


def _place(code: str | None) -> dict | None:
    if not code or code not in AIRPORTS:
        return None
    name, lat, lon, _ = AIRPORTS[code]
    return {"code": code, "name": name, "lat": lat, "lon": lon}


def trip_legs(events: list[dict]) -> list[dict]:
    """The flight legs among calendar events, in order, with both airports' coordinates for the HUD's
    flight arc. A leg with no stated origin starts where the previous leg landed (a connection). Legs
    whose airports can't be placed are left out rather than guessed."""
    flights = sorted((e for e in events if not e.get("all_day") and FLIGHT_RE.search(str(e.get("title") or ""))),
                     key=lambda e: str(e.get("start") or ""))
    raw = [list(legs(str(ev.get("title") or ""), str(ev.get("location") or ""))) for ev in flights]
    # a connection ties legs together: a leg with no destination ("Flight to Chicago") lands where the next
    # leg leaves from, and a leg with no origin leaves from where the last one landed
    for i in range(len(raw)):
        if raw[i][1] is None and i + 1 < len(raw):
            raw[i][1] = raw[i + 1][0]
        if raw[i][0] is None and i > 0:
            raw[i][0] = raw[i - 1][1]
    out: list[dict] = []
    for ev, (origin, dest) in zip(flights, raw):
        title = str(ev.get("title") or "")
        a, b = _place(origin), _place(dest)
        if not a or not b or a["code"] == b["code"]:
            continue
        m = _CODE_RE.search(title)
        out.append({"from": a, "to": b, "start": ev.get("start"), "end": ev.get("end"),
                    "flight": f"{m.group(1)} {m.group(2)}" if m else ""})
    return out


def legs(title: str, location: str) -> tuple[str | None, str | None]:
    """(from, to) airport codes for one flight event: 'to X' in the title is the destination; the location
    (or 'from X' / 'X to Y') is the origin."""
    t = title or ""
    to = None
    m = re.search(r"\bto\s+([^()]+?)\s*(?:\(|$)", t, re.IGNORECASE)
    if m:
        to = find(re.split(r"\b(?:from|via)\b", m.group(1), flags=re.IGNORECASE)[0])
    origin = find(location or "")
    if origin is None:
        m = re.search(r"([^:]+?)\s+to\s+", t, re.IGNORECASE)
        if m:
            origin = find(m.group(1).split(":")[-1])
    if origin == to:
        origin = None
    return origin, to
