"""The user's requests for Claude Code, handed over by Basil.



1. The user says "Basil, tell Claude to <change>" (voice or chat). The ``claude_code_request`` tool
   (``tools/claude_code.py``) makes it a pending action, and Basil reads it back in one sentence.
2. The user's yes (a later turn in his own words, or Confirm in the HUD) runs the action: the request lands here as one
   JSON file in ``data/claude_requests/``, status ``queued``.
3. The overnight builder (the Claude desktop app's scheduled task ``basil-overnight-builder``) takes queued requests
   before any roadmap item: ``scripts/next_task.py`` prints the oldest one first, and ``scripts/claude_inbox.py``
   claims it (``start``) and closes it (``done`` / ``failed`` / ``needs-you``) with a sentence for the user.
4. Basil's watcher (``tools/claude_code.py``) sees the closed request and tells the user what changed and where it's
   logged.

Why a queue and not a headless ``claude -p`` started by Basil: outside
the desktop app the CLI isn't signed in (its credentials file holds only MCP tokens), and a headless run would need a
permission mode the user never chose for it. The scheduled task is already signed in, runs in the permission mode the user set
on it, and already follows the overnight protocol (run lock, snapshot, full suite, changelog). The trade-off:
requests run between 9 PM and 5:40 AM.

The changelog is the backstop. A request whose id heads a CHANGELOG_AUTO.md entry is closed by that entry even if
the run forgot ``done``, so the same request is never built twice; a ``partial`` entry hands it to the next run.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import time
from contextlib import contextmanager
from datetime import datetime, time as dtime
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

OPEN = frozenset({"queued", "working"})
CLOSED = frozenset({"done", "failed", "needs_you"})
RESULTS = {"done": "done", "failed": "failed", "needs-you": "needs_you", "needs_you": "needs_you"}
ID_RE = re.compile(r"[a-z]{3}-\d{8}-\d{4}-[0-9a-f]{4}")
STALE_S = 100 * 60  # a claim older than this was left by a run that died (the run lock's own limit)
MAX_ATTEMPTS = 3  # runs that may take a request before it goes back to the user
UNPICKED_S = 26 * 3600  # still untouched after a whole night: the builder may be paused
HOLD_S = 12 * 3600  # "not tonight": a held request is back in the next night's queue
MAX_REQUEST = 2000
MAX_SUMMARY = 400
ARCHIVE_S = 30 * 86400  # closed this long ago: moved to archive/, so listing stops parsing it
WINDOW_START = dtime(21, 0)  # the overnight builder's first fire...
WINDOW_END = dtime(5, 40)  # ...and its last
PY = r".\.venv\Scripts\python.exe"
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean(text: Any, limit: int = MAX_REQUEST, one_line: bool = False) -> str:
    """Text as it's kept: no control characters, no runs of blank lines, trimmed to ``limit``."""
    out = _CONTROL.sub("", str(text or "")).replace("\r\n", "\n").replace("\r", "\n")
    out = " ".join(out.split()) if one_line else re.sub(r"\n{3,}", "\n\n", "\n".join(" ".join(p.split())
                                                                                      for p in out.split("\n")))
    out = out.strip()
    return out if len(out) <= limit else out[:limit - 1].rstrip() + "…"


def short_name(rec: dict[str, Any], limit: int = 70) -> str:
    """The request as a changelog item name: "The user's request: make the Today card's font bigger"."""
    first = clean(rec.get("request") or rec.get("readback"), 400).split("\n")[0]
    what = re.split(r"(?<=[.!?])\s", first, maxsplit=1)[0]  # its first sentence
    what = re.sub(r"^(?:please\s+)?(?:have|tell|ask|get)\s+claude(?:\s+code)?\s+(?:to\s+)?", "", what, flags=re.I)
    what = what.replace("·", "-").rstrip(" .?!")
    what = what[:1].lower() + what[1:] if what[:2] != what[:2].upper() else what  # keep "HUD", "API"
    name = f"the user's request: {what}"
    return name if len(name) <= limit else name[:limit - 1].rstrip() + "…"


