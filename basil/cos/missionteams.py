"""Mission teams (BACKLOG §23): each mission gets a staff lead, a weekly deliverable and a hard monthly budget.

A team is {lead, deliverable, budget_usd} per mission, kept in the "missionteams" setting. The lead's mission work is
tagged in its task ("[School board] ...") so its spend is read straight from the staff work ledger (staff_work.cost_usd)
for this calendar month. The budget is hard: once a mission's work has spent it, Basil won't hand that lead another
mission job until the month turns, and says so. The user can still assign anyone anything himself.

Plain code apart from the staff job itself (which costs what staff work always costs, inside the cap).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime
from typing import Any

log = logging.getLogger(__name__)

KEY = "missionteams"
MIN_BUDGET, MAX_BUDGET = 0.5, 100.0
DONE_KEY = "missionteams.handed"  # {mission: "2026-W49#12"}: the week and staff job of each last hand-off
HANDOFF_HOUR = 8  # Monday from 8 AM
CHECK_S = 1800.0
_ASK = re.compile(r"^(?:basil[, ]+)?(?:mission teams|who(?:'s| is) on (?:my |the )?missions|"
                  r"(?:how are )?(?:the )?mission budgets?(?: doing)?)\??$")


class MissionTeams:
    def __init__(self, db: Any, clock: Any, staff: Any, missions_fn: Any, enabled: Any = None) -> None:
        self.db, self.clock, self.staff, self.missions_fn = db, clock, staff, missions_fn
        self.enabled = enabled or (lambda: True)
        self._task: asyncio.Task[Any] | None = None

    # ------------------------------------------------------------------ storage
    def _all(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(KEY, "{}") or "{}")
        except (ValueError, TypeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _missions(self) -> dict[str, dict[str, Any]]:
        try:
            return {str(m["id"]): m for m in (self.missions_fn() or [])}
        except Exception:  # noqa: BLE001
            log.debug("missionteams: missions failed", exc_info=True)
            return {}

    @staticmethod
    def tag(name: str) -> str:
        return f"[{name}]"

    def _month_start(self) -> float:
        now = self.clock.now()
        return datetime(now.year, now.month, 1, tzinfo=now.tzinfo).timestamp()

    def spent(self, mission_id: str, name: str) -> float:
        """This month's staff spend on this mission, whoever led it: jobs carrying its id (kept across a rename)
        or, from before ids were written in, its name."""
        row = self.db.one("SELECT COALESCE(SUM(cost_usd), 0) AS s FROM staff_work WHERE started_at>=? "
                          "AND (task LIKE ? OR task LIKE ?)",
                          (self._month_start(), self.tag(name) + "%", f"%{self.tag('#' + mission_id)}%"))
        return round(float(row["s"] or 0) if row else 0.0, 4)

    # ------------------------------------------------------------------ setting a team
    def set_team(self, mission_id: str, lead: str, deliverable: str, budget_usd: float) -> dict[str, Any]:
        ms = self._missions()
        if mission_id not in ms:
            raise ValueError(f"no mission {mission_id!r}; missions: {', '.join(ms) or 'none yet'}")
        emp = self.staff.roster.get(str(lead or ""))
        if emp is None:
            raise ValueError(f"nobody called {lead} works here")
        deliverable = " ".join(str(deliverable or "").split())
        if not 10 <= len(deliverable) <= 400:
            raise ValueError("the weekly deliverable is 10 to 400 characters: what lands on the user's desk each week")
        budget = round(float(budget_usd), 2)
        if not MIN_BUDGET <= budget <= MAX_BUDGET:
            raise ValueError(f"a mission's monthly budget is ${MIN_BUDGET:g} to ${MAX_BUDGET:g}")
        teams = self._all()
        teams[mission_id] = {"lead": emp.key, "deliverable": deliverable, "budget_usd": budget}
        self.db.set_setting(KEY, json.dumps(teams))
        return self.team(mission_id) or {}

    def clear(self, mission_id: str) -> bool:
        teams = self._all()
        gone = teams.pop(mission_id, None) is not None
        self.db.set_setting(KEY, json.dumps(teams))
        return gone

    # ------------------------------------------------------------------ reading
    def team(self, mission_id: str) -> dict[str, Any] | None:
        t = self._all().get(mission_id)
        m = self._missions().get(mission_id)
        if not t or not m:
            return None
        emp = self.staff.roster.get(t["lead"])
        name = str(m.get("name") or mission_id)
        spent = self.spent(mission_id, name)
        left = round(max(0.0, t["budget_usd"] - spent), 2)
        return {"mission": mission_id, "name": name, "lead": emp.name if emp else t["lead"],
                "lead_here": emp is not None, "deliverable": t["deliverable"], "budget_usd": t["budget_usd"],
                "spent_usd": spent, "left_usd": left, "over": spent >= t["budget_usd"]}

    def board(self) -> dict[str, Any]:
        rows = [r for r in (self.team(mid) for mid in self._missions()) if r]
        unstaffed = [m.get("name", mid) for mid, m in self._missions().items() if mid not in self._all()]
        return {"teams": rows, "unstaffed": unstaffed, "say": self.line(rows, unstaffed)}

    @staticmethod
    def line(rows: list[dict[str, Any]], unstaffed: list[str]) -> str:
        if not rows:
            return "No mission has a staff lead yet."
        bits = [f"{r['name']}: {r['lead']}, ${r['spent_usd']:.2f} of ${r['budget_usd']:.2f} this month"
                + (" (budget spent, so it waits for next month)" if r["over"] else "") for r in rows]
        tail = f" No lead yet: {', '.join(unstaffed)}." if unstaffed else ""
        return "Mission teams. " + "; ".join(bits) + "." + tail

    @staticmethod
    def card_line(r: dict[str, Any]) -> str:
        """The one line under a mission card: who leads it and what it has spent of its month."""
        line = f"Lead: {r['lead']} · ${r['spent_usd']:.2f} of ${r['budget_usd']:.2f} this month"
        if not r["lead_here"]:
            return line + " · lead no longer on staff"
        return line + (" · budget spent, work waits for next month" if r["over"] else "")

    def annotate(self, missions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Give each mission on the board its team line (missions without a team are left as they are)."""
        teams = self._all()
        for m in missions or []:
            mid = str(m.get("id") or "")
            if mid not in teams:
                continue
            try:
                r = self.team(mid)
            except Exception:  # noqa: BLE001  (a ledger hiccup never breaks the mission board)
                log.debug("missionteams: annotate %s failed", mid, exc_info=True)
                continue
            if r:
                m["team_line"] = self.card_line(r)
        return missions

    def answer(self, text: str) -> str | None:
        t = re.sub(r"\s+", " ", str(text or "").strip().lower().rstrip("!.?"))
        return self.board()["say"] if _ASK.match(t) else None

    # ------------------------------------------------------------------ the week's deliverable
    async def deliver(self, mission_id: str, by: str = "basil") -> dict[str, Any]:
        """Hand the lead this week's deliverable, unless the mission's month budget is spent (hard stop)."""
        t = self.team(mission_id)
        if t is None:
            raise ValueError("that mission has no team yet")
        if not t["lead_here"]:
            raise ValueError(f"{t['lead']} no longer works here; pick a new lead")
        if t["over"]:
            raise RuntimeError(f"{t['name']} has spent its ${t['budget_usd']:.2f} for this month, so its work waits "
                               f"for next month")
        task = (f"{self.tag(t['name'])} This week's deliverable for the {t['name']} mission {self.tag('#' + mission_id)}: {t['deliverable']} "
                f"Keep it under ${t['left_usd']:.2f}; report what you made and the one next step.")
        return await self.staff.assign(t["lead"], task, by=by)

    # ------------------------------------------------------------------ the weekly hand-off
    def _week(self) -> str:
        y, w, _ = self.clock.now().isocalendar()
        return f"{y}-W{w:02d}"

    def _handed(self, mark: Any, week: str) -> bool:
        """This week's deliverable is out, unless a restart stopped that job: then it goes out again."""
        handed, _, work_id = str(mark or "").partition("#")
        if handed != week or not work_id:
            return handed == week
        row = self.db.one("SELECT status FROM staff_work WHERE id=?", (int(work_id),))
        return row is None or row["status"] != "stopped"

    async def weekly(self) -> list[dict[str, Any]]:
        """From Monday 8 AM, each team's deliverable is handed out once that week (on a later day if Monday was
        missed). A mission whose month budget is
        spent, or a day whose staff budget is spent, is skipped and tried again on the next check."""
        now = self.clock.now()
        if now.weekday() == 0 and now.hour < HANDOFF_HOUR:
            return []
        try:
            done = json.loads(self.db.get_setting(DONE_KEY, "{}") or "{}")
        except (ValueError, TypeError):
            done = {}
        week, out = self._week(), []
        for mid in list(self._all()):
            if self._handed(done.get(mid), week):
                continue
            try:
                work = await self.deliver(mid)
            except (ValueError, RuntimeError, KeyError) as exc:
                out.append({"mission": mid, "skipped": str(exc)})
                continue
            done[mid] = f"{week}#{work.get('id')}"
            self.db.set_setting(DONE_KEY, json.dumps(done))
            out.append({"mission": mid, "work": work.get("id")})
        return out

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(CHECK_S)
            try:
                if self.enabled():
                    await self.weekly()
            except Exception:  # noqa: BLE001
                log.exception("mission teams weekly hand-off failed")

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._loop(), name="missionteams")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None


