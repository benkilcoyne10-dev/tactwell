"""Night shift: work the user queues during the day runs overnight on the local brain, for free, and is waiting in the
morning.

    "Basil, night shift: talking points for the December board meeting"   (a Draft factory kind)
    "Basil, night shift: summarize what I know about VBOC and MSBC"      (a written note)

Between 1 and 5 AM, while the local brain answers, each queued job runs in turn, local only: the night shift
never falls back to a paid Claude call. Results land in the workspace (``drafts/`` for a factory kind,
``night-shift/`` for a note). A job the local brain can't do tonight just waits for the next night, and says so.
In the morning Today carries one line: what finished and where it is. Nothing is sent anywhere.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any

from .draftfactory import KINDS, PROMPT as DRAFT_PROMPT, complete, kind_from, slugify

log = logging.getLogger(__name__)

KEY = "nightshift.jobs"
KEEP = 60
START_H, END_H = 1, 5
CHECK_S = 20 * 60
NOTE_PROMPT = """You are Basil, the user's assistant, working the night shift. Write what he asked for as a clean
Markdown note he can read over coffee: a title, short sections, the bottom line first. Use only what you know for
sure; anything you'd need to look up becomes a [check: …] marker. No financial or investment advice."""
QUEUE = re.compile(r"^\W*(?:hey\s+)?(?:basil\W+)?(?:on the )?night[- ]shift\s*[:,-]\s*(?P<task>.{4,})$", re.I)
READ = re.compile(r"\b(what did (the )?night shift (do|finish)|night shift (report|results|queue)|"
                  r"what'?s (on|in) the night shift)\b", re.I)


