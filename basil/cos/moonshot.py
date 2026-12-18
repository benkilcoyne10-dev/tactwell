"""Moonshot intake: The user says a big goal in one sentence; Basil drafts the whole mission (a measurable outcome,
milestones, metrics, the first three moves, risks, and what it competes with for his time) and holds it as a draft
until the user says yes. Nothing becomes a mission without his yes.

One model call per draft (the local brain first when the background switch says so, else Claude), with a plain
code skeleton when no model is reachable, labelled as such so it never passes for a real plan. The model's JSON is
checked field by field: anything malformed is dropped, never guessed.
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import date
from typing import Any

from ..localpack import own

log = logging.getLogger(__name__)

KEY = "moonshot.drafts"
KEEP = 10
PURPOSE = "moonshot"

PROMPT = (
    "You turn one sentence from the user into a mission draft for his approval. The facts block "
    "lists the user's current missions; say which of them this one competes with for his time. Reply with JSON only: "
    '{"name": short name, "outcome": one measurable sentence, "target": number or null, "unit": what is counted, '
    '"deadline": "YYYY-MM-DD" or null, "milestones": [{"date": "YYYY-MM-DD" or null, "what": str}] (3-5), '
    '"metrics": [str] (1-3, things Basil can count), "first_moves": [str] (exactly 3, each doable this week), '
    '"risks": [str] (2-3), "competes_with": [mission names]}. No advice on investments or money. '
    "Never invent facts about the user; if the sentence has no date, deadline is null.")
PROMPT = own("moonshot.prompt", PROMPT)  # the private build: who the owner is

_ASK = re.compile(r"^(?:moonshot|new mission|start a mission|mission idea|big goal)\s*[:,-]?\s*(?P<goal>.{8,240})$",
                  re.I)


def goal_from(text: str) -> str | None:
    t = re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", (text or "").strip(), flags=re.I).rstrip(" .!")
    m = _ASK.match(t)
    return m.group("goal").strip() if m else None


def _strs(value: Any, n: int, size: int = 160) -> list[str]:
    if not isinstance(value, list):
        return []
    return [" ".join(str(v).split())[:size] for v in value if isinstance(v, (str, int, float)) and str(v).strip()][:n]


def _iso(value: Any) -> str | None:
    try:
        return date.fromisoformat(str(value)).isoformat() if value else None
    except ValueError:
        return None


def clean_draft(raw: dict[str, Any], goal: str) -> dict[str, Any]:
    """The model's draft, every field checked; a missing or malformed field is empty, never invented."""
    target = raw.get("target")
    try:
        target = float(target) if target is not None else None
        target = (int(target) if target.is_integer() else target) if target and target > 0 else None
    except (TypeError, ValueError):
        target = None
    stones = []
    for s in raw.get("milestones") or []:
        if isinstance(s, dict) and str(s.get("what") or "").strip():
            stones.append({"date": _iso(s.get("date")), "what": " ".join(str(s["what"]).split())[:160]})
    return {
        "name": " ".join(str(raw.get("name") or goal).split())[:80],
        "outcome": " ".join(str(raw.get("outcome") or goal).split())[:200],
        "target": target, "unit": " ".join(str(raw.get("unit") or "").split())[:40],
        "deadline": _iso(raw.get("deadline")),
        "milestones": stones[:5], "metrics": _strs(raw.get("metrics"), 3), "first_moves": _strs(raw.get("first_moves"), 3),
        "risks": _strs(raw.get("risks"), 3), "competes_with": _strs(raw.get("competes_with"), 4, 80),
    }


def skeleton(goal: str) -> dict[str, Any]:
    """No model reachable: the sentence as the outcome and empty plan fields, marked so it can't pass as a plan."""
    return {**clean_draft({}, goal), "first_moves": [], "note": "No model was reachable, so this is only the "
            "sentence as a mission; say the same moonshot again later for milestones, moves and risks."}


def _json_in(text: str) -> dict[str, Any] | None:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


