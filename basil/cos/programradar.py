"""Grant and program radar: veteran-entrepreneur programs for Acme Coaching, checked weekly with plain code.

What it reads, each a public page that answers plain HTTP from the user's PC (checked 2026-11-28):

* Grants.gov's public search API (no key): open and forecasted federal opportunities matching
  "veteran small business", each with its close date.
* Program pages from the SBA (veteran-owned businesses, VBOC), MSBC, SEDC and VA VR&E (self-employment track):
  every link on the page whose text names veterans is a candidate, with a deadline only when the page states one
  right next to it ("apply by", "deadline", "due") followed by a date.

The matching half picks the ones that fit a veteran founder in Franklin (veteran plus small business / startup,
not limited to another state, not past due), remembers what the user has already been told, and says each new match
once, in one line with its deadline. A listing whose deadline changes (a new cycle) counts as new.

No listing is ever invented: every line comes from a fetched page with its source URL. The first check only
learns what's already out there (shown on Today for a week, no phone push); later checks push new matches once.
A source that fails just waits for the next week. Plain code, no model call.
"""
from __future__ import annotations

from ..localpack import L

import asyncio
import hashlib
import html as _html
import json
import logging
import re
import time
from datetime import date, datetime
from typing import Any, Awaitable, Callable
from urllib.parse import urljoin

log = logging.getLogger(__name__)

KEY = "programradar.seen"
STATE_KEY = "programradar.state"
KEEP = 300
INTERVAL_S = 7 * 24 * 3600
FIRST_CHECK_S = 300.0
RECENT_DAYS = 7
UA = "Mozilla/5.0 (compatible; BasilProgramRadar/1.0; personal program check)"

GRANTS_GOV = "https://api.grants.gov/v1/api/search2"
GRANTS_GOV_DETAIL = "https://www.grants.gov/search-results-detail/{id}"
GRANTS_QUERY = {"keyword": "veteran small business", "oppStatuses": "forecasted|posted", "rows": 50}

# curated pages; "about" is what the organisation is (it's why a veteran link on its site is a business program)
PAGES: list[dict[str, str]] = [
    {"source": "SBA", "url": "https://www.sba.gov/business-guide/grow-your-business/veteran-owned-businesses",
     "about": "SBA small business programs"},
    {"source": "VBOC", "url": "https://www.sba.gov/local-assistance/resource-partners/"
                              "veterans-business-outreach-center-vboc-program",
     "about": "SBA Veterans Business Outreach Center for small business owners"},
    {"source": L("MSBC"), "url": L("https://lender.example/veterans"), "about": L("Franklin small business lender and coach")},
    {"source": L("SEDC"), "url": L("https://business.example/"), "about": L("Franklin small business and entrepreneur programs")},
    {"source": "VA VR&E", "url": "https://www.va.gov/careers-employment/vocational-rehabilitation/programs/"
                                 "self-employment/",
     "about": "VA self-employment track for veteran entrepreneurs"},
]

# what makes a listing fit the user: veteran-owned, small business / startup, Franklin or national, coaching/training
FIT = re.compile(r"\b(veterans?|service[- ]disabled|military|vets?)\b", re.I)
BIZ = re.compile(r"\b(small business|entrepreneur\w*|start-?ups?|founders?|self-employ\w*|business owners?|"
                 r"micro-?loans?|grants?|boots to business|b2b)\b", re.I)
PLACE_OUT = re.compile(L(r"\b(only|residents of) (?!franklin)(alabama|alaska|arizona|arkansas|california|colorado|"
                       r"connecticut|delaware|florida|georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|"
                       r"louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|montana|"
                       r"nebraska|nevada|new \w+|north \w+|ohio|oklahoma|oregon|pennsylvania|rhode island|"
                       r"south \w+|tennessee|texas|utah|vermont|virginia|washington|west virginia|wyoming)\b"), re.I)