class NightShift:
    def __init__(self, db: Any, clock: Any, brain: Any, workspace: Any) -> None:
        self.db = db
        self.clock = clock
        self.brain = brain
        self.workspace = workspace
        self._task: asyncio.Task[Any] | None = None

    # ------------------------------------------------------------------ the queue
    def jobs(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(KEY, "[]") or "[]")
        except ValueError:
            return []
        return [j for j in data if isinstance(j, dict)] if isinstance(data, list) else []

    def _save(self, jobs: list[dict[str, Any]]) -> None:
        self.db.set_setting(KEY, json.dumps(jobs[-KEEP:]))

    def queue(self, task: str) -> dict[str, Any]:
        task = " ".join(str(task or "").split())[:600]
        if len(task) < 4:
            raise ValueError("say what to work on tonight")
        kind = "note"
        brief = task
        m = re.match(r"^(?P<what>[a-z' -]+?)\s+(?:for|about|on)\s+(?P<brief>.{3,})$", task, re.I)
        if m and kind_from(re.sub(r"^(?:an?|the|some|my)\s+", "", m.group("what"), flags=re.I)):
            kind = kind_from(re.sub(r"^(?:an?|the|some|my)\s+", "", m.group("what"), flags=re.I)) or "note"
            brief = m.group("brief")
        job = {"id": f"n{int(time.time() * 1000)}", "task": task, "kind": kind, "brief": brief, "status": "queued",
               "queued_at": self.clock.now().isoformat(timespec="minutes"), "path": None, "seen": False}
        self._save(self.jobs() + [job])
        return job

    def _keep(self, worked: list[dict[str, Any]]) -> None:
        """Save what the shift changed over a fresh read, so a job queued while it worked isn't dropped."""
        done = {(j.get("id"), j.get("task")): j for j in worked}  # two queued in one millisecond share an id
        self._save([done.get((j.get("id"), j.get("task")), j) for j in self.jobs()])

    # ------------------------------------------------------------------ the shift
    def on_shift(self) -> bool:
        return START_H <= self.clock.now().hour < END_H

    async def _local(self, system: str, user: str, max_tokens: int) -> str | None:
        local = getattr(self.brain, "local", None)
        if local is None or not await local.ready():
            return None
        return await local.complete(system, user, max_tokens)

    async def run(self, force: bool = False) -> dict[str, Any]:
        """Work the queue on the local brain. Off shift (unless forced) or with no local brain: nothing runs."""
        if not force and not self.on_shift():
            return {"ran": 0, "why": "off shift"}
        jobs = self.jobs()
        ran = 0
        for job in jobs:
            if job.get("status") != "queued":
                continue
            try:
                if job["kind"] in KINDS:
                    system = DRAFT_PROMPT.format(sections=", ".join(KINDS[job["kind"]]["sections"]))
                    text = await self._local(system, f"<kind>{KINDS[job['kind']]['title']}</kind>\n"
                                                     f"<brief>{job['brief']}</brief>", 1800)
                else:
                    text = await self._local(NOTE_PROMPT, f"<ask>{job['task']}</ask>", 1500)
            except Exception as exc:  # noqa: BLE001 - waits for tomorrow night
                log.warning("night shift job failed: %s", exc)
                text = None
            if not text:
                local = getattr(self.brain, "local", None)
                if local is None or not await local.ready():
                    job["note"] = "The local brain wasn't available, so it waits for the next night."
                    break  # no point trying the rest tonight
                job["note"] = "The local brain didn't finish this one, so it waits for another try."
                continue  # one job that keeps failing never holds up the ones behind it
            stamp = self.clock.now().date().isoformat()
            if job["kind"] in KINDS:
                body, _missing = complete(job["kind"], job["brief"], text)
                path = f"drafts/{stamp}-{KINDS[job['kind']]['slug']}-{slugify(job['brief'])}.md"
            else:
                body = text.strip() + "\n"
                path = f"night-shift/{stamp}-{slugify(job['task'])}.md"
            n = 2
            while self.workspace.path(path).exists():
                path = re.sub(r"(-\d+)?\.md$", f"-{n}.md", path)
                n += 1
            self.workspace.write(path, f"<!-- Night shift · local brain · $0.00 · asked: {job['task']} -->\n{body}")
            job.update(status="done", path=path, done_at=self.clock.now().isoformat(timespec="minutes"), note="")
            ran += 1
            self._keep(jobs)
        self._keep(jobs)
        return {"ran": ran, "left": sum(1 for j in jobs if j.get("status") == "queued")}

    # ------------------------------------------------------------------ the morning
    def heads_up(self) -> list[dict[str, Any]]:
        done = [j for j in self.jobs() if j.get("status") == "done" and not j.get("seen")]
        if not done or self.on_shift():
            return []
        first = done[0]
        more = f" and {len(done) - 1} more" if len(done) > 1 else ""
        text = f"Night shift finished \"{first['task'][:60]}\"{more}: {first['path']}"
        return [{"key": f"nightshift:{first['id']}:{len(done)}", "kind": "nightshift", "icon": "spark", "tone": "",
                 "text": text, "short": f"Night shift: {len(done)} done", "urgent": False, "rank": 6,
                 "say": f"Heads up: {text}."}]

    def mark_seen(self, paths: set[str] | None = None) -> None:
        jobs = self.jobs()
        for j in jobs:
            if j.get("status") == "done" and (paths is None or j.get("path") in paths):
                j["seen"] = True
        self._save(jobs)

    def answer(self, text: str, person: bool) -> str | None:
        t = str(text or "").strip().rstrip(".!?")
        m = QUEUE.match(t)
        if m and person:
            job = self.queue(m.group("task"))
            what = KINDS[job["kind"]]["title"].lower() if job["kind"] in KINDS else "a note"
            return (f"Queued for the night shift: {what} on \"{job['brief']}\". It runs on the local brain "
                    f"between 1 and 5 AM, free, and it'll be in the workspace in the morning.")
        if not READ.search(t):
            return None
        jobs = self.jobs()
        done = [j for j in jobs if j.get("status") == "done" and not j.get("seen")]
        waiting = [j for j in jobs if j.get("status") == "queued"]
        parts = []
        if done:
            more = f"; and {len(done) - 3} more, ask again to hear them" if len(done) > 3 else ""
            parts.append("Finished: " + "; ".join(f"\"{j['task'][:60]}\" in {j['path']}" for j in done[:3]) + more + ".")
            self.mark_seen({j["path"] for j in done[:3]})
        if waiting:
            why = next((j.get("note") for j in waiting if j.get("note")), "")
            parts.append(f"Waiting: {len(waiting)}." + (f" {why}" if why else ""))
        return " ".join(parts) or "Nothing on the night shift. Say \"night shift:\" and the job to queue one."

    # ------------------------------------------------------------------ the loop
    async def _loop(self) -> None:
        while True:
            try:
                await self.run()
            except Exception:  # noqa: BLE001
                log.exception("night shift round failed")
            await asyncio.sleep(CHECK_S)

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._loop(), name="nightshift")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None


def register_nightshift_tools(registry: Any, shift: NightShift) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    async def night_shift(a: dict[str, Any], c: Any) -> Any:
        if a.get("task"):
            if getattr(c, "source", "") not in PERSON_SOURCES:
                return {"error": "only the user queues night-shift work"}
            try:
                shift.queue(str(a["task"]))
            except ValueError as exc:
                return {"error": str(exc)}
        return {"jobs": shift.jobs()[-15:], "note": "Runs 1-5 AM on the local brain only (free); results go to "
                                                    "the workspace. Never a paid call."}

    registry.register(Tool(
        "night_shift", "the user's night-shift queue: work that runs overnight on the local brain for free (a draft "
        "factory kind like 'talking points for X', or any written note) and is in the workspace by morning. task "
        "queues one; without it, lists the queue and what finished.",
        obj_schema({"task": {"type": "string"}}), night_shift, category="info"))
