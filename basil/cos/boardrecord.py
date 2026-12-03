"""Board record tracker (BACKLOG §23): current board members' public votes and statements on the user's issues, from the
board digests, with sources.

Votes come from the minutes' own text in plain code (no model): each motion ("Motion by Smith, second by Lee, to
approve the 2026-27 budget") and its roll call ("Ayes: Smith, Lee, Park. Nays: Jones. Absent: Kim.", "Motion
carried 6-1 with Jones voting no", "carried unanimously") is parsed when a digest is saved and kept with it.
Statements are only what the document attributes to a member (the digest's model reads them out, never invents
them). Every row carries its source: the meeting date and whether it was the agenda or the minutes.

"how did Jones vote on the budget?" and "board record for Jones" answer from it.
"""
from __future__ import annotations

import re
from typing import Any

_TITLE = re.compile(r"^(?:(?:board )?(?:member|president|vice[- ]president|clerk|treasurer|commissioner|director|"
                    r"trustee)s?|mr|mrs|ms|dr)\.?\s+", re.I)
_MOTION = re.compile(r"\b(?i:motion|moved)\s+(?i:was made\s+)?(?i:by)\s+(?P<mover>[A-Z][\w.'-]*(?:\s+[A-Z][\w.'-]*){0,2}),?"
                     r"\s+(?i:and\s+)?(?i:second(?:ed)?)\s+(?i:by)\s+(?P<second>[A-Z][\w.'-]*(?:\s+[A-Z][\w.'-]*){0,2}),?"
                     r"\s+to\s+(?P<what>(?:[^.;]|\.(?!\s|$)){4,220})")  # "$1.5 million" keeps going
# a period ends the roll call, except after a title or an initial
_LIST = (r"(?P<names>[A-Z][^;\n]*?)(?=(?<!\bMr)(?<!\bMs)(?<!\bDr)(?<!Mrs)(?<![ ,][A-Z])\.(?:\s|$)|;|\n|$)")
_ROLL = {"yes": re.compile(r"\b(?i:ayes?|yeas?|voting (?:yes|aye))\s*[:\-]\s*" + _LIST),
         "no": re.compile(r"\b(?i:nays?|noes|voting no)\s*[:\-]\s*" + _LIST),
         "abstain": re.compile(r"\b(?i:abstain(?:ed|ing|s)?)\s*[:\-]\s*" + _LIST),
         "absent": re.compile(r"\b(?i:absent)\s*[:\-]\s*" + _LIST)}
_AGAINST = re.compile(r"\b(?i:with)\s+(?P<names>[A-Z][\w.'-]*(?:(?:,\s*|\s+and\s+)[A-Z][\w.'-]*)*)\s+(?i:voting (?:no|nay)|"
                      r"opposed|dissenting)")
_ISSUE_STOP = {"the", "a", "an", "on", "of", "to", "for", "about", "that", "this"}