BIZ_STRICT = re.compile(r"\b(small business\w*|entrepreneur\w*|start-?ups?|self-employ\w*|business owners?|"
                        r"boots to business|business development)\b", re.I)
# programs that are for someone other than the user (a veteran founder): spouses, women-only, homeless services, homes
NOT_OWNER = re.compile(r"\b(spouses?|women|homeless|cemeter\w*|burial|legacy grants?|home construction|"
                     r"state veterans homes?|per diem|reintegration)\b", re.I)
# a link on a program page counts only when its own text names the program kind (not "Veterans Day breakfast")
PROGRAM = re.compile(r"\b(business\w*|entrepreneur\w*|grants?|loans?|micro-?loans?|funds?|funding|programs?|"
                     r"training|coaching|cohorts?|accelerator|incubator|self-employ\w*|start-?ups?|boots to business|"
                     r"capital|certification)\b", re.I)
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                      "dec"], start=1)}
DATE_WORDS = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+(\d{1,2}),?\s+(20\d\d)\b",
                        re.I)
DATE_NUM = re.compile(r"\b(\d{1,2})/(\d{1,2})/(20\d\d)\b")
DUE_NEAR = re.compile(r"(deadline|due|apply by|applications? (?:close|closes|are due)|closes?|submit by)\W{0,3}"
                      r"(?:on|is|by)?\W{0,3}(.{0,40})", re.I | re.S)
LINK = re.compile(r"<a\b[^>]*\bhref\s*=\s*[\"']([^\"'#]+)[\"'][^>]*>(.*?)</a>", re.I | re.S)
TAGS = re.compile(r"<[^>]+>")
SCRIPTS = re.compile(r"<(script|style|noscript)\b.*?</\1>", re.I | re.S)

Fetch = Callable[[str], Awaitable[str]]
Post = Callable[[str, dict[str, Any]], Awaitable[Any]]
VOICE = re.compile(r"\b(any|new|which|what)\b.*\b(programs?|grants?)\b.*\b(business|coaching|veteran|me)\b|"
                   r"\bprogram radar\b|\bgrant radar\b", re.I)


# ---------------------------------------------------------------------- matching (pure)
def _id(item: dict[str, Any]) -> str:
    raw = (f"{str(item.get('url') or '').strip().lower()}|{' '.join(str(item.get('title') or '').lower().split())}"
           f"|{item.get('deadline') or ''}")
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def fits(item: dict[str, Any]) -> bool:
    """Veteran + business, not for someone else (spouses, homeless services, cemeteries), not another state only.
    A strict item (a Grants.gov hit, where everything is a "grant") must name the business itself."""
    text = f"{item.get('title', '')} {item.get('summary', '')}"
    biz = (BIZ_STRICT.search(str(item.get("title") or "")) if item.get("strict") else BIZ.search(text))
    return bool(FIT.search(text) and biz and not PLACE_OUT.search(text)
                and not NOT_OWNER.search(str(item.get("title") or "")))


def _deadline(item: dict[str, Any]) -> date | None:
    try:
        return date.fromisoformat(str(item.get("deadline"))) if item.get("deadline") else None
    except ValueError:
        return None


def one_line(item: dict[str, Any], today: date) -> str:
    who = str(item.get("source") or "").strip()
    title = " ".join(str(item.get("title") or "").split())[:100]
    d = _deadline(item)
    when = ""
    if d is not None:
        left = (d - today).days
        when = f", due {d:%b} {d.day} ({left} day{'s' if left != 1 else ''})" if left >= 0 else ""
    else:
        when = ", rolling (no deadline listed)"
    return f"{who + ': ' if who else ''}{title}{when}."


def scan(items: list[dict[str, Any]], seen: set[str], today: date) -> list[dict[str, Any]]:
    """New matches: fit the user, not seen before, carry a source URL, and not past their deadline. Soonest due first."""
    out = []
    ids: set[str] = set()
    for it in items:
        if not isinstance(it, dict) or not str(it.get("url") or "").startswith("http") or not it.get("title"):
            continue
        d = _deadline(it)
        if d is not None and d < today:
            continue
        key = _id(it)
        if not fits(it) or key in seen or key in ids:
            continue
        ids.add(key)
        out.append({**it, "id": key, "line": one_line(it, today)})
    return sorted(out, key=lambda x: (_deadline(x) or date.max, x["line"]))


