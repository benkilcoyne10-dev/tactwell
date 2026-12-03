"""Board agenda radar (BACKLOG §23): which items on the school district agenda touch the user's campaign issues.

The district posts agendas on BoardBook (meetings.boardbook.org, organization 0000). Given an agenda's text
(pasted, or a saved agenda digest), Basil splits it into its numbered items, drops the routine ones (call to
order, roll call, the pledge, approving minutes, adjourning), and tags each remaining item with the same issue
words the voter-conversation log uses (voter_talks.ISSUES). An item is flagged when its issue is one the user named as
his, or one voters have raised with him; each flag carries the count of conversations behind it, so "class size
(5 conversations)" ranks above an issue nobody brought up. Plain code, no model call, and nothing outside the
agenda's own words: an item with no issue words isn't guessed at.

Basil also watches BoardBook on his own (AgendaRadar.check, every few hours outside BoardBook's midnight-5 AM
maintenance window): the public meeting list gives each meeting's date, time and name; for an upcoming meeting
whose agenda he hasn't read yet he fetches that one agenda page, flags it, and keeps the result. The day before
and the day of the meeting, Today carries one heads-up line, only when an item touches the user's issues. Two small
page reads per check, read-only, no account.
"""
from __future__ import annotations

from ..localpack import L

import asyncio
import html as _html
import json
import logging
import re
import time
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable

from .voter_talks import ISSUES, normalize_issues, tag_issues

log = logging.getLogger(__name__)
KEY = "agenda.my_issues"
STATE_KEY = "agenda.watch"
BOARDBOOK = L("https://meetings.boardbook.org/Public/Organization/0000")
BOARDBOOK_ROOT = "https://meetings.boardbook.org"
UA = "Basil/1.0 (personal assistant; reads the public meeting list)"
INTERVAL_S = 6 * 3600
FIRST_CHECK_S = 420.0
QUIET_HOURS = range(0, 5)  # BoardBook's nightly maintenance window (Central, same as Springfield)
MAX_AGENDAS = 3  # agendas read per check, so a long list of new meetings never means a burst of requests
MEETING = re.compile(r"([A-Z][a-z]+ \d{1,2}, \d{4}) at (\d{1,2}:\d{2} [AP]M)\s*-\s*([^<\n]+?)\s*<", re.S)
AGENDA_LINK = re.compile(L(r'href="(/Public/Agenda/0000\?meeting=(\d+))"'))
Fetch = Callable[[str], Awaitable[str]]
ROUTINE = re.compile(r"^\W*(?:call(?:ed)? to order|roll call|pledge|approv\w* (?:of )?(?:the )?(?:agenda|minutes)|"
                     r"adjourn\w*|moment of silence|recess|next meeting|consent agenda$)", re.I)
ITEM = re.compile(r"^\s*(?:(?:[IVXLC]+|\d{1,2}(?:\.\d{1,2})*|[A-Z])(?:\.(?:[A-Z]|\d{1,2}))*[.)]|\d{1,2}(?:\.\d{1,2})+|"
                  r"[-•*])\s+(.+)$")  # "6.1 Budget", "II.A. Contract evaluation" (BoardBook's own numbering)


def parse_meetings(page: str) -> list[dict[str, Any]]:
    """BoardBook's public meeting list: each row's date, time and name, and its agenda link (newest first)."""
    out: list[dict[str, Any]] = []
    for row in re.findall(r"<tr[\s\S]*?</tr>", page or ""):
        link = AGENDA_LINK.search(row)
        m = MEETING.search(row)
        if not link or not m:
            continue
        try:
            when = datetime.strptime(f"{m.group(1)} {m.group(2)}", "%B %d, %Y %I:%M %p")
        except ValueError:
            continue
        out.append({"id": link.group(2), "when": when.isoformat(timespec="minutes"),
                    "title": _html.unescape(" ".join(m.group(3).split()))[:80], "url": BOARDBOOK_ROOT + link.group(1)})
    return out


