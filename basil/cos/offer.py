"""Offer builder: Acme Coaching's offer as one editable page (who it's for, the packages, what's included,
the trial and the next step), drafted in code from the user's own data.

Where each part comes from:

* **Who it's for**: the goals of the people in the client CRM (grouped: strength, fat loss, sport, return
  from injury, general fitness) plus what the user has said himself about who he coaches (stated or confirmed
  memories that mention coaching). With no clients yet it says so and uses his words only.
* **The trial**: the real two-week funnel (``cos/trials.py``): day 3 check-in, day 10 conversation, and the
  joined-of-finished count once there is one.
* **What's included**: only what Basil actually runs for him today (session prep, the lift log, the gym glance,
  trial touchpoints, client check-ins on the CRM board).
* **Packages**: a starting structure (one, two or three sessions a week) the user edits. Prices stay blank until he
  types them: Basil never sets or suggests a price.

Each part carries ``source`` ("your data" or "starting point") so the page shows what's evidence and what's a
draft. The user's edits are kept as they are (``edited``) and a re-draft never overwrites an edited part. Export
writes ``coaching/offer.md`` in the workspace; nothing is sent or published anywhere.
"""
from __future__ import annotations

import json
import re
from typing import Any

from ..localpack import L

KEY = "offer.doc"
EXPORT_PATH = "coaching/offer.md"
SECTIONS = ("audience", "promise", "packages", "included", "trial", "next_step")
TITLES = {"audience": "Who it's for", "promise": "What changes for them", "packages": "Packages",
          "included": "What's included", "trial": "The two-week trial", "next_step": "How to start"}
GOAL_GROUPS = (
    ("strength", r"strong|strength|lift|squat|deadlift|bench|powerlift|muscle"),
    ("fat loss", r"fat|weight|lean|cut|lose|loss"),
    ("sport performance", r"sport|speed|athlet|season|agility|team"),
    ("coming back from injury", r"injur|rehab|pain|knee|back|shoulder|surgery|recover"),
    ("general fitness", r"fit|health|energy|cardio|conditioning|move|mobility"),
)
INCLUDED = [
    "Coached sessions in the home gym, each with a plan made from last time's numbers",
    "Every lift logged, so progress is measured, not guessed",
    "A check-in between sessions and a clear next step after each one",
]
PACKAGES = [
    {"name": "Foundations", "per_week": 1, "weeks": 8, "for": "learning the lifts and building the habit", "price": ""},
    {"name": "Build", "per_week": 2, "weeks": 12, "for": "steady strength and body-composition progress", "price": ""},
    {"name": "All in", "per_week": 3, "weeks": 12, "for": "a season, a test or a big goal with a date", "price": ""},
]


def _clean(text: Any, n: int = 600) -> str:
    return " ".join(str(text or "").split())[:n]


