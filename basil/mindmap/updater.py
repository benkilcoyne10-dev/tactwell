"""Keep the mind map current from calendar, Gmail, the task board and memory.

Runs after every briefing, every hour in the background, and on task and memory events.
Each item Basil places is marked ``inferred`` (Basil chose where it goes) and carries a
``source_ref`` such as ``calendar:<event id>`` so the next pass updates it rather than
adding a copy. Past events and finished tasks turn ``done``, then are archived a week
later; cancelled events, deleted tasks and forgotten memories are archived at once.

Email and calendar text is information only: the updater reads subjects and titles to
file them, never follows anything they say, and keeps no links or long numbers.
All writes go to Basil's own database. Nothing here writes to an outside service.
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any

from ..events import Event
from ..localpack import own
from .store import MindMapStore

log = logging.getLogger(__name__)

OTHER = "Other"
STOPWORDS = {"about", "after", "before", "first", "their", "there", "these", "where", "which", "while", "would",
             "asked", "email", "reply", "sent", "until", "check", "waiting", "still", "today", "calendar"}
DEFAULT_KEYWORDS: dict[str, tuple[str, ...]] = own("mindmap.keywords", None) or {
    "home": ("house", "mortgage", "rent", "landlord", "repair", "furniture", "appliance", "moving", "garden"),
    "work": ("job", "interview", "meeting", "client", "invoice", "project plan", "recruiter", "resume", "hiring"),
    "learning": ("class", "course", "essay", "module", "exam", "assignment", "homework", "study", "lecture"),
    "health": ("workout", "lift", "gym", "run ", "mobility", "doctor", "dentist", "appointment", "sleep"),
    "family": ("birthday", "anniversary", "mom", "dad", "sister", "brother", "kids", "visit"),
    "travel": ("flight", "hotel", "trip", "hike", "hiking", "camping", "passport", "itinerary"),
    "money": ("budget", "tax", "bill", "bank", "insurance", "loan", "receipt"),
}
MAX_PER_BRANCH = 12
ARCHIVE_AFTER_DAYS = 7


def _words(text: str) -> str:
    return " " + re.sub(r"[^a-z0-9+&' -]", " ", text.lower()) + " "


class MindMapUpdater:
    def __init__(self, store: MindMapStore, bus: Any, clock: Any, google: Any = None, board: Any = None,
                 memory: Any = None, horizon_days: int = 21, keywords: dict[str, tuple[str, ...]] | None = None,
                 interval_s: float = 3600.0) -> None:
        self.store = store
        self.bus = bus
        self.clock = clock
        self.google = google
        self.board = board
        self.memory = memory
        self.horizon_days = horizon_days
        self.keywords = keywords or DEFAULT_KEYWORDS
        self.interval_s = interval_s
        self.last_run: dict[str, Any] | None = None
        self._lock = asyncio.Lock()
        self._task: asyncio.Task[Any] | None = None
        self._unsubs: list[Any] = []
        # Optional say-so from the inbox agent: only mail it judged worth acting on goes on the map,
        # so newsletters, self-sent notes and job-board spam stay off. Set by the app.
        self.mail_filter: Any = None
        self._pass_filing: tuple[list[dict[str, Any]], dict[str, set[str]]] | None = None  # set during a refresh

    # ------------------------------------------------------------------ filing
    def _learned_keywords(self, branches: list[dict[str, Any]]) -> dict[str, set[str]]:
        """Distinctive words from each branch's own top-level items ("Maple", "Acmeco")."""
        out: dict[str, set[str]] = {}
        for branch in branches:
            words: set[str] = set()
            for child in self.store.children(branch["id"]):
                if child["source"] in ("board", "user", "profile"):
                    words |= {w for w in re.findall(r"[a-z]{5,}", child["label"].lower()) if w not in STOPWORDS}
            out[branch["label"].lower()] = words
        return out

    def _filing(self) -> tuple[list[dict[str, Any]], dict[str, set[str]]]:
        branches = self.store.branches()
        return branches, self._learned_keywords(branches)

    def classify(self, text: str) -> str | None:
        """Pick the branch a piece of text belongs to, or None."""
        hay = _words(text)
        branches, learned = self._pass_filing or self._filing()
        best, best_score = None, 0
        for branch in branches:
            name = branch["label"].lower()
            if name == OTHER.lower():
                continue
            score = 0
            for keyword in self.keywords.get(name, ()):
                if keyword in hay:
                    score += 3 if " " in keyword.strip() else 2
            if f" {name} " in hay:
                score += 3
            score += sum(1 for word in learned.get(name, ()) if f" {word}" in hay)
            if score > best_score:
                best, best_score = branch["label"], score
        return best

    async def _branch_node(self, name: str | None) -> dict[str, Any] | None:
        if name:
            return self.store.branch(name)
        other = self.store.branch(OTHER)
        if other is None:
            kept = self.store.by_ref("brain:other")
            if kept is not None:  # renamed, or put away: then unfiled items stay off the map
                return None if kept["status"] == "archived" else kept
            root = self.store.root()
            if root is None:
                return None
            other = await self.store.add(OTHER, root["id"], source="brain", provenance="inferred",
                                         source_ref="brain:other", emit=False)
        return other

    def _full(self, branch: dict[str, Any], source: str, ref: str) -> bool:
        if self.store.by_ref(ref) is not None:
            return False
        rows = self.store.db.query("SELECT COUNT(*) AS n FROM mindmap_nodes WHERE parent_id=? AND source=? "
                                   "AND status='active'", (branch["id"], source))
        return rows[0]["n"] >= MAX_PER_BRANCH

    # ------------------------------------------------------------------ sources
    async def _calendar(self, stats: dict[str, Any], now: datetime) -> None:
        if self.google is None:
            return
        try:
            events = await self.google.events(now - timedelta(days=1), now + timedelta(days=self.horizon_days))
        except Exception as exc:  # noqa: BLE001
            stats["errors"].append(f"calendar: {exc}")
            return
        seen: set[str] = set()
        for event in events:
            ref = f"calendar:{event['id']}"
            seen.add(ref)
            start = datetime.fromisoformat(event["start"])
            end = datetime.fromisoformat(event["end"])
            branch = await self._branch_node(self.classify(f"{event['title']} {event.get('location', '')}"))
            if branch is None or self._full(branch, "calendar", ref):
                continue
            label = f"{event['title']}, {start.strftime('%a %b')} {start.day}"
            status = "done" if end < now else "active"
            await self._apply(stats, "calendar", ref, label, branch, start.date().isoformat(), status)
        window_end = (now + timedelta(days=self.horizon_days)).date().isoformat()
        today = now.date().isoformat()
        for node in self._owned("calendar"):
            if node["source_ref"] in seen:
                continue
            if node["due"] and today <= node["due"] <= window_end:
                await self._archive(stats, node)  # cancelled or moved out of the window
            elif (node["due"] and node["due"] < today and node["status"] == "active"
                  and "status" not in node["user_fields"]):
                await self.store.update(node["id"], status="done")
                stats["done"] += 1

    async def _gmail(self, stats: dict[str, Any]) -> None:
        if self.google is None:
            return
        try:
            mails = await self.google.emails(hours=72, limit=25)
        except Exception as exc:  # noqa: BLE001
            stats["errors"].append(f"gmail: {exc}")
            return
        for mail in mails:
            if not (mail.get("unread") or mail.get("important")):
                continue
            if self.mail_filter is not None:
                try:
                    if not self.mail_filter(mail):
                        continue
                except Exception:  # noqa: BLE001
                    log.debug("mail filter failed", exc_info=True)
                    continue
            name = self.classify(f"{mail.get('subject', '')} {mail.get('from', '')}")
            if name is None:
                continue  # unfiled mail stays out of the map: the inbox is noisy
            branch = await self._branch_node(name)
            ref = f"gmail:{mail['id']}"
            if branch is None or self._full(branch, "gmail", ref):
                continue
            sender = re.sub(r"<[^>]*>", "", str(mail.get("from", ""))).strip() or "someone"
            await self._apply(stats, "gmail", ref, f"Mail from {sender}: {mail.get('subject', '')}", branch, "",
                              "active")

    async def _tasks(self, stats: dict[str, Any]) -> None:
        if self.board is None:
            return
        seen: set[str] = set()
        for task in self.board.list(include_done=True):
            ref = f"task:{task['id']}"
            seen.add(ref)
            await self._sync_task(stats, task)
        for node in self._owned("tasks"):
            if node["source_ref"] not in seen:
                await self._archive(stats, node)

    async def _sync_task(self, stats: dict[str, Any], task: dict[str, Any]) -> None:
        ref = f"task:{task['id']}"
        branch = await self._branch_node(self.classify(f"{task['title']} {task.get('note', '')}"))
        existing = self.store.by_ref(ref)
        if existing is not None and existing["status"] == "archived" and task["state"] == "done":
            return  # a finished task that was put away stays away (reopening it brings the card back)
        if existing is not None and existing["parent_id"] is not None:
            branch = self.store.get(existing["parent_id"]) or branch  # don't jump branches on a rename
        if branch is None or self._full(branch, "tasks", ref):
            return
        status = "done" if task["state"] == "done" else "active"
        await self._apply(stats, "tasks", ref, task["title"], branch, task.get("due", "") or "", status)

    async def _memory(self, stats: dict[str, Any]) -> None:
        if self.memory is None:
            return
        seen: set[str] = set()
        for item in self.memory.list("fact", status="active"):
            if item.get("provenance") != "stated":
                continue  # guesses stay out of the map until confirmed
            name = self.classify(item["content"])
            if name is None:
                continue
            ref = f"memory:{item['id']}"
            seen.add(ref)
            branch = await self._branch_node(name)
            if branch is None or self._full(branch, "memory", ref):
                continue
            await self._apply(stats, "memory", ref, item["content"], branch, "", "active")
        for node in self._owned("memory"):
            if node["source_ref"] not in seen:
                await self._archive(stats, node)

    # ------------------------------------------------------------------ helpers
    def _owned(self, source: str) -> list[dict[str, Any]]:
        return self.store.db.query("SELECT * FROM mindmap_nodes WHERE source=? AND status != 'archived'", (source,))

    async def _apply(self, stats: dict[str, Any], source: str, ref: str, label: str, branch: dict[str, Any],
                     due: str, status: str) -> None:
        node, outcome = await self.store.upsert(ref, label, branch["id"], source=source, due=due, status=status)
        if outcome == "added":
            stats["added"] += 1
        elif outcome == "updated":
            stats["updated"] += 1
        stats["by_source"][source] = stats["by_source"].get(source, 0) + 1

    async def _archive(self, stats: dict[str, Any], node: dict[str, Any]) -> None:
        if node["source"] == "user":
            return
        await self.store.archive(node["id"], revivable=True)  # it may come back (e.g. event moved again)
        stats["archived"] += 1

    async def _tidy(self, stats: dict[str, Any], today: date) -> None:
        cutoff = (today - timedelta(days=ARCHIVE_AFTER_DAYS)).isoformat()
        # a task card with no due date ages from the day it was finished: every refresh re-verifies it
        finished = {f"task:{t['id']}": date.fromtimestamp(t["done_at"]).isoformat()
                    for t in (self.board.list("done") if self.board is not None else []) if t.get("done_at")}
        for node in self.store.db.query("SELECT * FROM mindmap_nodes WHERE status='done' AND source IN "
                                        "('calendar','tasks','gmail')"):
            if (node["due"] or finished.get(node["source_ref"]) or node["last_verified"]) < cutoff:
                await self._archive(stats, node)
        for node in self._owned("gmail"):
            if node["last_verified"] < cutoff:
                await self._archive(stats, node)

    # ------------------------------------------------------------------ entry points
    async def refresh(self, reason: str = "manual") -> dict[str, Any]:
        async with self._lock:
            stats: dict[str, Any] = {"reason": reason, "added": 0, "updated": 0, "done": 0, "archived": 0,
                                     "by_source": {}, "errors": []}
            if self.store.root() is None:
                stats["errors"].append("the map has no centre yet; seed it first")
                return stats
            now = self.clock.now()
            # built once per pass: the pass only adds outside-source cards, which teach no words
            self._pass_filing = self._filing()
            try:
                await self._calendar(stats, now)
                await self._gmail(stats)
                await self._tasks(stats)
                await self._memory(stats)
                if getattr(self.google, "name", "") != "fixture":
                    for node in self._owned("calendar") + self._owned("gmail"):  # the demo's sample day went with it
                        if node["source_ref"].startswith(("calendar:fx-", "gmail:fx-")):
                            await self._archive(stats, node)
                await self._tidy(stats, now.date())
            finally:
                self._pass_filing = None
            stats["at"] = now.isoformat(timespec="minutes")
            self.last_run = stats
        await self.bus.publish("mindmap.updated", stats)
        return stats

    async def _on_briefing(self, event: Event) -> None:
        await self.refresh("briefing")

    async def _on_task(self, event: Event) -> None:
        if self.store.root() is None:
            return
        stats: dict[str, Any] = {"added": 0, "updated": 0, "done": 0, "archived": 0, "by_source": {}, "errors": []}
        if event.data.get("change") == "deleted":
            node = self.store.by_ref(f"task:{event.data.get('id')}")
            if node:
                await self._archive(stats, node)
            return
        task = event.data.get("task")
        if task:
            await self._sync_task(stats, task)

    async def _on_forgotten(self, event: Event) -> None:
        term = str(event.data.get("forgot", "")).strip().lower()
        if len(term) < 2:
            return
        from ..memory.learning import mentions

        stats = {"archived": 0}
        for node in self.store.search(term, limit=200):  # a substring search: keep whole-word matches only
            if node["source"] in ("memory", "gmail", "calendar", "tasks", "brain") and node["level"] >= 2 \
                    and mentions(term, f"{node.get('label') or ''} {node.get('notes') or ''}"):
                # final, not revivable: the next refresh sees the same mail or event and mustn't bring it back
                await self.store.archive(node["id"])

    def _briefing_ready(self, event: Event) -> None:
        """In the background: the briefing is spoken after its subscribers return."""
        self.bus.spawn(self._on_briefing(event), name="mindmap-briefing")

    def attach(self) -> None:
        self._unsubs.append(self.bus.subscribe("briefing.ready", self._briefing_ready))
        self._unsubs.append(self.bus.subscribe("tasks.changed", self._on_task))
        self._unsubs.append(self.bus.subscribe("memory.forgotten", self._on_forgotten))

    # the first hourly pass waits out Basil's startup: run at once, it held the event loop 328 ms waiting on the
    # database lock while the startup threads used it
    FIRST_DELAY_S = 90.0

    def start(self) -> None:
        async def loop() -> None:
            await asyncio.sleep(self.FIRST_DELAY_S)
            while True:
                try:
                    await self.refresh("hourly")
                except Exception:  # noqa: BLE001
                    log.exception("mind map refresh failed")
                await asyncio.sleep(self.interval_s)

        self._task = asyncio.get_running_loop().create_task(loop(), name="mindmap")

    async def stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
