"""Network map for the missions: who can help each ambition, when the user last talked to them, and the next ask.

It's built from the records Basil already keeps, so nothing is typed twice and nothing is guessed:

* **School board seat**: volunteers and supporters (``cos/supporters.py``) and voters who were promised a call
  back (``cos/voter_talks.py``).
* **Acme Coaching launch**: leads, trials, paying clients and alumni (``cos/crm.py``).
* **Any mission**: people on the user's people cards (``cos/people.py``) whose relation or notes say how they fit
  ("mentor", "VBOC advisor", "lifting partner", "landlord").

Each person carries the date the user last talked to them and one next ask that fits where they stand (an offered
volunteer gets asked for the help they offered; a trial gets asked to join; a happy paying client gets asked for a
referral). The list leads with the people going cold, because that's what a contact list hides. Nothing is sent
to anyone: the ask is for the user to make. He can have it written out ("draft the ask for Sam", "draft an intro between
Sam and Dana"): a plain-code draft in his voice, with the lines only he can write left in [brackets]. Family on the people cards (Sam, Pat, Nia) only appear when their
card says how they help a mission.
"""
from __future__ import annotations

from ..localpack import L

import re
from datetime import date
from typing import Any

COLD_DAYS = 14

MISSION_NAMES = {"school-board": "School board seat", "coaching": "Acme Coaching launch",
                 "maple-ave": "Maple Ave as home base", "strength": "Strength"}
# a people card's relation + notes -> the missions it helps (word-boundary, case-insensitive)
_FITS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("school-board", re.compile(L(r"\b(?:school board|campaign|candidate|clerk|superintendent|principal|teacher|"
                                r"precinct|voter|endorse\w*|sasb|alderman|council)\b"), re.I)),
    ("coaching", re.compile(L(r"\b(?:mentor|advisor|adviser|vboc|msbc|sba|score|business|coaching|client|referr\w*|"
                            r"accountant|lawyer|attorney|marketing|website)\b"), re.I)),
    ("maple-ave", re.compile(r"\b(?:landlord|realtor|movers?|moving|maple|neighbou?r|contractor|plumber|"
                               r"electrician|handyman|utility)\b", re.I)),
    ("strength", re.compile(r"\b(?:trainer|lifting|lift partner|spotter|gym|physio|physical therapist|"
                            r"training partner|powerlift\w*|lacrosse coach)\b", re.I)),
)
_ASK = re.compile(r"^(?:basil[, ]+)?(?:show me |open |what'?s |give me )?(?:the |my )?network(?: map)?[.?!]*$"
                  r"|^(?:basil[, ]+)?who can help (?:me )?(?:with |on )?(?:the |my )?(?P<what>[\w &'-]+?)[.?!]*$", re.I)
_WHAT = (("school-board", r"campaign|school ?board|race|election|run"), ("coaching", r"coaching|business|launch|clients?"),
         ("maple-ave", r"move|moving|maple|house|home"), ("strength", r"training|lifting|strength|gym"))


def mission_for(text: str) -> str | None:
    for mid, rx in _WHAT:
        if re.search(rf"\b(?:{rx})\b", text, re.I):
            return mid
    return None


_DRAFT = re.compile(r"^(?:basil[, ]+)?(?:draft|write)(?: me)? (?:(?:the|an?|my) )?"
                    r"(?:(?:ask|message|note) (?:to|for) (?P<name>[\w .'-]+?)"
                    r"|intro(?:duction)? (?:between (?P<a>[\w .'-]+?) and (?P<b>[\w .'-]+?)"
                    r"|(?:of|for) (?P<c>[\w .'-]+?) to (?P<d>[\w .'-]+?)))[.?!]*$", re.I)

# what the user would write, by where the person stands; [brackets] are the lines only he can write
_VOLUNTEER = {"offered": "Thank you for offering to help with {helps}. Could you start soon? [When and where.]",
              "asked": "Checking in about helping with {helps}. Does [date] work for you?",
              "confirmed": "I have a first shift for {helps}: [date, time and place]. Can you make it?",
              "active": "Thank you for the help with {helps}. Who else do you know who might want to pitch in?"}
_CLIENT = {"lead": "I would like to offer you a two-week coaching trial. Want to give it a try? [Start date.]",
           "trial": "How is the trial going for you? I would like to keep working together once it ends. Are you in?",
           "paying": "[One thing they have done well lately.] Is there someone you know who would get something out "
                     "of coaching? I would be glad to meet them.",
           "alumni": "Would you write two or three sentences about what coaching did for you, for me to share?"}
_WORK = {"school-board": "my run for school board", "coaching": "getting Acme Coaching started",
         "maple-ave": "getting the new place set up", "strength": "my training"}


def parse_draft(text: str) -> tuple[str, str] | None:
    """(name, the second name for an intro or ""), or None when it isn't a draft request."""
    m = _DRAFT.match(" ".join(str(text or "").split()))
    if not m:
        return None
    return m.group("name") or m.group("a") or m.group("c"), m.group("b") or m.group("d") or ""


