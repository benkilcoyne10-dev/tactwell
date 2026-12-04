"""VA hub: VA appointments, VR&E (Chapter 31) counselor tasks, claim/appeal notes and what he sent, in one place.

Three sources, one card:
- appointments: read live from the user's calendar (anything VA-shaped: VA clinic, VAMC, CBOC, C&P exam, VR&E
  meeting), plus appointment notices in VA mail, so a reminder email he never put on the calendar still shows;
- VR&E tasks: what his counselor asked for ("send the transcript by <date>"), added by the user, ticked off by the user;
- claim and appeal notes: a dated timeline per claim or appeal, from the user's words and from VA status mail.

VA mail is matched by rules (sender on va.gov plus subject words), and only the parsed line is kept (kind,
subject, date), never the body. Real Gmail only; simulator mail is made up. Only the user's own words add or change
an entry, so a forwarded email can't put a task on his list. Nothing is sent to the VA.

What he sends the VA ("submitted") is kept with its day and, when he names a file in the Basil folder, his own
copy of it under "VA submissions", since not everything shows online. Removing an entry leaves the copy.

The care transfer from the old VA to the Springfield clinic is a list of "transfer" entries, one per service
or provider: open while it is still with the old VA, done once Springfield has it.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .utilities import _sent, _when

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS va_items(
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,                 -- vre | claim | appeal | appointment | note
    title TEXT NOT NULL,
    on_date TEXT NOT NULL DEFAULT '',   -- due date (task) or appointment / event date
    status TEXT NOT NULL DEFAULT 'open',
    note TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'owner', -- owner | email
    ref TEXT NOT NULL DEFAULT '',       -- mail id for email entries (dedupe)
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
"""
KINDS = ("vre", "claim", "appeal", "appointment", "note", "evidence", "submitted", "transfer")  # evidence: open = still needed, done = in; transfer: done = moved
KEPT_DIR = "VA submissions"
SEEN = "vahub.seen"
VA_EVENT = re.compile(r"\bVA\b|\bVAMC\b|\bCBOC\b|veterans? affairs|\bC&P\b|comp(ensation)? (and|&) pension|"
                      r"\bVR&E\b|veteran readiness|chapter 31|vocational rehab|\bVHA\b|vet center", re.I)
VA_SENDER = re.compile(r"[@.]va\.gov\b|veterans affairs|\bVA\.gov\b|my healthevet|myhealthevet", re.I)
MAIL_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("appeal", re.compile(r"appeal|board of veterans|higher-?level review|supplemental claim|\bBVA\b", re.I)),
    ("vre", re.compile(r"VR&E|veteran readiness|chapter 31|vocational|employment (counsel|plan)|case manager", re.I)),
    ("appointment", re.compile(r"appointment|scheduled|reminder|exam\b|C&P|visit", re.I)),
    ("claim", re.compile(r"claim|decision|rating|evidence|status update|disability compensation|award", re.I)),
)
QUERY = "from:va.gov"


def is_va_event(event: dict[str, Any]) -> bool:
    return bool(VA_EVENT.search(f"{event.get('title', '')} {event.get('location', '')}"))


def parse_va_mail(mail: dict[str, Any], tz: Any = None) -> dict[str, Any] | None:
    sender, subject = str(mail.get("from") or ""), str(mail.get("subject") or "")
    if not VA_SENDER.search(sender):
        return None
    if re.search(r"survey|tell us about|how (?:was|did) your|your feedback|cancell?ed|cancell?ation", subject, re.I):
        return None  # never an upcoming appointment
    text = f"{subject} {mail.get('snippet') or ''}"
    kind = next((k for k, rx in MAIL_RULES if rx.search(text)), None)
    sent = _sent(mail.get("date"), tz)
    if kind is None or sent is None:
        return None  # a newsletter or survey from the VA, not a step in the user's own case
    if kind == "vre" and re.search(r"appointment|reminder|scheduled", text, re.I) and _when(text, sent.date()):
        kind = "appointment"  # a dated VR&E meeting belongs in Next VA, on its own day
    on = _when(text, sent.date()) if kind == "appointment" else sent.date().isoformat()
    return {"kind": kind, "title": " ".join(subject.split())[:140] or kind, "on_date": on or sent.date().isoformat(),
            "ref": str(mail.get("id") or "")}


def cancelled_day(mail: dict[str, Any], tz: Any = None) -> str | None:
    """The day a VA mail says an appointment is cancelled for; None when it names no day."""
    subject = str(mail.get("subject") or "")
    text = f"{subject} {mail.get('snippet') or ''}"
    sent = _sent(mail.get("date"), tz)
    if sent is None or not VA_SENDER.search(str(mail.get("from") or ""))             or not re.search(r"cancell?ed|cancell?ation", subject, re.I)             or not re.search(r"appointment|exam|C&P|visit", text, re.I):
        return None
    return _when(text, sent.date())