def parse_agenda(page: str) -> str:
    """An agenda page's items as numbered lines ("II.A. Contract Evaluation"), ready for split_items."""
    lines = []
    for row in re.findall(r'<tr class="agenda-item-information[\s\S]*?</tr>', page or ""):
        m = re.search(r'<div class="form-check">([\s\S]*?)</div>', row)
        if not m:
            continue
        text = _html.unescape(" ".join(re.sub(r"<[^>]+>", " ", m.group(1)).split()))
        if text:
            lines.append(text[:240])
    return "\n".join(lines)


async def http_get(url: str) -> str:
    import aiohttp

    if "/0000" in url:  # no district named in data/local_places.yaml: ask nobody
        raise RuntimeError("no school district set up")
    timeout = aiohttp.ClientTimeout(total=30)
    async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": UA}) as session:
        async with session.get(url) as resp:
            if resp.status != 200:
                raise RuntimeError(f"HTTP {resp.status}")
            return await resp.text()


def _when(iso: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(iso))
    except (TypeError, ValueError):
        return None


def _clock(dt: datetime) -> str:
    return dt.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")


def split_items(text: str) -> list[dict[str, Any]]:
    """The agenda's items in order: each numbered or bulleted line, with any unnumbered lines under it."""
    items: list[dict[str, Any]] = []
    for raw in str(text or "").splitlines():
        line = " ".join(raw.split())
        if not line:
            continue
        m = ITEM.match(raw)
        if m:
            label = raw.strip()[: len(raw.strip()) - len(m.group(1))].strip()
            items.append({"n": label.rstrip(".)"), "title": m.group(1).strip()[:200], "detail": ""})
        elif items:
            items[-1]["detail"] = (items[-1]["detail"] + " " + line).strip()[:600]
    return items


def flag(text: str, mine: list[str] | None = None, raised: dict[str, int] | None = None) -> dict[str, Any]:
    """Flagged items (issue the user named, or voters raised), most-talked-about first; the other items are counted."""
    mine = mine or []
    raised = raised or {}
    flagged, other, routine = [], 0, 0
    for it in split_items(text):
        if ROUTINE.search(it["title"]):
            routine += 1
            continue
        issues = tag_issues(f"{it['title']} {it['detail']}")
        hits = [i for i in issues if i in mine or raised.get(i)]
        if not hits:
            other += 1
            continue
        why = []
        for i in hits:
            parts = (["your issue"] if i in mine else []) + (
                [f"{raised[i]} voter conversation{'s' if raised[i] != 1 else ''}"] if raised.get(i) else [])
            why.append(f"{i} ({', '.join(parts)})")
        flagged.append({**it, "issues": hits, "why": "; ".join(why),
                        "weight": sum(raised.get(i, 0) for i in hits) + 3 * sum(1 for i in hits if i in mine)})
    flagged.sort(key=lambda f: -f["weight"])
    if flagged:
        top = flagged[0]
        line = (f"{len(flagged)} agenda item{'s' if len(flagged) != 1 else ''} touch your issues; first: "
                f"{top['n']} {top['title']} ({', '.join(top['issues'])}).")
    else:
        line = "Nothing on this agenda touches your issues or what voters have raised."
    return {"flagged": flagged, "other_items": other, "routine_items": routine, "line": line}