def _body(row: dict[str, Any]) -> str:
    if row["source"] == "supporters":
        return _VOLUNTEER.get(row["stage"], "I wanted to check in about the campaign. [Your one ask.]").format(
            helps=row["about"])
    if row["source"] == "voter talks":
        about = f" about {row['about']}" if row["about"] else ""
        return f"This is [your name]. I said I would get back to you{about}. [Your answer.]"
    if row["source"] == "clients":
        return _CLIENT.get(row["stage"], "I wanted to check in. [Your one ask.]")
    return f"[One line about them.] I am working on {_WORK[row['mission']]}, and I would like to ask you for " \
           "[one specific thing]."


def _find(rows: list[dict[str, Any]], name: str) -> dict[str, Any]:
    want = " ".join(str(name or "").split()).lower()
    hits = [r for r in rows if r["name"].lower() == want]
    if not hits:
        hits = [r for r in rows if r["name"].lower().split()[:1] == [want]]
    names = sorted({r["name"] for r in hits})
    if len(names) > 1:
        raise ValueError(f"More than one on file: {', '.join(names)}. Which one?")
    if not hits:
        raise LookupError(f"{name or 'That person'} isn't on the network map yet.")
    return hits[0]


def draft(net: "NetworkMap", name: str, intro_to: str = "") -> dict[str, Any]:
    """A message for the user to edit and send himself: the next ask to one person, or an intro between two."""
    rows = net.entries()
    a = _find(rows, name)
    first = a["name"].split()[0]
    if not intro_to:
        return {"to": [a["name"]], "ask": a["ask"], "draft": f"Hi {first},\n\n{_body(a)}\n\nThanks,\n[your name]"}
    b = _find(rows, intro_to)
    if a["name"] == b["name"]:
        raise ValueError("An intro needs two different people.")
    other = b["name"].split()[0]
    text = (f"Hi {first} and {other},\n\nI would like to introduce you two.\n\n"
            f"{first}, this is {b['name']}. [Who {other} is to you.]\n"
            f"{other}, this is {a['name']}. [Who {first} is to you.]\n\n"
            "[Why you think they should talk.] I will let you take it from here.\n\nThanks,\n[your name]")
    return {"to": [a["name"], b["name"]], "ask": f"Introduce {a['name']} and {b['name']}", "draft": text}


def spoken_draft(net: "NetworkMap", asked: tuple[str, str]) -> str | None:
    """The instant answer; None when a name isn't on the map, so the model can take the request instead."""
    try:
        out = draft(net, *asked)
    except LookupError:
        return None
    except ValueError as exc:
        return str(exc)
    return f"A draft for you to edit and send. Nothing has been sent.\n\n{out['draft']}"


def parse_request(text: str) -> tuple[bool, str | None] | None:
    """(asked, mission or None for all), or None when it isn't a network question."""
    m = _ASK.match(" ".join(str(text or "").split()))
    if not m:
        return None
    what = m.group("what")
    if what is None:
        return True, None
    mid = mission_for(what)
    return (True, mid) if mid else None