def issue_words(issue: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9][a-z0-9'-]*", str(issue or "").lower()) if w not in _ISSUE_STOP]


def about(issue: list[str], text: str) -> bool:
    hay = str(text or "").lower()
    return all(w in hay for w in issue)
_RESULT = re.compile(r"\bmotion\s+(?P<r>carried|passed|failed|died|approved)(?:\s+(?P<a>\d{1,2})\s*[-–]\s*(?P<b>\d{1,2}))?"
                     r"|\b(?P<u>unanimous(?:ly)?)\b", re.I)
VOTES = ("yes", "no", "abstain", "absent")


def names_in(text: str) -> list[str]:
    out = []
    for part in re.split(r",\s*(?:and\s+)?|\s+and\s+|\s*&\s*", text or ""):
        name = _TITLE.sub("", part.strip(" .")).strip()
        if name and name[0].isupper() and len(name) <= 40 and name.lower() not in ("none", "n/a", "all"):
            out.append(name)
    return out


def surname(name: str) -> str:
    return _TITLE.sub("", str(name or "").strip()).split()[-1].lower() if str(name or "").strip() else ""


def parse_votes(text: str) -> list[dict[str, Any]]:
    """Every motion in the minutes with its mover, seconder, the roll call when stated, and the result."""
    text = " ".join(str(text or "").split())  # a roll call broken across lines is one list
    found = list(_MOTION.finditer(text))
    out = []
    for i, m in enumerate(found):
        end = found[i + 1].start() if i + 1 < len(found) else min(len(text), m.end() + 600)
        after = text[m.end():end]
        roll: dict[str, list[str]] = {k: [] for k in VOTES}
        for k, rx in _ROLL.items():
            r = rx.search(after)
            if r:
                roll[k] = names_in(r.group("names"))
        against = _AGAINST.search(after)
        if against and not roll["no"]:
            roll["no"] = names_in(against.group("names"))
        res = _RESULT.search(after)
        result, tally = "", ""
        if re.search(r"\bunanimous(?:ly)?\b", after, re.I):
            result = "carried unanimously"
        elif res:
            if res.group("u"):
                result = "carried unanimously"
            else:
                word = res.group("r").lower()
                result = "failed" if word in ("failed", "died") else "carried"
                if res.group("a"):
                    tally = f"{res.group('a')}-{res.group('b')}"
        mover, second = names_in(m.group("mover"))[:1], names_in(m.group("second"))[:1]
        for who in mover + second:  # moving or seconding a motion is a yes unless the roll says otherwise
            if not any(surname(who) == surname(n) for k in VOTES for n in roll[k]):
                roll["yes"].append(who)
        out.append({"motion": " ".join(m.group("what").split())[:220], "mover": (mover or [""])[0],
                    "second": (second or [""])[0], "result": result, "tally": tally, **roll})
    return out


class BoardRecord:
    def __init__(self, digests: Any) -> None:
        self.digests = digests

    def _rows(self) -> list[dict[str, Any]]:
        try:
            return self.digests.list(200)
        except Exception:  # noqa: BLE001
            return []

    @staticmethod
    def _source(d: dict[str, Any]) -> str:
        return f"{d['meeting']} {d.get('kind') or 'minutes'}" + (f" ({d['title']})" if d.get("title") else "")

    def members(self) -> list[str]:
        """Everyone named in a roll call or a statement, by surname, most-seen first."""
        seen: dict[str, tuple[int, str]] = {}
        for d in self._rows():
            dig = d["digest"]
            for v in dig.get("votes") or []:
                for k in VOTES:
                    for n in v.get(k) or []:
                        self._seen(seen, n)
                for n in (v.get("mover"), v.get("second")):
                    if n:
                        self._seen(seen, n, count=0)  # the fullest name the minutes give ("Pat Jones")
            for st in dig.get("statements") or []:
                if st.get("member"):
                    self._seen(seen, st["member"])
        return [full for _, (c, full) in sorted(seen.items(), key=lambda kv: -kv[1][0])]

    @staticmethod
    def _seen(seen: dict[str, tuple[int, str]], name: str, count: int = 1) -> None:
        clean = _TITLE.sub("", str(name).strip())
        s = surname(clean)
        if not s:
            return
        c, full = seen.get(s, (0, clean))
        seen[s] = (c + count, clean if len(clean) > len(full) else full)

    def name_for(self, member: str) -> str:
        """The member as the minutes name them ("olson" → "Olson")."""
        s = surname(member)
        return next((n for n in self.members() if surname(n) == s), member.strip().title())

    def record(self, member: str = "", issue: str = "") -> dict[str, Any]:
        who = surname(member) if member else ""
        member = self.name_for(member) if member else ""
        want = issue_words(issue)
        votes, said = [], []
        for d in self._rows():
            dig, src = d["digest"], self._source(d)
            for v in dig.get("votes") or []:
                if want and not about(want, v.get("motion", "")):
                    continue
                for k in VOTES:
                    for n in v.get(k) or []:
                        if not who or surname(n) == who:
                            votes.append({"member": n, "vote": k, "motion": v["motion"], "result": v.get("result", ""),
                                          "tally": v.get("tally", ""), "meeting": d["meeting"], "source": src})
            for st in dig.get("statements") or []:
                if who and surname(st.get("member", "")) != who:
                    continue
                if want and not about(want, f"{st.get('said', '')} {st.get('item', '')}"):
                    continue
                said.append({"member": st.get("member", ""), "said": st.get("said", ""), "item": st.get("item", ""),
                             "meeting": d["meeting"], "source": src})
        return {"member": member, "issue": issue, "votes": votes, "statements": said,
                "say": self.line(member, issue, votes, said)}

    @staticmethod
    def line(member: str, issue: str, votes: list[dict[str, Any]], said: list[dict[str, Any]]) -> str:
        about = " on " + issue if issue else ""
        who = member or "the board"
        if not votes and not said:
            return (f"No recorded votes or statements for {who}{about} in the board digests yet. They fill from the "
                    "minutes you share with Basil.")
        word = {"yes": "voted yes", "no": "voted no", "abstain": "abstained", "absent": "was absent"}
        bits = [f"{word[v['vote']] if member else v['member'] + ' ' + word[v['vote']]} on \"{v['motion']}\" "
                f"({v['meeting']}{', ' + v['tally'] if v['tally'] else ''})" for v in votes[:4]]
        bits += [f"said \"{s['said']}\" ({s['meeting']})" if member else f"{s['member']} said \"{s['said']}\" "
                 f"({s['meeting']})" for s in said[:2]]
        more = len(votes) + len(said) - len(bits)
        return (f"{member.strip() + ' ' if member else ''}{'; '.join(bits)}"
                + (f"; and {more} more" if more > 0 else "") + ". From the board minutes Basil has.")

    _ASK = re.compile(r"^(?:basil[, ]+)?(?:how did (?P<m1>[a-z][\w.'-]*(?: [a-z][\w.'-]*)?) vote(?: on (?P<i1>.{2,80}?))?"
                      r"|(?:the )?board record (?:for|on) (?P<m2>[a-z][\w.'-]*(?: [a-z][\w.'-]*)?))\??$")

    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        m = self._ASK.match(re.sub(r"\s+", " ", str(t or "").strip().lower()).rstrip("!."))
        if not m:
            return None
        member = m.group("m1") or m.group("m2") or ""
        if member in ("i", "you", "we", "they", "the board", "everyone"):
            return None
        if not any(surname(member) == surname(n) for n in self.members()):
            return None  # not a board member Basil has seen: leave it to the brain
        return self.record(member, m.group("i1") or "")["say"], "boardrecord"


def register_board_record_tools(registry: Any, record: BoardRecord) -> None:
    from ..skills.registry import Tool, obj_schema

    async def board_record(a: dict[str, Any], c: Any) -> Any:
        if not a.get("member") and not a.get("issue"):
            return {"members": record.members(), "note": "Board members seen in the saved minutes, most-seen first."}
        out = record.record(str(a.get("member") or ""), str(a.get("issue") or ""))
        out["note"] = ("Only votes and statements stated in the board minutes the user shared; cite each row's source "
                       "(meeting date). If there are none, say the minutes Basil has don't cover it.")
        return out

    registry.register(Tool(
        "board_record", "the school district board members' public record from the minutes the user shared: each "
                        "member's votes (yes, no, abstain, absent) on each motion and what the minutes say they said, "
                        "with the meeting as the source. member and/or issue (a word in the motion, like 'budget' or "
                        "'referendum') narrow it; neither lists the members seen.",
        obj_schema({"member": {"type": "string"}, "issue": {"type": "string"}}),
        board_record, category="cos", timeout_s=10))