def runs_when(now: datetime) -> str:
    """When the builder will take a request queued at ``now``."""
    t = now.time()
    if t >= WINDOW_START or t < WINDOW_END:
        return "the overnight builder takes it next, ahead of the roadmap"
    return "it runs tonight when the overnight builder starts at 9 PM, ahead of the roadmap"


def asked_label(rec: dict[str, Any]) -> str:
    """'Sat Nov 28, 10:51 PM, by voice' for the builder's brief."""
    try:
        at = datetime.fromisoformat(str(rec.get("queued_at")))
        when = f"{at:%a %b} {at.day}, {at:%I:%M %p}".replace(" 0", " ")
    except ValueError:
        when = "earlier"
    how = {"voice": "by voice", "chat": "in chat", "hud": "in the HUD", "hud_button": "in the HUD"}.get(
        str(rec.get("source") or ""), "")
    return f"{when}, {how}" if how else when


def builder_brief(rec: dict[str, Any], n: int = 1) -> str:
    """What next_task.py prints for a request: what the user asked for, and exactly how to do and close it."""
    rid = rec["id"]
    name = short_name(rec)
    attempt = int(rec.get("attempts") or 0) + 1
    tries = f" · attempt {attempt} of {MAX_ATTEMPTS}" if attempt > 1 else ""
    words = clean(rec.get("words"), MAX_REQUEST)
    lines = [
        f"{n}. [REQUEST] {name}  ({rid})",
        f"   why: The user asked Basil for this himself ({asked_label(rec)}) and said yes to the read-back; his own "
        f"requests come before the roadmap{tries}",
        f"   what he said yes to: \"{clean(rec.get('request'))}\"",
    ]
    if words:
        lines.append(f"   his own words that turn: \"{words}\"")
    if rec.get("note"):
        lines.append(f"   the last run on it said: {clean(rec['note'], MAX_SUMMARY, one_line=True)}")
    lines += [
        "   how: the same protocol as any build (snapshot, build, full suite, changelog, restart once if Python",
        "   changed), with these differences:",
        f"   - claim it first: {PY} scripts\\claude_inbox.py start {rid}",
        f"   - snapshot with its id: {PY} scripts\\snapshot.py {rid}",
        "   - there's no BACKLOG.md line to tick",
        f"   - changelog heading: ### <YYYY-MM-DD HH:MM> · BUILD · {name} ({rid}) · shipped|failed|partial",
        f"   - then close it, so Basil can tell the user: {PY} scripts\\claude_inbox.py done {rid} --summary \"<one or "
        "two plain sentences: what changed for the user>\"",
        f"     didn't work and you rolled back: {PY} scripts\\claude_inbox.py failed {rid} --summary \"<why>\"",
        f"     needs a decision only the user can make: {PY} scripts\\claude_inbox.py needs-you {rid} --summary \"<the one "
        "question for him>\"",
        f"     can't be done tonight (it touches something marked off limits): {PY} scripts\\claude_inbox.py hold {rid} "
        "--summary \"<why, for the user>\" (it stays queued for the next night, and Basil tells the user why)",
        "   - if his words and what he said yes to disagree, or it's unclear, close it with needs-you instead of "
        "guessing. The hard rules still apply: nothing outward-facing, never touch .env, locks and the garage stay "
        "behind the user's yes, and stay out of whatever BACKLOG.md's header marks off limits.",
    ]
    return "\n".join(lines)


def queue_line(rec: dict[str, Any], n: int) -> str:
    """One line per request for next_task.py --top."""
    return f"{n}. [REQUEST] {short_name(rec)}  ({rec['id']})\n   why: The user asked Basil for it himself ({asked_label(rec)})"


