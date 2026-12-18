"""Network-first launch list for Acme Coaching: the people the user already knows who might want coaching, each
with how he knows them and why they fit, and a short personal note Basil drafts for him to send himself.

* The names come from the user ("add Jake from the team, he wants to put on size"). Basil never guesses people
  into the list from mail or contacts.
* Drafts are drafts: Basil never sends, posts or messages anyone. The user copies the note and sends it his way,
  then marks it sent; replies and "not now" are tracked so nobody gets asked twice.
* The note is personal and specific (how they know each other, the reason they fit, one low-pressure ask),
  written in the user's plain voice, with no hype, discounts or invented facts.
* The niche is the user's call: stored as one line when he gives it, and left out of the notes until he does.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from ..localpack import L, own

log = logging.getLogger(__name__)
KEY = "launch.list"
NICHE_KEY = "launch.niche"
STATUSES = ("to_draft", "drafted", "sent", "replied", "not_now")
HYPE = re.compile(r"\b(limited time|act now|discount|% off|game[- ]changer|transform your life|don't miss|"
                  r"spots? (?:are )?filling|guarantee[ds]?)\b", re.I)

SYSTEM = (
    "Draft a short personal text message from the user to someone he already knows, about his new coaching "
    "business, Acme Coaching (online coaching plus in-person sessions in his home gym). Use only the facts "
    "given: how they know each other and why this person might want coaching. 3 to 5 sentences, plain and "
    "warm, dry not salesy, first person as the user. Open with something real from how they know each other, say what "
    "he's starting in one sentence, connect it to their goal, and end with one low-pressure ask (a quick call "
    "or a free first session). No hype, no discounts, no emojis, no invented details, no sign-off name.")
SYSTEM = own("launchlist.system", SYSTEM)  # the private build: the owner's own business


class LaunchList:
    def __init__(self, db: Any, clock: Any, brain: Any = None, model: str = "") -> None:
        self.db = db
        self.clock = clock
        self.brain = brain
        self.model = model

    # ------------------------------------------------------------------ store
    def _rows(self) -> list[dict[str, Any]]:
        try:
            rows = json.loads(self.db.get_setting(KEY, "[]") or "[]")
            return rows if isinstance(rows, list) else []
        except json.JSONDecodeError:
            return []

    def _write(self, rows: list[dict[str, Any]]) -> None:
        self.db.set_setting(KEY, json.dumps(rows[-200:]))

    def niche(self) -> str:
        return self.db.get_setting(NICHE_KEY, "") or ""

    def set_niche(self, text: str) -> str:
        text = " ".join(str(text or "").split())[:160]
        self.db.set_setting(NICHE_KEY, text)
        return text

    def list(self) -> dict[str, Any]:
        rows = self._rows()
        counts = {s: sum(1 for r in rows if r["status"] == s) for s in STATUSES}
        order = {s: i for i, s in enumerate(("drafted", "to_draft", "replied", "sent", "not_now"))}
        return {"people": sorted(rows, key=lambda r: (order.get(r["status"], 9), r["added"])),
                "counts": counts, "niche": self.niche()}

    def matches(self, name: str) -> list[dict[str, Any]]:
        """The row with exactly this name, else every row whose name has all these whole words ("Al" isn't Sal)."""
        n = " ".join(str(name or "").split()).lower()
        rows = self._rows()
        words = set(re.findall(r"[\w'-]+", n))
        return ([r for r in rows if r["name"].lower() == n]
                or [r for r in rows if words and words <= set(re.findall(r"[\w'-]+", r["name"].lower()))])

    def find(self, name: str) -> dict[str, Any] | None:
        """One person, or None when nobody or more than one fits."""
        found = self.matches(name)
        return found[0] if len(found) == 1 else None

    def add(self, name: str, how: str = "", why: str = "") -> dict[str, Any]:
        name = " ".join(str(name or "").split())[:60]
        if len(name) < 2:
            raise ValueError("who should go on the list?")
        rows = self._rows()
        if any(r["name"].lower() == name.lower() for r in rows):
            raise ValueError(f"{name} is already on the list")
        row = {"id": max((int(r["id"]) for r in rows), default=0) + 1, "name": name,
               "how": " ".join(str(how or "").split())[:160], "why": " ".join(str(why or "").split())[:200],
               "status": "to_draft", "draft": "", "added": self.clock.now().isoformat(timespec="minutes"),
               "sent": ""}
        self._write(rows + [row])
        return row

    def update(self, pid: int, **fields: Any) -> dict[str, Any]:
        rows = self._rows()
        row = next((r for r in rows if int(r["id"]) == int(pid)), None)
        if row is None:
            raise KeyError(pid)
        if "status" in fields:
            status = str(fields["status"])
            if status not in STATUSES:
                raise ValueError(f"status is one of {', '.join(STATUSES)}")
            row["status"] = status
            if status == "sent":
                row["sent"] = self.clock.now().date().isoformat()
        for k in ("how", "why", "draft"):
            if k in fields and fields[k] is not None:
                row[k] = " ".join(str(fields[k]).split()) if k != "draft" else str(fields[k]).strip()[:1200]
                if k == "draft" and row["status"] == "to_draft" and row[k]:
                    row["status"] = "drafted"
        self._write(rows)
        return row

    def remove(self, pid: int) -> bool:
        rows = self._rows()
        keep = [r for r in rows if int(r["id"]) != int(pid)]
        self._write(keep)
        return len(keep) < len(rows)

    # ------------------------------------------------------------------ drafting
    async def draft(self, pid: int) -> dict[str, Any]:
        row = next((r for r in self._rows() if int(r["id"]) == int(pid)), None)
        if row is None:
            raise KeyError(pid)
        if self.brain is None or not getattr(self.brain, "available", False):
            raise RuntimeError("Drafting needs the Anthropic API key")
        if not (row["how"] or row["why"]):
            raise ValueError(f"say how you know {row['name']} or why they fit first, so the note is personal")
        facts = [f"To: {row['name']}"]
        if row["how"]:
            facts.append(f"How the user knows them: {row['how']}")
        if row["why"]:
            facts.append(f"Why they might want coaching: {row['why']}")
        if self.niche():
            facts.append(f"Who the user coaches: {self.niche()}")
        from ..brain.replies import cut_off, room

        kwargs: dict[str, Any] = {
            "model": self.model or getattr(getattr(self.brain, "settings", None), "model", "") or "claude-opus-5-5",
            # a short personal note (1,000 tokens is generous), plus room for the model to think first
            "max_tokens": room(1000), "system": SYSTEM, "messages": [{"role": "user", "content": "\n".join(facts)}],
            "output_config": {"effort": "low"},
        }
        async with self.brain.client.beta.messages.stream(**kwargs) as stream:
            message = await stream.get_final_message()
        ledger = getattr(self.brain, "ledger", None)
        if ledger is not None:
            try:
                ledger.record(kwargs["model"], message.get("usage") if isinstance(message, dict)
                              else getattr(message, "usage", None), "launchlist")
            except Exception:  # noqa: BLE001
                log.debug("usage ledger record failed", exc_info=True)
        content = message.get("content") if isinstance(message, dict) else getattr(message, "content", [])
        text = "".join((b.get("text") if isinstance(b, dict) else getattr(b, "text", "")) or ""
                       for b in content or []
                       if (b.get("type") if isinstance(b, dict) else getattr(b, "type", "")) == "text").strip()
        if not text:
            raise RuntimeError("That draft came back empty. Try again")
        if cut_off(message):  # half a note is never saved as the draft
            raise RuntimeError("That draft came back cut off. Try again")
        if HYPE.search(text):
            raise RuntimeError("That draft came back salesy. Try again")
        return self.update(pid, draft=text)


def register_launch_tools(registry: Any, launch: LaunchList) -> None:
    from ..skills.registry import Tool, obj_schema

    async def run(a: dict[str, Any], c: Any) -> Any:
        action = str(a.get("action") or "list")
        name = str(a.get("name") or "")
        if action == "list":
            out = launch.list()
            return {**out, "note": "The user's launch list. Drafts are his to send; Basil never contacts anyone."}
        if action == "niche":
            return {"niche": launch.set_niche(str(a.get("niche") or ""))}
        if action == "add":
            return {"added": launch.add(name, str(a.get("how") or ""), str(a.get("why") or "")),
                    "note": "Confirm in a few words. Offer to draft a note if how/why were given."}
        found = launch.matches(name)
        if len(found) > 1:
            return {"error": f"which one: {', '.join(r['name'] for r in found)}? Ask the user, then use the full name."}
        row = found[0] if found else None
        if row is None:
            return {"error": f"{name or 'that person'} isn't on the launch list"}
        if action == "draft":
            out = await launch.draft(int(row["id"]))
            return {"draft": out["draft"], "note": "Show the draft. The user sends it himself; never send it."}
        if action in ("sent", "replied", "not_now"):
            return {"updated": launch.update(int(row["id"]), status=action)}
        if action == "remove":
            return {"removed": launch.remove(int(row["id"]))}
        return {"error": "unknown action"}

    registry.register(Tool(
        "launch_list",
        L("Acme Coaching's network-first launch list:") + " people the user already knows who might want coaching. "
        "Actions: list, add (name + how he knows them + why they fit), draft (a personal note for the user to send "
        "himself), sent / replied / not_now (track it), remove, niche (set who he coaches, one line). Basil never "
        "sends anything. Use for 'put Jake on my launch list', 'draft something for Jake', 'who's left to reach?'.",
        obj_schema({"action": {"type": "string", "enum": ["list", "add", "draft", "sent", "replied", "not_now",
                                                           "remove", "niche"]},
                    "name": {"type": "string"}, "how": {"type": "string"}, "why": {"type": "string"},
                    "niche": {"type": "string"}}, ["action"]),
        run, category="cos", timeout_s=60))