class AgendaRadar:
    def __init__(self, db: Any, talks: Any = None, digests: Any = None, clock: Any = None,
                 fetch: Fetch | None = None) -> None:
        self.db = db
        self.talks = talks
        self.digests = digests
        self.clock = clock
        self.fetch: Fetch = fetch or http_get
        self.enabled: Callable[[], bool] = lambda: True  # set by the app: the opt-in switch
        self._task: asyncio.Task[Any] | None = None

    # ------------------------------------------------------------------ watching BoardBook
    def state(self) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(STATE_KEY, "{}") or "{}")
        except json.JSONDecodeError:
            data = {}
        return data if isinstance(data, dict) else {}

    def _now(self) -> datetime:
        return self.clock.now().replace(tzinfo=None) if self.clock is not None else datetime.now()

    async def check(self) -> dict[str, Any]:
        """One look at BoardBook: the meeting list, then the agenda of each upcoming meeting not read yet (a few
        at most). Agendas already read are kept, so a meeting's flags survive until it has passed."""
        if not self.enabled():
            return self.state()
        now = self._now()
        state = self.state()
        kept = {m["id"]: m for m in state.get("meetings", []) if isinstance(m, dict) and m.get("id")}
        errors: dict[str, str] = {}
        try:
            listed = parse_meetings(await self.fetch(BOARDBOOK))
        except Exception as exc:  # noqa: BLE001 - tried again at the next check
            listed = []
            errors["meeting list"] = f"{type(exc).__name__}: {str(exc)[:120]}"
        upcoming = [m for m in listed if (_when(m["when"]) or now) >= now - timedelta(hours=3)]
        for m in upcoming:  # a moved or renamed meeting: the list's word over the copy kept with its agenda
            if m["id"] in kept:
                kept[m["id"]] = {**kept[m["id"]], **{k: m[k] for k in ("when", "title", "url") if m.get(k)}}
        read = 0
        for m in sorted(upcoming, key=lambda x: x["when"]):
            if m["id"] in kept and kept[m["id"]].get("items"):
                continue
            if read >= MAX_AGENDAS:
                break
            read += 1
            try:
                text = parse_agenda(await self.fetch(m["url"]))
            except Exception as exc:  # noqa: BLE001
                errors[m["title"]] = f"{type(exc).__name__}: {str(exc)[:120]}"
                continue
            kept[m["id"]] = {**m, "items": text, "read": now.isoformat(timespec="minutes")}
        fresh = [m for m in kept.values() if (_when(m.get("when", "")) or now) >= now - timedelta(hours=3)]
        state = {"last_check": now.isoformat(timespec="minutes"), "errors": errors,
                 "meetings": sorted(fresh, key=lambda x: x["when"])[:8]}
        self.db.set_setting(STATE_KEY, json.dumps(state))
        return self.upcoming()

    def upcoming(self) -> dict[str, Any]:
        """Each upcoming meeting with an agenda read, and what on it touches the user's issues (flagged freshly, so
        issues he names or voter talks he logs after the read still count)."""
        now = self._now()
        s = self.state()
        mine, raised = self.my_issues(), self.raised()
        rows = []
        for m in s.get("meetings", []):
            when = _when(m.get("when", ""))
            if when is None or when < now - timedelta(hours=3) or not m.get("items"):
                continue
            f = flag(m["items"], mine, raised)
            rows.append({"title": m.get("title", ""), "when": m["when"], "url": m.get("url", BOARDBOOK),
                         "flagged": [{k: x[k] for k in ("n", "title", "issues", "why")} for x in f["flagged"][:5]],
                         "line": f["line"]})
        return {"last_check": s.get("last_check"), "errors": s.get("errors", {}), "meetings": rows,
                "source": BOARDBOOK}

    def heads_up(self, now: Any = None) -> list[dict[str, Any]]:
        """Today, the day before and the day of a board meeting: one line, only when its agenda touches the user's
        issues. A meeting whose agenda touches nothing says nothing."""
        today = self._now().date()
        out = []
        for m in self.upcoming()["meetings"]:
            when = _when(m["when"])
            if when is None or not m["flagged"] or not 0 <= (when.date() - today).days <= 1:
                continue
            day = "today" if when.date() == today else "tomorrow"
            top = m["flagged"][0]
            n = len(m["flagged"])
            text = (f"School board {day} {_clock(when)} ({m['title']}): {n} agenda item{'s' if n != 1 else ''} "
                    f"touch{'es' if n == 1 else ''} your issues, first {top['n']} {top['title']} ({top['why']})")
            out.append({"key": f"agenda:{m['url'].rsplit('=', 1)[-1]}", "kind": "campaign", "icon": "flag",
                        "tone": "", "text": text, "short": f"Board {day}: {n} item{'s' if n != 1 else ''} on your issues",
                        "urgent": False, "rank": 4 if day == "today" else 5, "say": f"Heads up: {text}.",
                        "url": m["url"]})
        return out

    # ------------------------------------------------------------------ the loop
    async def _loop(self, first: float, interval: float) -> None:
        await asyncio.sleep(first)
        while True:
            started = time.monotonic()
            if self._now().hour not in QUIET_HOURS:
                try:
                    await self.check()
                except Exception:  # noqa: BLE001
                    log.exception("agenda radar check failed")
            await asyncio.sleep(max(60.0, interval - (time.monotonic() - started)))

    def start(self, first: float = FIRST_CHECK_S, interval: float = INTERVAL_S) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._loop(first, interval), name="agendaradar")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    def my_issues(self) -> list[str]:
        try:
            data = json.loads(self.db.get_setting(KEY, "[]") or "[]")
        except json.JSONDecodeError:
            data = []
        return [i for i in data if i in ISSUES] if isinstance(data, list) else []

    def set_issues(self, issues: Any) -> list[str]:
        clean = normalize_issues(issues)
        self.db.set_setting(KEY, json.dumps(clean))
        return clean

    def raised(self) -> dict[str, int]:
        if self.talks is None:
            return {}
        try:
            return {i["issue"]: int(i["count"]) for i in self.talks.brief().get("issues", []) if i.get("count")}
        except Exception:  # noqa: BLE001
            return {}

    def latest_agenda_text(self) -> tuple[str, str] | None:
        """The newest saved agenda digest as text (its items' titles and summaries), with its meeting date."""
        if self.digests is None:
            return None
        try:
            for d in self.digests.list(20):
                if d.get("kind") == "agenda":
                    body = d.get("digest") or {}
                    lines = [f"{n}. {it.get('what', '')}\n{it.get('why_it_matters', '')} "
                             f"{' '.join(it.get('topics') or [])}"
                             for n, it in enumerate(body.get("items") or [], 1)]
                    return "\n".join(lines), str(d.get("meeting", ""))
        except Exception:  # noqa: BLE001
            return None
        return None

    def scan(self, text: str = "") -> dict[str, Any]:
        meeting = ""
        if not text.strip():
            nxt = next((m for m in self.state().get("meetings", [])
                        if m.get("items") and (_when(m.get("when", "")) or datetime.min) >= self._now() - timedelta(hours=3)),
                       None)
            got = (nxt["items"], f"{nxt['title']}, {nxt['when']}") if nxt else self.latest_agenda_text()
            if got is None:
                return {"flagged": [], "line": "No agenda to scan: paste one, or digest it first. The district posts "
                                               "them on BoardBook.", "source": BOARDBOOK}
            text, meeting = got
        out = flag(text, self.my_issues(), self.raised())
        out.update(meeting=meeting, my_issues=self.my_issues(), source=BOARDBOOK)
        if not out["my_issues"] and not self.raised():
            out["note"] = "No issues to match yet: name yours (\"my issues are class size and phones\") or log voter talks."
        return out