REMOVED_KEY = "vahub.removed"  # mail ids not to read again: entries the user took off, cancellations already applied


class VAHub:
    def __init__(self, db: Any, clock: Any, calendar: Any = None, google: Any = None, bus: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.calendar = calendar  # anything with async events(start, end)
        self.google = google      # real Gmail only (the app passes None for the simulator)
        self.bus = bus
        self.workspace: Any = None  # the Basil folder (set by the app): where his own copies are kept
        self._task: asyncio.Task[Any] | None = None
        self.db.conn.executescript(SCHEMA)

    def get(self, iid: int) -> dict[str, Any] | None:
        return self.db.one("SELECT * FROM va_items WHERE id=?", (int(iid),))

    def add(self, kind: str, title: str, on_date: str = "", note: str = "", source: str = "owner",
            ref: str = "", file: str = "") -> dict[str, Any]:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}")
        title = " ".join((title or "").split())[:160]
        if len(title) < 3:
            raise ValueError("what is it?")
        if on_date:
            try:
                on_date = date.fromisoformat(str(on_date)[:10]).isoformat()
            except ValueError as exc:
                raise ValueError("date must be YYYY-MM-DD") from exc
        original = self._file(file) if file else None
        if kind == "submitted":
            on_date = on_date or self.clock.now().date().isoformat()
        now = time.time()
        cur = self.db.execute(
            "INSERT INTO va_items(kind, title, on_date, note, source, ref, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?)",
            (kind, title, on_date, " ".join((note or "").split())[:400], source, ref, now, now))
        iid = int(cur.lastrowid)
        if original is not None:
            try:
                kept = self._keep(original, f"{on_date or self.clock.now().date().isoformat()} {original.name}")
            except OSError as exc:
                self.remove(iid)
                raise ValueError("the copy couldn't be saved") from exc
            self.db.execute("UPDATE va_items SET ref=? WHERE id=?", (kept, iid))
        return self.get(iid)  # type: ignore[return-value]

    def _file(self, rel: str) -> Any:
        if self.workspace is None:
            raise ValueError("the Basil folder isn't available")
        try:
            path = self.workspace.path(rel)
        except PermissionError as exc:
            raise ValueError(str(exc)) from exc
        if not path.is_file():
            raise ValueError(f"no file {rel} in the Basil folder")
        return path

    def _keep(self, original: Any, name: str) -> str:
        """Copy the file into the kept folder under a name nothing there has yet: a kept copy is never replaced."""
        folder = self.workspace.path(KEPT_DIR)
        folder.mkdir(exist_ok=True)
        target, n = folder / name, 1
        while target.exists():
            n += 1
            target = folder / f"{Path(name).stem} ({n}){original.suffix}"
        shutil.copy2(original, target)
        return self.workspace.rel(target)

    def update(self, iid: int, *, status: str | None = None, note: str | None = None,
               on_date: str | None = None, title: str | None = None) -> dict[str, Any]:
        if self.get(iid) is None:
            raise KeyError(f"no VA item {iid}")
        changes: dict[str, Any] = {}
        if status is not None:
            if status not in ("open", "done"):
                raise ValueError("status is open or done")
            changes["status"] = status
        if note is not None:
            changes["note"] = " ".join(note.split())[:400]
        if title is not None and len(title.strip()) >= 3:
            changes["title"] = " ".join(title.split())[:160]
        if on_date is not None:
            try:
                changes["on_date"] = date.fromisoformat(on_date[:10]).isoformat() if on_date else ""
            except ValueError as exc:
                raise ValueError("date must be YYYY-MM-DD") from exc
        changes["updated_at"] = time.time()
        sets = ", ".join(f"{k}=?" for k in changes)
        self.db.execute(f"UPDATE va_items SET {sets} WHERE id=?", (*changes.values(), int(iid)))
        return self.get(iid)  # type: ignore[return-value]

    def remove(self, iid: int) -> bool:
        row = self.db.one("SELECT ref FROM va_items WHERE id=?", (int(iid),))
        if row and row["ref"]:  # a mail entry he removed isn't read back in by the next scan
            self._skip(row["ref"])
        return self.db.execute("DELETE FROM va_items WHERE id=?", (int(iid),)).rowcount > 0

    def _skip(self, ref: str) -> None:
        self.db.set_setting(REMOVED_KEY, json.dumps((self._removed() + [ref])[-500:]))

    def _removed(self) -> list[str]:
        try:
            data = json.loads(self.db.get_setting(REMOVED_KEY, "[]") or "[]")
        except ValueError:
            return []
        return data if isinstance(data, list) else []

    def ingest(self, mails: list[dict[str, Any]]) -> int:
        tz = self.clock.now().tzinfo
        added = 0
        removed = set(self._removed())
        # oldest first, so a cancellation closes the notice before it and never a newer rebooking
        for m in sorted(mails, key=lambda m: _sent(m.get("date"), tz) or datetime.min.replace(tzinfo=tz)):
            day, ref = cancelled_day(m, tz), str(m.get("id") or "")
            if day and ref and ref not in removed:
                self.db.execute("UPDATE va_items SET status='done', updated_at=? WHERE kind='appointment' "
                                "AND source='email' AND status='open' AND on_date=?", (time.time(), day))
                self._skip(ref)
            item = parse_va_mail(m, tz)
            if item is None or item["ref"] in removed or (item["ref"] and self.db.one("SELECT id FROM va_items WHERE ref=?", (item["ref"],))):
                continue
            self.add(item["kind"], item["title"], item["on_date"], source="email", ref=item["ref"])
            added += 1
        return added

    async def scan(self) -> dict[str, Any]:
        if self.google is None:
            return {"ok": False, "reason": "Gmail isn't connected"}
        added = self.ingest(await self.google.emails(hours=24 * 60, limit=30, query=QUERY))
        self.db.set_setting(SEEN, self.clock.now().isoformat(timespec="minutes"))
        if added and self.bus is not None:
            await self.bus.publish("freshstart.vahub", {"added": added})
        return {"ok": True, "added": added}

    async def _calendar_appointments(self, now: datetime, days: int) -> list[dict[str, Any]]:
        if self.calendar is None:
            return []
        try:
            events = await self.calendar.events(now - timedelta(hours=2), now + timedelta(days=days))
        except Exception:  # noqa: BLE001 - the card still shows everything else
            log.debug("VA hub: calendar unavailable", exc_info=True)
            return []
        out = []
        for e in events:
            if not is_va_event(e):
                continue
            start = datetime.fromisoformat(e["start"])
            out.append({"title": e.get("title", ""), "start": e["start"], "location": e.get("location", ""),
                        "all_day": bool(e.get("all_day")), "source": "calendar", "day": start.date().isoformat()})
        return out

    async def hub(self, days: int = 60) -> dict[str, Any]:
        now = self.clock.now()
        today = now.date()
        rows = self.db.query("SELECT * FROM va_items ORDER BY on_date, id")
        appts = await self._calendar_appointments(now, days)
        cal_days = {(a["day"]) for a in appts}
        for r in rows:  # appointment notices from mail or the user, unless the calendar already has that day
            if r["kind"] == "appointment" and r["status"] == "open" and r["on_date"] and r["on_date"] >= today.isoformat() \
                    and r["on_date"] not in cal_days:
                appts.append({"title": r["title"], "start": r["on_date"], "location": "", "all_day": True,
                              "source": r["source"], "day": r["on_date"], "id": r["id"]})
        appts.sort(key=lambda a: a["start"])
        tasks = []
        for r in rows:
            if r["kind"] != "vre" or r["source"] == "email":
                continue
            days_left = (date.fromisoformat(r["on_date"]) - today).days if r["on_date"] else None
            tasks.append({**r, "days_left": days_left, "overdue": r["status"] == "open" and days_left is not None and days_left < 0})
        tasks.sort(key=lambda t: (t["status"] != "open", t["on_date"] or "9999"))
        timeline = [r for r in rows if r["kind"] in ("claim", "appeal", "note") or (r["kind"] == "vre" and r["source"] == "email")]
        timeline.sort(key=lambda r: (r["on_date"] or "", r["id"]), reverse=True)
        open_tasks = [t for t in tasks if t["status"] == "open"]
        parts = []
        if appts:
            a = appts[0]
            d = date.fromisoformat(a["day"])
            when = "today" if d == today else "tomorrow" if (d - today).days == 1 else f"{d:%a %b} {d.day}"
            at = "" if a["all_day"] else " at " + datetime.fromisoformat(a["start"]).strftime("%I:%M %p").lstrip("0")
            parts.append(f"Next VA: {a['title']} {when}{at}")
        if open_tasks:
            soon = [t for t in open_tasks if t["days_left"] is not None and t["days_left"] <= 7]
            late = [t for t in open_tasks if t["overdue"]]
            bit = f"{len(open_tasks)} VR&E task{'s' if len(open_tasks) != 1 else ''} open"
            if late:
                bit += f" ({len(late)} past due)"
            elif soon:
                bit += f" (next due in {soon[0]['days_left']} d)" if soon[0]["days_left"] else " (one due today)"
            parts.append(bit)
        if timeline:
            t = timeline[0]
            parts.append(f"latest {t['kind']}: {t['title']} ({t['on_date'][5:] if t['on_date'] else 'undated'})")
        evidence = [r for r in rows if r["kind"] == "evidence"]
        needed = [e for e in evidence if e["status"] == "open"]
        if needed:
            parts.append(f"{len(needed)} piece{'s' if len(needed) != 1 else ''} of evidence still needed")
        sent = [{**r, "file": r["ref"]} for r in reversed(rows) if r["kind"] == "submitted"]
        transfer = sorted((r for r in rows if r["kind"] == "transfer"), key=lambda r: (r["status"] != "open", r["id"]))
        if transfer:
            moved = sum(r["status"] == "done" for r in transfer)
            parts.append(f"care transfer to Springfield: {moved} of {len(transfer)} moved")
        return {"transfer": transfer, "submitted": sent[:50], "appointments": appts[:8], "tasks": tasks, "timeline": timeline[:20], "line": "; ".join(parts),
                "evidence": evidence, "evidence_needed": len(needed),
                "open_tasks": len(open_tasks), "mail_connected": self.google is not None,
                "last_scan": self.db.get_setting(SEEN)}

    def start(self, every_min: float = 60) -> None:
        async def loop() -> None:
            await asyncio.sleep(45)
            while True:
                try:
                    await self.scan()
                except Exception:  # noqa: BLE001
                    log.exception("VA mail scan failed")
                await asyncio.sleep(every_min * 60)

        if self.google is not None:
            self._task = asyncio.get_running_loop().create_task(loop(), name="va-hub")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)