class OfferBuilder:
    def __init__(self, db: Any, clock: Any, crm: Any = None, trials: Any = None, memory: Any = None,
                 workspace: Any = None) -> None:
        self.db, self.clock, self.crm, self.trials, self.memory, self.workspace = db, clock, crm, trials, memory, workspace

    # ------------------------------------------------------------------ storage
    def load(self) -> dict[str, Any]:
        try:
            doc = json.loads(self.db.get_setting(KEY, "") or "{}")
        except ValueError:
            doc = {}
        return doc if isinstance(doc, dict) else {}

    def _save(self, doc: dict[str, Any]) -> dict[str, Any]:
        doc["updated"] = self.clock.now().isoformat(timespec="minutes")
        self.db.set_setting(KEY, json.dumps(doc))
        return doc

    # ------------------------------------------------------------------ evidence
    def _clients(self) -> list[dict[str, Any]]:
        if self.crm is None:
            return []
        try:
            return [c for c in self.crm.board().get("clients", []) if c.get("stage") != "lost"]
        except Exception:  # noqa: BLE001
            return []

    def _his_words(self) -> list[str]:
        """What the user said himself about coaching (stated or confirmed memories only; never a guess)."""
        if self.memory is None:
            return []
        try:
            rows = self.memory.list(status="active", limit=300)
        except Exception:  # noqa: BLE001
            return []
        out = []
        for m in rows:
            text = _clean(m.get("content"), 220)
            if str(m.get("status") or "active") != "active":  # a proposed guess never shapes his offer
                continue
            if re.search(L(r"coach|client|acme coaching|train(ing)? (people|clients|athletes)"), text, re.I):
                out.append(text)
        return out[:5]

    def evidence(self) -> dict[str, Any]:
        clients = self._clients()
        groups: dict[str, int] = {}
        for c in clients:
            goal = str(c.get("goal") or "")
            for name, rx in GOAL_GROUPS:
                if goal and re.search(rx, goal, re.I):
                    groups[name] = groups.get(name, 0) + 1
                    break
        funnel = None
        if self.trials is not None:
            try:
                s = self.trials.summary()
                funnel = {"open": len(s.get("open", [])), "closed": s.get("closed", 0), "joined": s.get("joined", 0)}
            except Exception:  # noqa: BLE001
                funnel = None
        stages = {}
        for c in clients:
            stages[c.get("stage", "lead")] = stages.get(c.get("stage", "lead"), 0) + 1
        return {"clients": len(clients), "stages": stages, "goals": dict(sorted(groups.items(), key=lambda kv: -kv[1])),
                "funnel": funnel, "his_words": self._his_words()}

    # ------------------------------------------------------------------ drafting
    def _drafts(self, ev: dict[str, Any]) -> dict[str, dict[str, Any]]:
        goals = list(ev["goals"])
        if goals:
            audience = (L("People in and around Springfield who want ") + ", ".join(goals[:3])
                        + f" (the goals of the {ev['clients']} people on your client board).")
            a_src = "your data"
        else:
            audience = "Who you coach, in your words: [the people you want to coach, e.g. veterans, youth athletes, YMCA members]."
            a_src = "starting point"
        if ev["his_words"]:
            audience += " You've said: " + " / ".join(f"\"{w}\"" for w in ev["his_words"][:2])
            a_src = "your data"
        top = goals[0] if goals else "their goal"
        promise = (f"In 12 weeks: measurable progress on {top}, a plan they understand, and lifts done right. "
                   "[Your one-sentence promise.]")
        f = ev["funnel"] or {}
        trial = ("14 days: two or three coached sessions, a check-in on day 3 and a conversation on day 10 about "
                 "whether to keep going and on which package.")
        t_src = "your data" if self.trials is not None else "starting point"
        if f.get("closed"):
            trial += f" So far {f['joined']} of {f['closed']} finished trials joined."
        return {
            "audience": {"text": audience, "source": a_src},
            "promise": {"text": promise, "source": "starting point"},
            "packages": {"items": [dict(p) for p in PACKAGES], "source": "starting point"},
            "included": {"items": list(INCLUDED), "source": "your data"},
            "trial": {"text": trial, "source": t_src},
            "next_step": {"text": "Book a free first session: [how people reach you: text, a form, or in person at the gym].",
                          "source": "starting point"},
        }

    def draft(self) -> dict[str, Any]:
        """(Re)draft every part the user hasn't edited; his edits stay exactly as he wrote them."""
        doc = self.load()
        ev = self.evidence()
        for key, part in self._drafts(ev).items():
            if not (doc.get(key) or {}).get("edited"):
                doc[key] = part
        doc["evidence"] = ev
        return self._save(doc)

    def page(self) -> dict[str, Any]:
        doc = self.load()
        if not doc:
            doc = self.draft()
        return {**doc, "gaps": self.gaps(doc), "titles": TITLES, "order": list(SECTIONS)}

    def gaps(self, doc: dict[str, Any]) -> list[str]:
        out = []
        unpriced = [p["name"] for p in (doc.get("packages") or {}).get("items", []) if not str(p.get("price", "")).strip()]
        if unpriced:
            out.append(f"Prices: {len(unpriced)} package{'s' if len(unpriced) != 1 else ''} without one (yours to set)")
        for key in SECTIONS:
            text = json.dumps(doc.get(key) or {})
            if re.search(r"\[[^\]]{3,}\]", text):
                out.append(f"{TITLES[key]}: a bracketed spot to fill")
        if not (doc.get("evidence") or {}).get("clients"):
            out.append("No clients on the board yet: Who it's for is your words until real goals arrive")
        return out

    # ------------------------------------------------------------------ editing
    def update(self, key: str, value: Any) -> dict[str, Any]:
        if key not in SECTIONS:
            raise ValueError("parts: " + ", ".join(SECTIONS))
        doc = self.load() or self.draft()
        if key in ("packages", "included"):
            if not isinstance(value, list) or not value:
                raise ValueError(f"{key} needs a list")
            if key == "packages":
                items = []
                for p in value[:6]:
                    if not isinstance(p, dict) or not _clean(p.get("name"), 40):
                        raise ValueError("each package needs a name")
                    items.append({"name": _clean(p.get("name"), 40), "per_week": max(1, min(int(p.get("per_week") or 1), 7)),
                                  "weeks": max(1, min(int(p.get("weeks") or 4), 52)), "for": _clean(p.get("for"), 160),
                                  "price": _clean(p.get("price"), 40)})
            else:
                items = [_clean(x, 200) for x in value[:10] if _clean(x, 200)]
            doc[key] = {"items": items, "source": "you", "edited": True}
        else:
            text = _clean(value, 1200)
            if not text:
                raise ValueError("say what it should be")
            doc[key] = {"text": text, "source": "you", "edited": True}
        return self._save(doc)

    def reset(self, key: str) -> dict[str, Any]:
        """Hand one part back to Basil: it's re-drafted from the data."""
        if key not in SECTIONS:
            raise ValueError("parts: " + ", ".join(SECTIONS))
        doc = self.load()
        doc.pop(key, None)
        self._save(doc)
        return self.draft()

    # ------------------------------------------------------------------ export
    def markdown(self, doc: dict[str, Any] | None = None) -> str:
        doc = doc or self.page()
        lines = [L("# Acme Coaching"), ""]
        for key in SECTIONS:
            part = doc.get(key) or {}
            lines += [f"## {TITLES[key]}", ""]
            if key == "packages":
                for p in part.get("items", []):
                    price = p.get("price") or "[price]"
                    lines.append(f"- **{p['name']}**: {p['per_week']}x a week for {p['weeks']} weeks, for "
                                 f"{p.get('for') or '[who it suits]'}. {price}")
            elif key == "included":
                lines += [f"- {x}" for x in part.get("items", [])]
            else:
                lines.append(part.get("text", ""))
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    def export(self) -> dict[str, Any]:
        if self.workspace is None:
            raise ValueError("no workspace")
        text = self.markdown()
        self.workspace.write(EXPORT_PATH, L("<!-- Acme Coaching offer, from Basil's offer builder; edit freely -->\n") + text)
        return {"path": EXPORT_PATH, "words": len(text.split())}