class ClaudeInbox:
    """One JSON file per request. Basil writes it on the user's yes; the builder claims and closes it; Basil announces it.

    Every change re-reads the file under a cross-process lock, so Basil's watcher and the builder's script never
    write over each other.
    """

    def __init__(self, root: Path, changelog: Path | None = None, now_fn: Callable[[], datetime] | None = None,
                 time_fn: Callable[[], float] = time.time) -> None:
        self.root = Path(root)
        self.changelog = Path(changelog) if changelog else None
        self._now = now_fn or (lambda: datetime.now().astimezone())
        self._time = time_fn
        self._runs_cache: tuple[float, list[dict[str, Any]]] | None = None

    # ------------------------------------------------------------------ files
    def _path(self, rid: str) -> Path:
        if not ID_RE.fullmatch(str(rid or "")):
            raise KeyError(f"not a request id: {rid!r}")
        return self.root / f"{rid}.json"

    @staticmethod
    def _read(path: Path) -> dict[str, Any] | None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) and ID_RE.fullmatch(str(data.get("id") or "")) else None

    def _write(self, rec: dict[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        path = self._path(rec["id"])
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)

    @contextmanager
    def _locked(self, wait_s: float = 5.0) -> Iterator[None]:
        self.root.mkdir(parents=True, exist_ok=True)
        lock = self.root / ".lock"
        deadline = time.monotonic() + wait_s
        while True:
            try:
                os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                break
            except FileExistsError:
                try:
                    if time.time() - lock.stat().st_mtime > 30:  # left by a process that died mid-write
                        lock.unlink(missing_ok=True)
                        continue
                except FileNotFoundError:
                    continue
                if time.monotonic() > deadline:
                    raise TimeoutError("the Claude request inbox is busy; try again") from None
                time.sleep(0.05)
        try:
            yield
        finally:
            lock.unlink(missing_ok=True)

    def _all_unlocked(self) -> list[dict[str, Any]]:
        if not self.root.is_dir():
            return []
        recs = [r for r in (self._read(p) for p in self.root.glob("???-*.json")) if r is not None]
        return sorted(recs, key=lambda r: float(r.get("ts") or 0))

    def _stamp(self) -> str:
        return self._now().isoformat(timespec="seconds")

    # ------------------------------------------------------------------ reading
    def get(self, rid: str) -> dict[str, Any] | None:
        try:
            path = self._path(rid)
        except KeyError:
            return None
        return self._read(path) or self._read(self.root / "archive" / path.name)

    def all(self, limit: int | None = None) -> list[dict[str, Any]]:
        """Newest first."""
        recs = list(reversed(self._all_unlocked()))
        return recs[:limit] if limit else recs

    def open_requests(self) -> list[dict[str, Any]]:
        """Queued or being worked on, oldest first."""
        return [r for r in self._all_unlocked() if r.get("status") in OPEN]

    def fresh_claim(self, rec: dict[str, Any]) -> bool:
        return rec.get("status") == "working" and self._time() - float(rec.get("claimed_ts") or 0) < STALE_S

    def held(self, rec: dict[str, Any]) -> bool:
        """Put off for tonight by a run (``hold``): out of the queue until the next night."""
        return bool(rec.get("held_ts")) and self._time() - float(rec.get("held_ts") or 0) < HOLD_S

    def queue(self, skip: Iterable[str] = ()) -> list[dict[str, Any]]:
        """What the builder should take, oldest first: queued requests, and ones whose run died mid-way."""
        skipped = set(skip)
        return [r for r in self.open_requests() if r["id"] not in skipped and not self.fresh_claim(r)
                and not self.held(r)]

    # ------------------------------------------------------------------ Basil's side
    def add(self, request: str, words: str = "", readback: str = "", source: str = "", session: str = "") -> dict[str, Any]:
        text = clean(request)
        if len(text) < 4:
            raise ValueError("say what Claude should change")
        now = self._now()
        with self._locked():
            while True:
                rid = f"req-{now:%Y%m%d-%H%M}-{secrets.token_hex(2)}"
                if not self._path(rid).exists():
                    break
            rec = {"id": rid, "request": text, "words": clean(words), "readback": clean(readback, 300, one_line=True),
                   "source": str(source or ""), "session": str(session or "")[:60], "status": "queued",
                   "queued_at": now.isoformat(timespec="seconds"), "ts": self._time(), "attempts": 0,
                   "claimed_at": None, "claimed_ts": None, "claimed_by": "", "closed_at": None, "summary": "",
                   "logged_as": "", "note": "", "seen": [], "announced": False, "warned": False}
            self._write(rec)
        return rec

    def cancel(self, rid: str) -> dict[str, Any]:
        """The user changed his mind before a run took it."""
        with self._locked():
            rec = self._read(self._path(rid))
            if rec is None:
                raise KeyError(f"no request {rid}")
            if rec.get("status") != "queued":
                raise ValueError(f"it's already {str(rec.get('status')).replace('_', ' ')}, so it can't be cancelled")
            rec.update(status="cancelled", closed_at=self._stamp(), announced=True)
            self._write(rec)
        return rec

    def unannounced(self) -> list[dict[str, Any]]:
        return [r for r in self._all_unlocked() if r.get("status") in CLOSED and not r.get("announced")]

    def mark_announced(self, rid: str) -> None:
        self._set_flag(rid, "announced")

    def unpicked(self) -> list[dict[str, Any]]:
        """Worth one word to the user: a request a run put off (and why), or one still untouched after a whole night
        (the builder may be paused)."""
        now = self._time()
        return [r for r in self._all_unlocked() if r.get("status") == "queued" and not r.get("warned")
                and (r.get("held_ts") or (not int(r.get("attempts") or 0) and now - float(r.get("ts") or 0) > UNPICKED_S))]

    def mark_warned(self, rid: str) -> None:
        self._set_flag(rid, "warned")

    def note_run(self, rid: str, session_id: str) -> None:
        """The Claude Code session that worked on it (a daytime run), so it can be opened later."""
        with self._locked():
            rec = self._read(self._path(rid))
            if rec is not None:
                rec["session_id"] = clean(session_id, 60, one_line=True)
                self._write(rec)

    def mark_answered(self, rid: str) -> None:
        """The user answered a needs-you request in the HUD; it's queued again as a new one (basil/unblock.py)."""
        self._set_flag(rid, "answered")

    def _set_flag(self, rid: str, flag: str) -> None:
        with self._locked():
            rec = self._read(self._path(rid))
            if rec is not None and not rec.get(flag):
                rec[flag] = True
                self._write(rec)

    # ------------------------------------------------------------------ the builder's side
    def claim(self, rid: str, label: str = "") -> dict[str, Any]:
        with self._locked():
            rec = self._read(self._path(rid))
            if rec is None:
                raise KeyError(f"no request {rid}")
            if rec.get("status") not in OPEN:
                raise ValueError(f"{rid} is already {str(rec.get('status')).replace('_', ' ')}")
            rec.update(status="working", attempts=int(rec.get("attempts") or 0) + 1, claimed_at=self._stamp(),
                       claimed_ts=self._time(), claimed_by=clean(label, 80, one_line=True))
            self._write(rec)
        return rec

    def hold(self, rid: str, reason: str) -> dict[str, Any]:
        """Not tonight (it touches something marked off limits): it stays queued, comes back the next night, and
        Basil tells the user why once. Holding isn't a failed try, so it doesn't count toward MAX_ATTEMPTS."""
        why = clean(reason, MAX_SUMMARY, one_line=True)
        if not why:
            raise ValueError("say why it has to wait")
        with self._locked():
            rec = self._read(self._path(rid))
            if rec is None:
                raise KeyError(f"no request {rid}")
            if rec.get("status") not in OPEN:
                raise ValueError(f"{rid} is already {str(rec.get('status')).replace('_', ' ')}")
            attempts = int(rec.get("attempts") or 0)
            if rec.get("status") == "working" and attempts:
                attempts -= 1
            told = bool(rec.get("warned")) and rec.get("note") == why  # the same reason again: The user already knows
            rec.update(status="queued", attempts=attempts, claimed_ts=None, held_at=self._stamp(),
                       held_ts=self._time(), note=why, warned=told)
            self._write(rec)
        return rec

    def close(self, rid: str, result: str, summary: str = "", logged_as: str = "") -> dict[str, Any]:
        status = RESULTS.get(str(result or "").lower())
        if status is None:
            raise ValueError("result must be done, failed or needs-you")
        with self._locked():
            rec = self._read(self._path(rid))
            if rec is None:
                raise KeyError(f"no request {rid}")
            if rec.get("status") == "cancelled":
                raise ValueError(f"{rid} was cancelled")
            if rec.get("status") in CLOSED and rec.get("announced"):
                return rec  # The user has already heard how it went; a late close changes nothing
            rec.update(status=status, closed_at=self._stamp(),
                       summary=clean(summary, MAX_SUMMARY, one_line=True) or rec.get("summary", ""))
            if logged_as:
                rec["logged_as"] = clean(logged_as, 300, one_line=True)
            self._write(rec)
        return rec

    # ------------------------------------------------------------------ old ones
    def _finished_long_ago(self, rec: dict[str, Any]) -> bool:
        """Closed over ARCHIVE_S ago with nothing left to say or ask."""
        status = rec.get("status")
        over = (status in {"done", "failed", "cancelled"} and rec.get("announced")) or (
            status == "needs_you" and rec.get("answered"))
        if not over:
            return False
        try:
            closed = datetime.fromisoformat(str(rec.get("closed_at"))).timestamp()
        except ValueError:
            return False
        return self._time() - closed > ARCHIVE_S

    def archive_old(self) -> int:
        """Move long-finished requests to archive/ (nothing is deleted; ``get`` still finds them)."""
        if not any(self._finished_long_ago(r) for r in self._all_unlocked()):
            return 0
        moved = 0
        with self._locked():
            archive = self.root / "archive"
            archive.mkdir(exist_ok=True)
            for rec in self._all_unlocked():
                if self._finished_long_ago(rec):
                    path = self._path(rec["id"])
                    os.replace(path, archive / path.name)
                    moved += 1
        return moved

    # ------------------------------------------------------------------ the changelog backstop
    def _runs(self) -> list[dict[str, Any]]:
        if self.changelog is None or not self.changelog.is_file():
            return []
        mtime = self.changelog.stat().st_mtime
        if self._runs_cache is None or self._runs_cache[0] != mtime:
            from .roadmap import parse_runs

            self._runs_cache = (mtime, parse_runs(self.changelog.read_text(encoding="utf-8")))
        return self._runs_cache[1]

    def reconcile(self, runs: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        """Close what the changelog closed, hand partials to the next run, and give back what too many runs took.

        Only open requests are looked at, so with nothing open the changelog isn't even read.
        """
        from .roadmap import NOT_STARTED

        changed: list[dict[str, Any]] = []
        self.archive_old()
        if not any(r.get("status") in OPEN for r in self._all_unlocked()):
            return changed
        runs = self._runs() if runs is None else runs
        with self._locked():
            for rec in self._all_unlocked():
                if rec.get("status") not in OPEN:
                    continue
                mine = [r for r in runs if r.get("id") == rec["id"] and r.get("at") not in (rec.get("seen") or [])]
                if mine:  # newest first: the latest entry speaks for the request
                    r = mine[0]
                    rec["seen"] = list(rec.get("seen") or []) + [m["at"] for m in mine]
                    heading = f"{r['at']} · {r['kind']} · {r['name']} ({r['id']}) · {r['result']}"
                    summary = clean(r.get("summary"), MAX_SUMMARY, one_line=True)
                    if r["result"] == "shipped":
                        rec.update(status="done", closed_at=self._stamp(), logged_as=heading,
                                   summary=rec.get("summary") or summary)
                    elif r["result"] == "failed":
                        rec.update(status="failed", closed_at=self._stamp(), logged_as=heading,
                                   summary=rec.get("summary") or summary)
                    elif r.get("nothing_built") or NOT_STARTED.match(summary):
                        rec.update(status="needs_you", closed_at=self._stamp(), logged_as=heading,
                                   summary=rec.get("summary") or summary)
                    else:  # a slice shipped: the next run carries on from the note
                        rec.update(status="queued", note=summary, logged_as=heading, claimed_ts=None)
                    self._write(rec)
                    changed.append(rec)
                    continue
                if int(rec.get("attempts") or 0) >= MAX_ATTEMPTS and not self.fresh_claim(rec):
                    rec.update(status="needs_you", closed_at=self._stamp(),
                               summary=f"{MAX_ATTEMPTS} overnight runs took it on and none finished it. Ask again in "
                                       "smaller pieces, or open it in Claude yourself.")
                    self._write(rec)
                    changed.append(rec)
        return changed