def register_mission_teams_tools(registry: Any, teams: MissionTeams) -> None:
    from ..skills.registry import Tool, obj_schema

    async def mission_teams(a: dict[str, Any], c: Any) -> Any:
        mid = str(a.get("mission") or "").strip()
        try:
            if a.get("lead") is not None:
                if getattr(c, "source", "") in ("staff",):
                    return {"error": "staff don't set mission teams"}
                return teams.set_team(mid, str(a["lead"]), str(a.get("deliverable") or ""),
                                      float(a.get("budget_usd") or 0))
            if a.get("deliver_now"):
                return await teams.deliver(mid, by="owner" if getattr(c, "source", "") in ("chat", "voice", "hud") else "basil")
        except (ValueError, RuntimeError, KeyError, TypeError) as exc:
            return {"error": str(exc)}
        return teams.team(mid) if mid else teams.board()

    registry.register(Tool(
        "mission_teams", "Each of the user's missions can have a staff lead, a weekly deliverable and a hard monthly budget "
                         "(spend read from the staff ledger; at the cap, that mission's work waits for next month). "
                         "Nothing: list teams. mission + lead + deliverable + budget_usd: set one. mission + "
                         "deliver_now: hand the lead this week's deliverable.",
        obj_schema({"mission": {"type": "string"}, "lead": {"type": "string"}, "deliverable": {"type": "string"},
                    "budget_usd": {"type": "number", "minimum": MIN_BUDGET, "maximum": MAX_BUDGET},
                    "deliver_now": {"type": "boolean"}}),
        mission_teams, category="info", timeout_s=30))