class NetworkMap:
    def __init__(self, clock: Any, supporters: Any = None, voter_talks: Any = None, crm: Any = None,
                 people: Any = None) -> None:
        self.clock, self.supporters, self.voter_talks, self.crm, self.people = clock, supporters, voter_talks, crm, people

    def _today(self) -> date:
        return self.clock.now().date()

    def _days(self, iso: str) -> int | None:
        try:
            return (self._today() - date.fromisoformat(str(iso)[:10])).days if iso else None
        except ValueError:
            return None

    @staticmethod
    def _safe(fn: Any) -> Any:
        try:
            return fn()
        except Exception:  # noqa: BLE001 - one missing source never blanks the map
            return None

    def _entry(self, name: str, mission: str, role: str, source: str, last: str, ask: str, stage: str = "",
               about: str = "") -> dict[str, Any]:
        days = self._days(last)
        return {"name": name, "mission": mission, "role": role, "source": source, "last": (last or "")[:10],
                "days": days, "cold": days is None or days >= COLD_DAYS, "ask": ask, "stage": stage, "about": about}

    def entries(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        sup = self._safe(lambda: self.supporters.list()) if self.supporters is not None else None
        for p in sup or []:
            if p.get("status") == "declined":
                continue
            raw = p.get("helps") or ""
            helps = ", ".join(raw) if isinstance(raw, (list, tuple)) else str(raw).replace(",", ", ").strip()
            helps = helps or "help"
            ask = {"offered": f"Ask {p['name']} to start on {helps}",
                   "asked": f"Confirm {p['name']} for {helps} and give them a date",
                   "confirmed": f"Give {p['name']} a first shift: {helps}",
                   "active": f"Thank {p['name']} and ask who else would help"}.get(p.get("status", ""), f"Check in with {p['name']}")
            out.append(self._entry(p["name"], "school-board", "volunteer", "supporters",
                                   p.get("last_contact") or p.get("offered_on", ""), ask,
                                   p.get("status", ""), helps))
        brief = self._safe(lambda: self.voter_talks.brief()) if self.voter_talks is not None else None
        for f in (brief or {}).get("follow_ups", []):
            out.append(self._entry(f["who"], "school-board", "voter", "voter talks", f.get("day", ""),
                                   f"Call {f['who']} back as promised" + (f": {f['text']}" if f.get("text") else ""),
                                   about=f.get("text") or ""))
        board = self._safe(lambda: self.crm.board()) if self.crm is not None else None
        for c in (board or {}).get("clients", []):
            stage = c.get("stage")
            if stage == "lost":
                continue
            if c.get("next_touch") and c.get("next_what"):
                ask = f"{c['next_what'][:1].upper()}{c['next_what'][1:]} with {c['name']} ({c['next_touch']})"
            else:
                ask = {"lead": f"Offer {c['name']} a two-week trial",
                       "trial": f"Ask {c['name']} to join when the trial ends",
                       "paying": f"Ask {c['name']} for a referral",
                       "alumni": f"Ask {c['name']} for a testimonial"}.get(stage or "", f"Check in with {c['name']}")
            out.append(self._entry(c["name"], "coaching", stage or "client", "clients", c.get("last_touch", ""), ask,
                                   stage or ""))
        cards = self._safe(lambda: self.people.list()) if self.people is not None else None
        for p in cards or []:
            about = f"{p.get('relation', '')} {p.get('notes', '')}"
            for mid, rx in _FITS:
                if rx.search(about):
                    role = (p.get("relation") or "contact").strip()
                    out.append(self._entry(p["name"], mid, role, "people", p.get("last_talked", ""),
                                           f"Catch up with {p['name']} and ask for one specific thing for "
                                           f"{MISSION_NAMES[mid].lower()}"))
        return out

    def view(self, mission: str | None = None) -> dict[str, Any]:
        rows = [r for r in self.entries() if mission is None or r["mission"] == mission]
        # cold first (never talked counts as cold), longest silence first, then by name
        rows.sort(key=lambda r: (not r["cold"], -(r["days"] if r["days"] is not None else 10_000), r["name"].lower()))
        groups = []
        for mid, name in MISSION_NAMES.items():
            people = [r for r in rows if r["mission"] == mid]
            if not people and mission != mid:
                continue
            cold = [r for r in people if r["cold"]]
            line = f"{len(people)} {'person' if len(people) == 1 else 'people'}"
            if cold:
                c = cold[0]
                gap = "never talked" if c["days"] is None else f"{c['days']} d quiet"
                line += f"; {len(cold)} going cold ({c['name']}, {gap})"
            groups.append({"id": mid, "name": name, "people": people[:12], "count": len(people), "cold": len(cold),
                           "line": line if people else "No one on file yet"})
        return {"missions": groups, "asks": [{"name": r["name"], "mission": r["mission"], "ask": r["ask"]} for r in rows[:3]],
                "total": len(rows)}

    def spoken(self, mission: str | None = None) -> str:
        v = self.view(mission)
        if not v["total"]:
            where = MISSION_NAMES.get(mission or "", "any mission").lower()
            return (f"No one on file for {where} yet. Add volunteers, clients or a people card that says how "
                    "someone helps, and I'll map them.")
        parts = [f"{g['name']}: {g['line']}." for g in v["missions"] if g["count"]]
        if v["asks"]:
            parts.append("Next asks: " + "; ".join(a["ask"][:1].lower() + a["ask"][1:] for a in v["asks"]) + ".")
        return " ".join(parts)


def register_network_tools(registry: Any, net: NetworkMap) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    async def mission_draft(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "") not in PERSON_SOURCES:
            return {"error": "drafts to the user's contacts are only for his own asks"}
        try:
            out = draft(net, str(a.get("name") or ""), str(a.get("intro_to") or ""))
        except (LookupError, ValueError) as exc:
            return {"error": str(exc)}
        return {**out, "note": "A draft for the user to edit and send himself, in his voice: short, warm, specific. Keep "
                               "the [bracketed] lines unless he gave you the words. Never send it."}

    registry.register(Tool(
        "mission_draft", "Draft the user's next ask to someone on the mission network map (name), or an introduction "
        "between two of them (name and intro_to). Returns text to show him. Never sends anything.",
        obj_schema({"name": {"type": "string", "maxLength": 80}, "intro_to": {"type": "string", "maxLength": 80}},
                   ["name"]), mission_draft, category="cos", skill_callable=False))

    async def mission_network(a: dict[str, Any], c: Any) -> Any:
        mid = a.get("mission") or None
        return net.view(mid if mid in MISSION_NAMES else None)

    registry.register(Tool(
        "mission_network", "Who can help each of the user's missions (volunteers, voters owed a call back, coaching leads "
        "and clients, people cards that say how someone helps), when he last talked to each, who's going cold, and "
        "the next ask. Optional mission: school-board, coaching, maple-ave, strength.",
        obj_schema({"mission": {"type": "string"}}), mission_network))