def register_agenda_radar_tools(registry: Any, radar: AgendaRadar) -> None:
    from ..skills.registry import Tool, obj_schema

    async def agenda_radar(a: dict[str, Any], c: Any) -> Any:
        if a.get("my_issues"):
            saved = radar.set_issues(a["my_issues"])
            if not a.get("text"):
                return {"my_issues": saved}
        if a.get("upcoming"):  # what's coming up on BoardBook; check=true reads it now instead of the last check
            return await radar.check() if a.get("check") else radar.upcoming()
        return radar.scan(str(a.get("text") or ""))

    registry.register(Tool(
        "agenda_radar", "Flag the items on the school district board agenda that touch the user's campaign issues "
                        "(the ones he named, and what voters raised with him, with how many conversations). Pass the "
                        "agenda text, or nothing to scan the next upcoming agenda Basil read from BoardBook (else the "
                        "newest saved agenda digest); my_issues saves his issues; upcoming=true lists upcoming board "
                        "meetings with their flags (check=true reads BoardBook now).",
        obj_schema({"text": {"type": "string"},
                    "my_issues": {"type": "array", "items": {"type": "string", "enum": list(ISSUES)}},
                    "upcoming": {"type": "boolean"}, "check": {"type": "boolean"}}),
        agenda_radar, category="cos", timeout_s=45))