# ---------------------------------------------------------------------- parsing fetched pages (pure)
def _clean(s: str) -> str:
    return " ".join(_html.unescape(_html.unescape(TAGS.sub(" ", s))).split())


def parse_date(text: str) -> date | None:
    try:
        m = DATE_WORDS.search(text)
        if m:
            return date(int(m.group(3)), MONTHS[m.group(1).lower()[:3]], int(m.group(2)))
        m = DATE_NUM.search(text)
        if m:
            return date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
    except ValueError:
        return None
    return None


def stated_deadline(text: str) -> date | None:
    """A deadline only when the text says so ("apply by Jan 15, 2027"); a bare date (an event, a post) isn't one."""
    for m in DUE_NEAR.finditer(text):
        d = parse_date(m.group(2))
        if d is not None:
            return d
    return None


def grants_gov_items(data: Any) -> list[dict[str, Any]]:
    """Listings from a Grants.gov search2 reply."""
    hits = (((data or {}).get("data") or {}).get("oppHits") or []) if isinstance(data, dict) else []
    out = []
    for h in hits:
        if not isinstance(h, dict) or not h.get("id") or not h.get("title"):
            continue
        close = parse_date(str(h.get("closeDate") or ""))
        out.append({"source": "Grants.gov", "title": _clean(str(h["title"]))[:160],
                    "summary": f"{_clean(str(h.get('agency') or ''))} ({h.get('oppStatus') or 'posted'})",
                    "url": GRANTS_GOV_DETAIL.format(id=h["id"]), "strict": True,
                    "deadline": close.isoformat() if close else None})
    return out


def page_items(page: dict[str, str], body: str) -> list[dict[str, Any]]:
    """Each link on a program page whose text names veterans, with a deadline only if one is stated beside it."""
    body = SCRIPTS.sub(" ", body)
    out: list[dict[str, Any]] = []
    for m in LINK.finditer(body):
        title = _clean(m.group(2)).rstrip(" .:;,")
        if not (6 <= len(title) <= 140) or not FIT.search(title) or not PROGRAM.search(title):
            continue
        href = m.group(1).strip()
        if href.lower().startswith(("mailto:", "tel:", "javascript:")):
            continue
        following = LINK.search(body, m.end())  # the next listing's deadline is its own
        stop = min(m.end() + 800, following.start() if following else len(body))
        after = _clean(body[m.end():stop])[:300]
        d = stated_deadline(after)
        out.append({"source": page["source"], "title": title, "summary": page["about"],
                    "url": urljoin(page["url"], href), "deadline": d.isoformat() if d else None})
    return out


# ---------------------------------------------------------------------- the network (only in production)
async def http_get(url: str) -> str:
    import aiohttp

    timeout = aiohttp.ClientTimeout(total=30)
    async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": UA}) as session:
        async with session.get(url) as resp:
            if resp.status != 200:
                raise RuntimeError(f"HTTP {resp.status}")
            return await resp.text()


async def http_post_json(url: str, payload: dict[str, Any]) -> Any:
    import aiohttp

    timeout = aiohttp.ClientTimeout(total=30)
    async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": UA}) as session:
        async with session.post(url, json=payload) as resp:
            if resp.status != 200:
                raise RuntimeError(f"HTTP {resp.status}")
            return await resp.json(content_type=None)