def register_va_tools(registry: Any, hub: VAHub) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    def person(c: Any) -> bool:
        return getattr(c, "source", "") in PERSON_SOURCES

    async def va_hub(a: dict[str, Any], c: Any) -> Any:
        out = await hub.hub()
        return {**out, "note": "The user's VA appointments, VR&E counselor tasks, claim/appeal notes and the evidence "
                               "each claim still needs (open = needed, done = received). Answer from "
                               "this only; never guess claim outcomes or give benefits or legal advice."}

    async def va_add(a: dict[str, Any], c: Any) -> Any:
        if not person(c):
            return {"error": "VA entries are added only from the user's own words"}
        try:
            return {"added": hub.add(str(a.get("kind", "")), str(a.get("title", "")), str(a.get("date") or ""),
                                     str(a.get("note") or ""), file=str(a.get("file") or ""))}
        except ValueError as exc:
            return {"error": str(exc)}

    async def va_update(a: dict[str, Any], c: Any) -> Any:
        if not person(c):
            return {"error": "VA entries are changed only from the user's own words"}
        try:
            return {"updated": hub.update(int(a["id"]), status=a.get("status"), note=a.get("note"),
                                          on_date=a.get("date"))}
        except KeyError:
            return {"error": "no VA entry with that id"}
        except ValueError as exc:
            return {"error": str(exc)}

    registry.register(Tool(
        "va_hub", "the user's VA hub: upcoming VA appointments (calendar and VA mail), VR&E (Chapter 31) counselor tasks "
        "with due dates, a dated claim/appeal timeline, what he sent the VA with his kept copies, and the care transfer to Springfield. Use for 'what's going on with the VA?', 'what does my "
        "VR&E counselor need?', 'when's my next VA appointment?'.", obj_schema({}, []), va_hub, category="cos",
        timeout_s=30))
    registry.register(Tool(
        "va_add", "Add to the user's VA hub when he says so: kind vre (a counselor task, with its due date), claim or "
        "appeal (a dated note on where it stands), appointment (one not on his calendar), evidence (a document a "
        "claim still needs, e.g. 'nexus letter for the knee claim'; note = which claim; date = when it's needed by), "
        "submitted (something he sent the VA; date = the day sent, note = how, file = its path in the Basil folder "
        "and Basil keeps a copy), transfer (one service or provider moving from the old VA to the Springfield "
        "clinic; note = who has it now; va_update status done once Springfield has it), or note.",
        obj_schema({"kind": {"type": "string", "enum": list(KINDS)}, "title": {"type": "string", "minLength": 3},
                    "date": {"type": "string", "description": "YYYY-MM-DD: due date, appointment day or event day"},
                    "note": {"type": "string"},
                    "file": {"type": "string", "description": "a file in the Basil folder to keep a copy of"}},
                   ["kind", "title"]),
        va_add, category="cos", skill_callable=False))
    registry.register(Tool(
        "va_update", "Tick off a VR&E task or mark a piece of evidence received (status done), reopen it, change its "
        "date or add a note. By id.",
        obj_schema({"id": {"type": "integer"}, "status": {"type": "string", "enum": ["open", "done"]},
                    "date": {"type": "string"}, "note": {"type": "string"}}, ["id"]),
        va_update, category="cos", skill_callable=False))