def register_offer_tools(registry: Any, offer: OfferBuilder) -> None:
    from ..skills.registry import Tool, obj_schema

    def person(c: Any) -> bool:
        from ..security import PERSON_SOURCES

        return getattr(c, "source", "") in PERSON_SOURCES

    async def coaching_offer(a: dict[str, Any], c: Any) -> Any:
        if a.get("redraft"):
            offer.draft()
        page = offer.page()
        return {k: page.get(k) for k in (*SECTIONS, "gaps", "evidence", "updated")}

    async def offer_update(a: dict[str, Any], c: Any) -> Any:
        if not person(c):
            raise PermissionError("only the user edits his offer")
        if a.get("export"):
            return offer.export()
        return offer.update(str(a.get("part", "")), a.get("value"))

    registry.register(Tool(
        "coaching_offer", L("Acme Coaching's offer page") + " (who it's for, packages, what's included, the trial, how to "
        "start), drafted from the user's client board, trial funnel and his own words; parts marked 'starting point' are "
        "drafts. Prices are only ever the user's: never suggest one. redraft=true refreshes the parts he hasn't edited.",
        obj_schema({"redraft": {"type": "boolean"}}), coaching_offer))
    registry.register(Tool(
        "offer_update", "Edit one part of the coaching offer in the user's words (part: audience, promise, packages, "
        "included, trial, next_step; packages/included take a list), or export=true to write coaching/offer.md "
        "to the workspace. Only on the user's explicit ask.",
        obj_schema({"part": {"type": "string", "enum": list(SECTIONS)}, "value": {},
                    "export": {"type": "boolean"}}), offer_update))
