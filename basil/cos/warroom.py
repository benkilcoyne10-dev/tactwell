"""Campaign war room: the school board run on one readout.

Pulls together what already lives in separate places, all from the user's real records:

* **Filing countdown**: days to the Jan 5, 5 PM nomination deadline, the forms filed, the clerk's answers.
* **Signatures**: collected against the target (the district's minimum plus the safety buffer), the daily pace
  still needed, and the signature sprint's next outing (``cos/candidacy.py``, ``cos/sigsprint.py``).
* **Volunteers**: who's in, by what they help with, and offers still waiting on a reply (``cos/supporters.py``).
* **Dates**: the campaign key dates ahead (primary, election, filing) from the key dates list.
* **Next three moves**: the mission's next best move first, then the gaps above, in order of what costs the
  race most if missed (signatures under pace, forms, unanswered volunteers, clerk questions).

Nothing here is guessed: a part with no data says so. ``spoken()`` is the voice version ("Basil, war room").
"""
from __future__ import annotations

import re
from typing import Any

_CAMPAIGN_DATE = re.compile(r"nomination|primary|election|ballot|filing|school board|campaign|candidate|signature", re.I)
_ASK = re.compile(r"^(?:basil[, ]+)?(?:open |show me |give me |what's |how's )?(?:the )?(?:campaign )?war ?room"
                  r"(?: report| update| status)?[.?!]*$", re.I)


def is_request(text: str) -> bool:
    return bool(_ASK.match(" ".join(str(text or "").split())))


