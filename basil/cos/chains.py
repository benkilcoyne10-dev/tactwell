"""Chains: steps where each one waits on the last, shown as one line ("License: ✓ JF letter → ● FR check → ○ DMV").

The first chain is the user's Franklin license: Jefferson's clearance letter → re-running Franklin's online
Reinstatement Eligibility Inquiry → the Springfield DMV visit. Steps that already exist on the Fresh Start plan
(``jf_clearance``, ``fr_license``) take their status from it, so marking one in either place moves both. The
in-between step keeps its own state.

What the current step is waiting on comes from data Basil already has, never a guess:
* an open "they owe you" loop that matches (the JF DVS reply loop Awaiting-reply files from Sent mail);
* new mail that looks like the thing arrived ("a DVS email came in Tuesday: '…'"), offered as a hint, never
  marked done on its own.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any

from ..localpack import L, own

STATE_KEY = "chains.state"

CHAINS: list[dict[str, Any]] = [
    {"key": "license", "title": L("Franklin license"), "steps": [
        {"key": L("jf_letter"), "title": L("Jefferson clearance letter"), "plan_key": L("jf_clearance"),
         "first_action": own("chains.dvs_call", "Call the state DVS office if the letter hasn't come."),
         "match": L(r"\bDVS\b|driver and vehicle services|clearance|reinstat|jefferson")},
        {"key": L("fr_check"), "title": L("Re-run Franklin's eligibility check"),
         "first_action": L("Run StateDOT's online Reinstatement Eligibility Inquiry; it should now say eligible."),
         "match": L(r"statedot|franklin dmv|eligib")},
        {"key": "dmv", "title": L("Springfield DMV visit"), "plan_key": L("fr_license"),
         "first_action": L("One envelope: the JF letter, your ID, a Maple Ave closing document."), "match": ""},
    ]},
]


class Chains:
    def __init__(self, db: Any, clock: Any, fresh: Any = None, loops: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.fresh = fresh
        self.loops = loops

    def _state(self) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(STATE_KEY, "{}") or "{}")
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}

    def _plan_status(self, plan_key: str) -> tuple[str, Any]:
        if self.fresh is None or not getattr(self.fresh, "available", False):
            return "", None
        for item in self.fresh.items():
            if item["key"] == plan_key:
                return item["status"], item.get("updated_at")
        return "", None

    def _save(self, chain: str, step: str, done: bool, at: Any = None) -> None:
        state = self._state()
        state[f"{chain}.{step}"] = {"done": bool(done), "at": at or time.time()}
        self.db.set_setting(STATE_KEY, json.dumps(state))

    def _done(self, chain: str, step: dict[str, Any]) -> tuple[bool, Any]:
        own = self._state().get(f"{chain}.{step['key']}") or {}
        if step.get("plan_key"):
            status, at = self._plan_status(step["plan_key"])
            if status:
                if bool(own.get("done")) != (status == "done"):  # kept, so a retired plan never undoes a step
                    self._save(chain, step["key"], status == "done", at)
                return status == "done", at
        return bool(own.get("done")), own.get("at")

    def _waiting_on(self, step: dict[str, Any]) -> list[str]:
        pat = step.get("match")
        if not pat:
            return []
        rx = re.compile(pat, re.I)
        out: list[str] = []
        if self.loops is not None:
            for loop in self.loops.list("open"):
                if loop.get("direction") == "owed_to_me" and rx.search(f"{loop.get('what', '')} {loop.get('who', '')}"):
                    since = time.strftime("%b %d", time.localtime(float(loop.get("created_at") or 0))).replace(" 0", " ")
                    out.append(f"{loop.get('who') or 'They'} owe{'s' if loop.get('who') else ''} you a reply since {since}")
        return out[:2]

    def _arrived(self, step: dict[str, Any], since: float) -> str:
        """The newest email since ``since`` that looks like this step's thing arrived, as a hint."""
        pat = step.get("match")
        if not pat:
            return ""
        try:
            rows = self.db.query("SELECT sender, subject, received, created_at FROM inbox_items WHERE created_at>=? "
                                 "ORDER BY created_at DESC LIMIT 40", (since,))
        except Exception:  # noqa: BLE001  (no inbox table yet)
            return ""
        rx = re.compile(pat, re.I)
        for r in rows:
            if rx.search(f"{r['sender']} {r['subject']}"):
                return f"Mail that may be it: \"{str(r['subject'])[:80]}\" from {str(r['sender']).split('<')[0].strip()}"
        return ""

    def view(self) -> list[dict[str, Any]]:
        out = []
        now = self.clock.now().timestamp()
        for chain in CHAINS:
            steps, current = [], None
            prev_done_at: float = now - 30 * 86400
            for step in chain["steps"]:
                done, at = self._done(chain["key"], step)
                status = "done" if done else ("current" if current is None else "waiting")
                row = {"key": step["key"], "title": step["title"], "status": status,
                       "first_action": step.get("first_action", ""), "plan_key": step.get("plan_key", "")}
                if status == "current":
                    current = row
                    row["waiting_on"] = self._waiting_on(step)
                    row["hint"] = self._arrived(step, prev_done_at)
                if done and at:
                    prev_done_at = float(at)
                steps.append(row)
            out.append({"key": chain["key"], "title": chain["title"], "steps": steps,
                        "done": all(s["status"] == "done" for s in steps),
                        "line": line(chain["title"], steps)})
        return out

    async def mark(self, chain_key: str, step_key: str, done: bool = True) -> dict[str, Any]:
        chain = next((c for c in CHAINS if c["key"] == chain_key), None)
        step = next((s for s in (chain or {}).get("steps", []) if s["key"] == step_key), None)
        if chain is None or step is None:
            raise KeyError(f"no step {step_key!r} in {chain_key!r}")
        if step.get("plan_key") and self._plan_status(step["plan_key"])[0]:
            await self.fresh.mark(step["plan_key"], "done" if done else "todo")
        self._save(chain_key, step_key, done)  # the chain's own record too, for when the plan is gone
        return next(c for c in self.view() if c["key"] == chain_key)


def line(title: str, steps: list[dict[str, Any]]) -> str:
    marks = {"done": "✓", "current": "●", "waiting": "○"}
    return f"{title}: " + " → ".join(f"{marks[s['status']]} {s['title']}" for s in steps)


def register_chain_tools(registry: Any, chains: Chains) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    async def chain_status(a: dict[str, Any], c: Any) -> Any:
        return {"chains": chains.view()}

    async def chain_step_done(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "") not in PERSON_SOURCES:
            return {"error": "chain steps are only marked from the user's own words"}
        return await chains.mark(a["chain"], a["step"], bool(a.get("done", True)))

    registry.register(Tool(
        "chain_status", L("Step-by-step chains where each step waits on the last (the user's Franklin license: JF clearance "
        "letter → FR eligibility check → DMV visit): which step he's on and what it's waiting on."),
        obj_schema({}), chain_status, category="tasks"))
    registry.register(Tool(
        "chain_step_done", L("Mark a chain step done when the user says it happened (e.g. chain 'license', step 'jf_letter' "
        "when the Jefferson letter arrived; steps: jf_letter, fr_check, dmv). done=false undoes it."),
        obj_schema({"chain": {"type": "string"}, "step": {"type": "string"}, "done": {"type": "boolean"}},
                   ["chain", "step"]), chain_step_done, category="tasks"))