class ProgramRadar:
    def __init__(self, db: Any, clock: Any, notify: Callable[[str], Awaitable[Any]] | None = None,
                 fetch: Fetch | None = None, post: Post | None = None) -> None:
        self.db = db
        self.clock = clock
        self.notify = notify
        self.fetch: Fetch = fetch or http_get
        self.post: Post = post or http_post_json
        self._task: asyncio.Task[Any] | None = None

    # ------------------------------------------------------------------ memory
    def seen(self) -> set[str]:
        try:
            data = json.loads(self.db.get_setting(KEY, "[]") or "[]")
        except ValueError:
            return set()
        return {str(x) for x in data} if isinstance(data, list) else set()

    def take(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The new matches in this batch, remembered so the same listing is never said twice."""
        new = scan(items, self.seen(), self.clock.now().date())
        if new:
            kept = list(self.seen()) + [n["id"] for n in new]
            self.db.set_setting(KEY, json.dumps(kept[-KEEP:]))
        return new

    def state(self) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(STATE_KEY, "{}") or "{}")
        except ValueError:
            data = {}
        return data if isinstance(data, dict) else {}

    # ------------------------------------------------------------------ checking
    async def _gather(self) -> tuple[list[dict[str, Any]], dict[str, str], list[str]]:
        items: list[dict[str, Any]] = []
        errors: dict[str, str] = {}
        watched = ["Grants.gov"]
        try:
            items += grants_gov_items(await self.post(GRANTS_GOV, dict(GRANTS_QUERY)))
        except Exception as exc:  # noqa: BLE001 - waits for next week
            errors["Grants.gov"] = f"{type(exc).__name__}: {str(exc)[:120]}"
        for page in PAGES:
            watched.append(page["source"])
            try:
                items += page_items(page, await self.fetch(page["url"]))
            except Exception as exc:  # noqa: BLE001
                errors[page["source"]] = f"{type(exc).__name__}: {str(exc)[:120]}"
        return items, errors, watched

    async def check(self) -> dict[str, Any]:
        """One pass over every source. The first ever pass only learns; later passes push new matches once."""
        items, errors, watched = await self._gather()
        if watched and len(errors) >= len(watched):  # nothing answered: keep the old date and look again soon
            self.db.set_setting(STATE_KEY, json.dumps({**self.state(), "errors": errors}, default=str))
            return {**self.status(), "new": [], "pushed": False, "unreachable": True}
        state = self.state()
        first = not state.get("last_check")
        today = self.clock.now().date()
        new = self.take(items)
        current = scan(items, set(), today)
        stamp = today.isoformat()
        recent = [{"line": n["line"], "url": n["url"], "source": n.get("source"), "title": n["title"],
                   "deadline": n.get("deadline"), "found": stamp} for n in new]
        recent += [r for r in state.get("recent", []) if isinstance(r, dict)]
        state.update({"last_check": self.clock.now().isoformat(timespec="minutes"), "watched": watched,
                      "errors": errors, "current": current[:40], "recent": recent[:30], "first_pass": first})
        pushed = False
        if new and not first and self.notify is not None:
            more = f" ({len(new) - 1} more: ask me about programs)" if len(new) > 1 else ""
            try:
                await self.notify(f"Program radar: {new[0]['line']}{more} {new[0]['url']}")
                pushed = True
            except Exception:  # noqa: BLE001 - it's still on Today and in the tool
                log.exception("telling the user about a new program failed")
        self.db.set_setting(STATE_KEY, json.dumps(state, default=str))
        return {**self.status(), "new": [n["line"] for n in new], "pushed": pushed}

    # ------------------------------------------------------------------ reading
    def _recent(self) -> list[dict[str, Any]]:
        """New matches found in the last week that aren't past due, soonest deadline first."""
        today = self.clock.now().date()
        out = []
        for r in self.state().get("recent", []):
            try:
                found = date.fromisoformat(str(r.get("found")))
            except ValueError:
                continue
            d = _deadline(r)
            if (today - found).days > RECENT_DAYS or (d is not None and d < today):
                continue
            out.append({**r, "line": one_line(r, today)})
        return sorted(out, key=lambda x: (_deadline(x) or date.max, x["line"]))

    def status(self) -> dict[str, Any]:
        s = self.state()
        today = self.clock.now().date()
        current = [{**c, "line": one_line(c, today)} for c in s.get("current", [])
                   if isinstance(c, dict) and not ((_deadline(c) or date.max) < today)]
        return {"last_check": s.get("last_check"), "watched": s.get("watched", []), "errors": s.get("errors", {}),
                "new_this_week": [r["line"] for r in self._recent()], "current": [c["line"] for c in current],
                "links": {c["line"]: c["url"] for c in current}, "every_days": INTERVAL_S // 86400}

    def heads_up(self) -> list[dict[str, Any]]:
        """Today: at most two new matches from this week, the soonest deadline first."""
        today = self.clock.now().date()
        out = []
        for r in self._recent()[:2]:
            d = _deadline(r)
            soon = d is not None and (d - today).days <= 14
            text = f"New for Acme Coaching: {r['line'].rstrip('.')}"
            out.append({"key": f"program:{_id(r)}", "kind": "program", "icon": "spark", "tone": "",
                        "text": text, "short": text.split(", due")[0].split(", rolling")[0],
                        "urgent": False, "rank": 4 if soon else 7, "say": f"Heads up: {text}.", "url": r.get("url")})
        return out

    def answer(self, text: str) -> str | None:
        """ "Any new programs for the business?": instant, from the last check, no model call."""
        if not VOICE.search(str(text or "")):
            return None
        s = self.status()
        if not s["last_check"]:
            return (L("The program radar hasn't run its first check yet; it reads Grants.gov, SBA, VBOC, MSBC, SEDC "
                    "and VA VR&E once a week."))
        new = s["new_this_week"]
        head = f"{len(new)} new this week: " + " ".join(new[:3]) if new else "Nothing new this week."
        cur = [c for c in s["current"] if c not in new]
        tail = f" Still open from earlier: {len(cur)}, the soonest {cur[0]}" if cur else ""
        fails = f" Couldn't read {', '.join(s['errors'])} this time." if s["errors"] else ""
        return f"{head}{tail}{fails}"

    # ------------------------------------------------------------------ the loop
    def _first_wait(self, default: float) -> float:
        last = self.state().get("last_check")
        if not last:
            return default
        try:
            since = (self.clock.now() - datetime.fromisoformat(str(last))).total_seconds()
        except (TypeError, ValueError):
            return default
        return max(default, INTERVAL_S - since)  # a restart doesn't re-check before the week is up

    async def _loop(self, first: float, interval: float) -> None:
        await asyncio.sleep(self._first_wait(first))
        while True:
            started = time.monotonic()
            wait = interval
            try:
                if (await self.check()).get("unreachable"):
                    wait = min(interval, 3600.0)
            except Exception:  # noqa: BLE001
                log.exception("program radar check failed")
            await asyncio.sleep(max(60.0, wait - (time.monotonic() - started)))

    def start(self, first: float = FIRST_CHECK_S, interval: float = INTERVAL_S) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._loop(first, interval), name="programradar")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None


def register_programradar_tools(registry: Any, radar: ProgramRadar) -> None:
    from ..skills.registry import Tool, obj_schema

    async def program_radar(a: dict[str, Any], c: Any) -> Any:
        out = await radar.check() if a.get("check_now") else radar.status()
        return {**out, "note": L("Free weekly page checks (Grants.gov, SBA, VBOC, MSBC, SEDC, VA VR&E), no model "
                               "calls. Every line is a fetched listing with its link; say it plainly, don't add "
                               "programs or deadlines from memory, and don't say the user qualifies (the program "
                               "decides). The user applies himself.")}

    registry.register(Tool(
        "program_radar", L("Veteran-entrepreneur grants and programs that fit Acme Coaching (Grants.gov, SBA, "
        "VBOC, MSBC, SEDC, VA VR&E self-employment), checked weekly: new matches this week, what's still open, "
        "each with its deadline and link. check_now runs a check now."),
        obj_schema({"check_now": {"type": "boolean"}}), program_radar, category="info", timeout_s=120))