class WarRoom:
    def __init__(self, candidacy: Any = None, supporters: Any = None, keydates: Any = None, missions: Any = None,
                 voter_talks: Any = None) -> None:
        self.candidacy, self.supporters, self.keydates, self.missions = candidacy, supporters, keydates, missions
        self.voter_talks = voter_talks

    def _issues(self) -> dict[str, Any] | None:
        """What voters raised at the doors (cos/voter_talks.py): top issues, what's rising, call-backs owed."""
        b = self._safe(lambda: self.voter_talks.brief(), None) if self.voter_talks is not None else None
        if not b or not b.get("total"):
            return None
        late = [o for o in b.get("follow_ups", []) if o.get("late")]
        return {"total": b["total"], "line": b.get("line", ""),
                "top": [{"issue": i["issue"], "count": i["count"], "rising": bool(i.get("rising"))}
                        for i in b.get("issues", [])[:4]],
                "owed": len(b.get("follow_ups", [])), "late": len(late),
                "oldest": {"who": late[0]["who"], "days": late[0]["days"]} if late else None}

    def _safe(self, fn: Any, default: Any) -> Any:
        try:
            return fn()
        except Exception:  # noqa: BLE001 - one missing part never blanks the whole room
            return default

    def readout(self) -> dict[str, Any]:
        kit = self._safe(lambda: self.candidacy.kit(), None) if self.candidacy is not None else None
        team = self._safe(lambda: self.supporters.summary(), None) if self.supporters is not None else None
        dates = [d for d in (self._safe(lambda: self.keydates.upcoming(150), []) if self.keydates is not None else [])
                 if _CAMPAIGN_DATE.search(str(d.get("title", "")) + " " + str(d.get("tag", "")))][:5]
        mission = None
        if self.missions is not None:
            rows = self._safe(lambda: self.missions.board().get("missions", []), [])
            mission = next((r for r in rows if r.get("id") == "school-board"), None)
        filing = None
        signatures = None
        if kit:
            filing = {"days_left": kit["days_left"], "due": kit["due"], "forms": kit["forms"], "clerk": kit["clerk"],
                      "window_open": kit["window_open"],
                      "left": kit.get("left"), "passed": kit.get("passed", False)}
            signatures = {"collected": kit["collected"], "target": kit["target"], "min": kit["required_min"],
                          "max": kit["required_max"], "per_day": kit["per_day"], "under": kit["under_buffer"],
                          "over_max": kit["over_max"], "sprint": (kit.get("sprint") or {}).get("line", ""),
                          "status": kit.get("status")}
        volunteers = None
        if team:
            volunteers = {"in": team.get("in", team.get("confirmed", 0)), "by_help": team.get("by_help", {}),
                          "waiting": team.get("waiting", []), "line": team.get("line", "")}
        issues = self._issues()
        return {"filing": filing, "signatures": signatures, "volunteers": volunteers, "dates": dates,
                "issues": issues,
                "mission": {"status": mission.get("status"), "line": mission.get("line", ""),
                            "next_move": (mission.get("next_move") or {}).get("move", "")} if mission else None,
                "moves": self.moves(filing, signatures, volunteers, mission, issues)}

    @staticmethod
    def moves(filing: Any, sig: Any, vol: Any, mission: Any, issues: Any = None) -> list[str]:
        out: list[str] = []
        mv = ((mission or {}).get("next_move") or {}).get("move", "")
        if mv:
            out.append(mv)
        if sig and sig.get("target") is None:
            out.append("Get the 2027 signature range from the clerk: the target can't be set without it")
        elif sig and sig.get("under") and sig.get("per_day"):
            out.append(f"Collect {sig['per_day']} signatures a day to reach {sig['target']} with a day to spare"
                       + (f" ({sig['sprint']})" if sig.get("sprint") else ""))
        if sig and sig.get("over_max"):
            out.append(f"Stop collecting: you're over the district's maximum of {sig['max']}")
        if filing and not filing.get("passed") and filing["forms"]["filed"] < filing["forms"]["total"]:
            left = filing["forms"]["total"] - filing["forms"]["filed"]
            days = filing["days_left"]
            until = f"{days} day{'s' if days != 1 else ''} run{'' if days != 1 else 's'} out" if days else "5 PM today"
            out.append(f"File the remaining {left} form{'s' if left != 1 else ''} before {until}")
        if vol and vol.get("waiting"):
            w = vol["waiting"][0]
            out.append(f"Reply to {w['name']}, who offered to help {w['days']} days ago")
        if issues and issues.get("oldest"):
            o = issues["oldest"]
            more = issues["late"] - 1
            out.append(f"Call back {o['who']}: you said you'd follow up {o['days']} days ago"
                       + (f" ({more} more call-back{'s' if more != 1 else ''} late)" if more > 0 else ""))
        if filing and filing["clerk"]["answered"] < filing["clerk"]["total"]:
            out.append(f"Finish the clerk questions ({filing['clerk']['answered']} of {filing['clerk']['total']} answered)")
        # one move per topic: the mission's own move often already covers a gap below ("get the signature range")
        topics = (("range", r"\brange\b"), ("forms", r"\bforms?\b|\bfile\b"), ("collect", r"\bcollect|signatures a day"),
                  ("clerk", r"clerk questions"), ("reply", r"\breply\b|offered to help"), ("callback", r"\bcall back\b"))
        seen: list[str] = []
        taken: set[str] = set()
        for m in out:
            mine = {t for t, rx in topics if re.search(rx, m, re.I)}
            if m.lower() in (s.lower() for s in seen) or (mine and mine <= taken):
                continue
            seen.append(m)
            taken |= mine
        return seen[:3]

    def spoken(self) -> str:
        r = self.readout()
        parts = []
        f, s, v = r["filing"], r["signatures"], r["volunteers"]
        if f:
            parts.append(f"{f.get('left') or str(f['days_left']) + ' days to file'}; forms {f['forms']['filed']} of {f['forms']['total']}.")
        if s:
            goal = f" of {s['target']}" if s["target"] else " (no target until the clerk gives the range)"
            parts.append(f"Signatures: {s['collected']}{goal}.")
        if v:
            parts.append(f"{v['in']} volunteer{'s' if v['in'] != 1 else ''} in.")
        i = r.get("issues")
        if i and i["top"]:
            top = i["top"][0]
            parts.append(f"Top issue at the doors: {top['issue']}, raised {top['count']} time{'s' if top['count'] != 1 else ''}"
                         + (" and rising." if top["rising"] else "."))
        if r["moves"]:
            parts.append("Next: " + "; ".join(m[:1].lower() + m[1:] for m in r["moves"]) + ".")
        return " ".join(parts) or "Nothing on file for the campaign yet."


def register_warroom_tools(registry: Any, room: WarRoom) -> None:
    from ..skills.registry import Tool, obj_schema

    async def campaign_war_room(a: dict[str, Any], c: Any) -> Any:
        return room.readout()

    registry.register(Tool(
        "campaign_war_room", "The school board campaign on one readout: filing countdown and forms, signatures "
        "against the target and the pace needed, volunteers, campaign dates ahead and the next three moves; all "
        "from the user's records, never guessed.", obj_schema({}), campaign_war_room))