class Moonshot:
    def __init__(self, db: Any, missions: Any, brain: Any = None, time_fn: Any = time.time) -> None:
        self.db = db
        self.missions = missions
        self.brain = brain
        self._time = time_fn

    # ------------------------------------------------------------------ drafts
    def drafts(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(KEY, "[]") or "[]")
        except ValueError:
            return []
        return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []

    def _save(self, drafts: list[dict[str, Any]]) -> None:
        self.db.set_setting(KEY, json.dumps(drafts[-KEEP:]))

    async def _model(self, goal: str) -> tuple[dict[str, Any] | None, float, str]:
        if self.brain is None:
            return None, 0.0, "none"
        from ..brain.jobs import job_model, record_job, try_local

        board = [{"name": m.get("name"), "outcome": m.get("outcome"), "state": m.get("state")}
                 for m in self.missions._load() if m.get("state") in ("active", "proposed")]
        user = f"<facts>{json.dumps({'today': self.missions._today().isoformat(), 'missions': board})}</facts>\n" \
               f"<goal>{goal[:240]}</goal>"
        local = await try_local(self.brain, PURPOSE, PROMPT, user, 700)
        if local and (parsed := _json_in(local)):
            return parsed, 0.0, "local"
        if not getattr(self.brain, "available", False):
            return None, 0.0, "none"
        from ..brain.replies import room, text_of

        model = job_model(self.brain, self.brain.settings.model)
        resp = await self.brain.client.messages.create(  # about 700 tokens of JSON, plus room to think first
            model=model, max_tokens=room(700), system=PROMPT, output_config={"effort": "low"},
            messages=[{"role": "user", "content": user}])
        cost = 0.0
        ledger = getattr(self.brain, "ledger", None)
        if ledger is not None:
            try:
                cost = float(ledger.record(getattr(resp, "model", None) or model, getattr(resp, "usage", None),
                                           PURPOSE) or 0.0)
            except Exception:  # noqa: BLE001
                log.debug("moonshot: ledger failed", exc_info=True)
        record_job(self.brain, PURPOSE, "claude", cost)
        return _json_in(text_of(resp, " ")), round(cost, 4), "claude"  # cut-off JSON doesn't parse: the skeleton stands

    async def draft(self, goal: str) -> dict[str, Any]:
        goal = " ".join(str(goal).split())[:240]
        if len(goal) < 8:
            raise ValueError("say the goal in a sentence")
        try:
            raw, cost, mind = await self._model(goal)
        except Exception:  # noqa: BLE001 - a failed call still gives the user his sentence back as a draft
            log.warning("moonshot draft failed", exc_info=True)
            raw, cost, mind = None, 0.0, "none"
        body = clean_draft(raw, goal) if raw else skeleton(goal)
        d = {"id": f"m{int(self._time() * 1000)}", "goal": goal, "at": self._time(), "mind": mind, "cost": cost, **body}
        self._save([x for x in self.drafts() if x.get("goal") != goal] + [d])
        return d

    def accept(self, draft_id: str, person: bool) -> dict[str, Any]:
        """The user's yes: the draft becomes an active mission (its plan kept on it); the draft is removed."""
        if not person:
            raise PermissionError("Only the user turns a draft into a mission.")
        drafts = self.drafts()
        d = next((x for x in drafts if x.get("id") == draft_id), None)
        if d is None:
            raise KeyError(draft_id)
        made = self.missions.add(d["name"], d["outcome"], target=d.get("target"), deadline=d.get("deadline"),
                                 why=f"Moonshot: {d['goal']}", unit=d.get("unit") or "")
        plan = {k: d.get(k) or [] for k in ("milestones", "metrics", "first_moves", "risks", "competes_with")}
        self.missions.set_plan(made["id"], plan)
        self._save([x for x in drafts if x.get("id") != draft_id])
        return {"mission": made, "plan": plan}

    def discard(self, draft_id: str) -> bool:
        drafts = self.drafts()
        kept = [x for x in drafts if x.get("id") != draft_id]
        self._save(kept)
        return len(kept) != len(drafts)


def spoken(d: dict[str, Any]) -> str:
    if d.get("note"):
        return f"Drafted \"{d['name']}\" as a mission, but {d['note'][0].lower()}{d['note'][1:]}"
    moves = "; ".join(d["first_moves"]) if d["first_moves"] else "none yet"
    by = f" by {date.fromisoformat(d['deadline']):%b} {date.fromisoformat(d['deadline']).day}" if d["deadline"] else ""
    vs = f" It competes with {', '.join(d['competes_with'])}." if d["competes_with"] else ""
    return (f"Draft mission: {d['name']}{by}. {d['outcome']} First three moves: {moves}.{vs} "
            "Say yes on the Missions page to take it on.")


def register_moonshot_tools(registry: Any, shot: Moonshot) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    async def draft(a: dict[str, Any], c: Any) -> Any:
        try:
            return await shot.draft(str(a.get("goal") or ""))
        except ValueError as exc:
            return {"error": str(exc)}

    async def accept(a: dict[str, Any], c: Any) -> Any:
        try:
            return shot.accept(str(a.get("id") or ""), getattr(c, "source", "") in PERSON_SOURCES)
        except (PermissionError, KeyError, ValueError) as exc:
            return {"error": str(exc) or "no such draft"}

    registry.register(Tool(
        "moonshot_draft",
        "The user states a big goal in one sentence: draft the whole mission (measurable outcome, milestones, metrics, "
        "first three moves, risks, what it competes with) and hold it for his yes. Nothing is created yet.",
        obj_schema({"goal": {"type": "string"}}, ["goal"]), draft, category="cos"))
    registry.register(Tool(
        "moonshot_accept",
        "The user said yes to a moonshot draft: make it an active mission. Only on the user's own explicit yes.",
        obj_schema({"id": {"type": "string"}}, ["id"]), accept, category="cos", skill_callable=False))
