"""The Basil roadmap (BACKLOG.md) as data for the HUD, plus the user's stars and the overnight run log.

BACKLOG.md stays the source of truth: Claude edits it, the user reads it in Basil → Roadmap and stars what he
wants next. Stars live in the settings table (never in the file), so editing the list never loses them;
an item's id is its section number plus a slug of its name.

Items may carry a kind before the name: `[BUILD]`, `[RESEARCH]` or `[AUDIT]` (no tag means a build). The
overnight runs (see the protocol in BACKLOG.md) log each run as a heading in CHANGELOG_AUTO.md, which the HUD
shows as "Latest work", and `pick_next` is the order they work in.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from datetime import date, datetime, timedelta

from .second_person import to_you
from pathlib import Path
from typing import Any, Iterable

ITEM = re.compile(r"^- \[(?P<mark>[ x~])\] (?P<rest>.+)$")
KIND = re.compile(r"^\[(?P<kind>BUILD|RESEARCH|AUDIT)\]\s*")
NAME = re.compile(r"^(?:\*\*|~~)(?P<name>.+?)(?:\*\*|~~):?\s*(?P<desc>.*)$")  # **name** or ~~dropped name~~
TAGS = re.compile(r"\{(?P<effort>[SML]),\s*(?P<when>NOW|DEC|Q1|LATER)\}")
LINK = re.compile(r"\[(?P<label>[^\]]+)\]\((?P<url>https?://[^)\s]+)\)")
SECTION = re.compile(r"^## (?P<n>\d+)\. (?P<title>.+)$")
RUN = re.compile(r"^### (?P<at>\d{4}-\d{2}-\d{2} \d{2}:\d{2}) · (?P<kind>BUILD|RESEARCH|AUDIT) · (?P<name>.+?) "
                 r"\((?P<id>[a-z0-9-]+)\) · (?P<result>shipped|failed|partial)\s*$")
STARS_KEY = "roadmap.stars"

WHEN_ORDER = {"NOW": 0, "DEC": 1, "Q1": 2, "LATER": 3}
KIND_ORDER = {"audit": 0, "build": 1, "research": 2}  # safety checks first, research when it's due
EFFORT_ORDER = {"S": 0, "M": 1, "L": 2}
BUILDS_PER_RESEARCH = 3
STALLED_SLICES = 4  # an item still open after this many partial slices has stalled: re-scope it, don't repeat it


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60]


def _item(section_n: int, mark: str, rest: str, line: int = 0) -> dict[str, Any]:
    tags = TAGS.search(rest)
    sources = [{"label": s["label"], "url": s["url"]} for s in LINK.finditer(rest)]
    # the description is what comes before the tags; source links after them are kept as links
    head = rest[:tags.start()] if tags else LINK.sub("", rest)
    head = re.sub(r"\s*★+\s*", " ", LINK.sub(lambda s: s["label"], head)).strip(" ·")
    km = KIND.match(head)
    if km:
        head = head[km.end():]
    nm = NAME.match(head)
    name = (nm["name"] if nm else head[:80]).replace("~~", "")
    desc = (nm["desc"] if nm else "").strip().rstrip(" ·")
    return {"id": f"{section_n}-{_slug(name)}", "name": name, "desc": desc, "kind": km["kind"].lower() if km else "build",
            "done": mark == "x", "dropped": mark == "~",
            "effort": tags["effort"] if tags else "", "when": tags["when"] if tags else "",
            "stars": rest.count("★"), "sources": sources, "section": section_n, "line": line}


def parse(text: str) -> list[dict[str, Any]]:
    """Numbered sections and their items. Lines in an unnumbered section (an appendix) are skipped."""
    sections: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    pending: list[tuple[str, list[str], int]] = []  # (mark, lines, line number) for items in the current section

    def flush() -> None:
        if current is not None:
            current["items"] += [_item(current["n"], mark, " ".join(lines), n) for mark, lines, n in pending]
        pending.clear()

    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip()
        m = SECTION.match(line)
        if m or line.startswith("## "):
            flush()
            current = {"n": int(m["n"]), "title": m["title"].strip(), "items": []} if m else None
            if current is not None:
                sections.append(current)
            continue  # an unnumbered section ends the list until the next numbered one
        if current is None:
            continue
        m = ITEM.match(line)
        if m:
            pending.append((m["mark"], [m["rest"]], lineno))
        elif pending and raw.startswith("  ") and line.strip():  # wrapped continuation line
            pending[-1][1].append(line.strip())
    flush()
    return sections


def parse_runs(text: str) -> list[dict[str, Any]]:
    """Run headings from CHANGELOG_AUTO.md, newest first, each with the plain sentence written under it."""
    lines = text.splitlines()
    out: list[dict[str, Any]] = []
    for n, line in enumerate(lines):
        m = RUN.match(line.strip())
        if not m:
            continue
        summary = ""
        for nxt in lines[n + 1:n + 4]:
            if nxt.startswith("#"):
                break
            if nxt.strip() and not nxt.lstrip().startswith("- "):
                summary = nxt.strip()
                break
        body = []
        for nxt in lines[n + 1:n + 12]:
            if nxt.startswith("### "):
                break
            body.append(nxt)
        # an entry that changed no code (it only marked the item as waiting on the user) says so in its body; a live fix
        # logged "Snapshot: none" whose Files line names real files did build something
        files = files_field(body)
        nothing_built = bool(NOTHING_BUILT.search("\n".join(body))) and not made_something(files)
        demo = next((d.group("phrase").strip().strip('"“”').strip() for d in map(DEMO.match, body) if d), "")
        out.append({**m.groupdict(), "summary": summary, "nothing_built": nothing_built,
                    "demo": demo if safe_demo(demo) else ""})
    return sorted(out, key=lambda r: r["at"], reverse=True)


# "- Try: "Basil, plan my week"": the phrase the morning reveal runs as a live demo of the item
DEMO = re.compile(r"^\s*- Try:\s*(?P<phrase>.+?)\s*$")
# a demo never touches locks, doors, the garage, the alarm, money or messages, whatever the changelog says
_UNSAFE_DEMO = re.compile(r"\b(unlock|lock|door|garage|alarm|disarm|arm|open|send|email|text|message|pay|buy|"
                          r"order|delete|remove|cancel|forget|post|call)\b", re.I)


def safe_demo(phrase: str) -> bool:
    """A demo phrase is short, read-only in spirit, and names nothing that could unlock, open, send or spend."""
    p = (phrase or "").strip()
    return bool(p) and len(p) <= 120 and not _UNSAFE_DEMO.search(p)


def _rank(item: dict[str, Any]) -> tuple:
    return (WHEN_ORDER.get(item["when"], 4), -item["stars"], KIND_ORDER.get(item["kind"], 1),
            EFFORT_ORDER.get(item["effort"], 1), item["section"], item["line"])


EVERY_NIGHT = "(every night)"  # a recurring item: open again each night, whatever its mark


def night_of(moment: datetime) -> date:
    """The night a moment belongs to: 9 PM Nov 27, 3 AM Nov 28 and 2 PM Nov 28 are all the night of Nov 27.
    A night turns over at 9 PM, so daytime runs don't use up the coming night's review and vision round."""
    return (moment - timedelta(hours=OVERNIGHT_START_HOUR)).date()


def _run_night(run: dict[str, Any]) -> date | None:
    try:
        return night_of(datetime.strptime(str(run.get("at")), "%Y-%m-%d %H:%M"))
    except ValueError:
        return None


def pick_next(sections: list[dict[str, Any]], starred: Iterable[str] = (), runs: Iterable[dict[str, Any]] = (),
              skip: Iterable[str] = (), now: datetime | None = None) -> tuple[dict[str, Any] | None, str]:
    """The item the next overnight run should do, and why.

    Each night opens with the items marked "(every night)": the nightly review (last night's runs, then the
    backlog and protocol fixed) and the vision round (Basil re-reads the vision and writes the night's
    ambitious batch); then the picks it tagged "(vision <tonight>)"; then the user's starred items; then any other
    item a run left half-built. Within each of those, a half-built item goes first (finish what's started), until
    it has taken four slices without shipping and the review re-scopes it. Then a research round once three
    builds have shipped since the last one (or when no near-term
    builds are left), so the queue never runs dry; then everything else by when it's needed (NOW → DEC → Q1 →
    LATER), stars, audits before builds, smaller first. An item that failed twice, or one marked
    "(needs the user: …)" in its description, waits for the user.
    """
    runs = list(runs)
    failed = Counter(r["id"] for r in runs if r.get("result") == "failed")
    skipped = set(skip)
    tonight = night_of(now or datetime.now())
    done_tonight = {r["id"] for r in runs if r.get("result") in ("shipped", "partial") and _run_night(r) == tonight}
    nightly = [i for s in sections for i in s["items"]
               if EVERY_NIGHT in i["desc"].lower() and not i["dropped"] and i["id"] not in skipped
               and i["id"] not in done_tonight]
    if nightly:
        best = sorted(nightly, key=_rank)[0]
        if best["kind"] == "audit":
            return best, "every night opens with the review of last night"
        if "vision" in best["name"].lower():
            return best, "every night opens with the vision round"
        return best, f"every night: {best['name']}"
    # an item marked "(needs the user: …)" waits for him: a decision, a password, hardware that isn't here yet
    open_items = [i for s in sections for i in s["items"]
                  if not i["done"] and not i["dropped"] and i["id"] not in skipped and failed[i["id"]] < 2
                  and not re.search(r"\(needs [^:)]{2,20}:", i["desc"], re.I) and EVERY_NIGHT not in i["desc"].lower()]
    if not open_items:
        return None, "nothing open"
    # finish what's started: an item a run left half-built (its latest entry a slice that built something) goes
    # first within its band, until it has taken STALLED_SLICES slices without shipping (the review re-scopes it)
    latest: dict[str, dict[str, Any]] = {}
    slices: Counter = Counter()
    for r in runs:  # newest first
        latest.setdefault(r["id"], r)
        if r.get("result") == "partial" and not r.get("nothing_built"):
            slices[r["id"]] += 1

    def half_built(i: dict[str, Any]) -> bool:
        last = latest.get(i["id"]) or {}
        return last.get("result") == "partial" and not last.get("nothing_built") and slices[i["id"]] < STALLED_SLICES

    def first(pool: Iterable[dict[str, Any]]) -> dict[str, Any] | None:
        return min(pool, key=lambda i: (not half_built(i), _rank(i)), default=None)

    def why(reason: str, item: dict[str, Any]) -> str:
        n = slices[item["id"]]
        started = f"finish what's started ({n} slice{'' if n == 1 else 's'} so far)"
        return (f"{reason}; {started}" if reason else started) if half_built(item) else reason

    tag = f"(vision {tonight.isoformat()})"
    pick = first(i for i in open_items if tag in i["desc"].lower())
    if pick:
        return pick, why("tonight's vision pick", pick)
    stars = set(starred)
    # Basil's own suggestions wait for the user's star; only then are they built
    open_items = [i for i in open_items if "(suggested by basil)" not in i["desc"].lower() or i["id"] in stars]
    if not open_items:
        return None, "nothing open"
    pick = first(i for i in open_items if i["id"] in stars)
    if pick:
        return pick, why("the user starred it", pick)
    pick = first(i for i in open_items if half_built(i))
    if pick:
        return pick, why("", pick)
    research = sorted((i for i in open_items if i["kind"] == "research"), key=_rank)
    builds_since = 0
    for r in runs:  # newest first
        if r.get("kind") == "RESEARCH" and r.get("result") == "shipped":
            break
        if r.get("kind") == "BUILD" and r.get("result") == "shipped":
            builds_since += 1
    near_builds = [i for i in open_items if i["kind"] != "research" and i["when"] in ("NOW", "DEC")]
    if research and (builds_since >= BUILDS_PER_RESEARCH or not near_builds):
        why = (f"research round due after {builds_since} builds" if builds_since >= BUILDS_PER_RESEARCH
               else "no near-term builds left, so research refills the queue")
        return research[0], why
    best = min(open_items, key=_rank)
    return best, "highest priority open item"


ITEM_ID = re.compile(r"\d{1,2}-[a-z0-9-]{1,150}")  # what parse() makes: section number, then the name's slug
STARS_MAX = 400
OVERNIGHT_SEEN = "overnight.seen_through"
NOT_STARTED = re.compile(r"\s*(not started|waiting on you)\b", re.I)  # a "partial" that only marked it as needing the user
NOTHING_BUILT = re.compile(r"no code change|snapshot:\s*none", re.I)  # ...or one whose body says nothing was built
# a file name in a Files line: a path with a real extension (so "e.g." or "a.m." in the prose around it don't count)
_FILE_NAME = re.compile(r"[\w./\\-]+\.(?:py|pyi|tsx?|jsx?|mjs|cjs|css|md|json|html?|ps1|psm1|bat|cmd|sh|toml|txt|ya?ml|"
                        r"ini|cfg|kts?|java|xml|svg|png|jpe?g|webp|gif|lock|sql)\b", re.I)
_BOOKKEEPING = ("backlog.md", "changelog_auto.md")  # marking an item as waiting on the user touches only these


def files_field(body: list[str]) -> str:
    """An entry's "- Files:" line plus the indented sub-bullets under it (a long list is written one file a line)."""
    at = next((n for n, line in enumerate(body) if line.lstrip().startswith("- Files:")), None)
    if at is None:
        return ""
    lines = [body[at].strip()]
    for line in body[at + 1:]:
        if not line[:1].isspace():  # the next field ("- Tests:") or the end of the entry
            break
        lines.append(line.strip())
    return " ".join(lines)


def made_something(files_line: str) -> bool:
    """True when an entry's "- Files:" field names a file other than the backlog and the changelog."""
    listed = files_line.split(":", 1)[1] if ":" in files_line else ""
    return any(not f.lower().endswith(_BOOKKEEPING) for f in (m.group(0) for m in _FILE_NAME.finditer(listed)))
# a summary that describes a slice of the work, not the thing itself
SLICE_TALK = re.compile(r"\s*((first|second|third|final|last|next)\s+slice|the\s+\w+\s+half\b|(this\s+)?finishes\b"
                        r"|the\s+rest\b|rest\s+of\b)", re.I)
OVERNIGHT_START_HOUR = 21  # the overnight builder starts at 9 PM (BACKLOG.md protocol)
# where "try it" goes, by words in the item's name or id (first match wins); the HUD's tab names
TRY_TABS = [
    (re.compile(r"notic|memor|learn", re.I), "Memory"),
    (re.compile(r"character|personality|wit|persona|mood|friend|\bus\b", re.I), "Us"),
    (re.compile(r"ticker|chat|caption|orb|voice|wake", re.I), "Activity"),
    (re.compile(r"health|sleep|garmin|recovery|training", re.I), "Health"),
    (re.compile(r"house|home|lock|garage|camera|floorplan", re.I), "Home"),
    (re.compile(r"roadmap|overnight|backlog", re.I), "Roadmap"),
    (re.compile(r"inbox|mail|email", re.I), "Inbox"),
    (re.compile(r"plan|fresh start|burndown", re.I), "Fresh start"),
]


_DEBRIEF_ASK = re.compile(
    r"(what did you (build|do|make|ship|work on|get done)( last night| overnight| while i (was asleep|slept))?"
    r"|what ?s new( since last night| overnight)?|what is new( since last night| overnight)?"
    r"|(give me (the|a) |the |morning )?debrief( me)?|what happened (last night|overnight))")


def is_debrief_request(text: str) -> bool:
    """'Basil, what did you build last night?', 'debrief me', 'what's new?': the morning debrief, offline."""
    t = re.sub(r"\s+", " ", re.sub(r"[^a-z ]", " ", text.lower().replace("'", ""))).strip()
    t = re.sub(r"^(hey |ok |okay )?basil ", "", t)
    return bool(_DEBRIEF_ASK.fullmatch(t))


def _what_it_is(summary: str) -> str:
    """Drop a leading "First slice:" when every summary of the item talks in slices; the rest says what it is."""
    head, sep, rest = summary.partition(": ")
    if sep and SLICE_TALK.match(head) and len(head) <= 40 and rest.strip():
        return rest[:1].upper() + rest[1:]
    return summary


# the morning card's groups, checked in this order on the item's name and id; anything else is "Today"
AREA_ORDER = ["Today", "Voice", "Basil", "House", "Health", "Plan", "Inbox", "Systems"]
AREAS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bvoice\b|spoken|\bspeak|wake word|\bmic\b|caption|read me|show me|how long since|find a number|"
                r"free time|hold time|\bpin\b|\bundo\b|debrief|barge|what fits|\bsay\b|\bchat\b|follow-up window|"
                r"screenshots? to basil", re.I), "Voice"),
    (re.compile(r"system|token|secret|snapshot|backup|\berrors?\b|power|battery|badge|service|vitals|startup|audit|"
                r"budget|\bcost|model|security|\bgate\b|\bscan\b|local brain|brain that lives|self-maintenance|"
                r"batch api|checks that|offline|\bspend\b|no trading|roadmap|backlog|night history", re.I), "Systems"),
    (re.compile(r"\bhouse\b|\bhome\b|\blocks?\b|garage|camera|\blights?\b|thermostat|zigbee|sensor|floorplan|\brooms?\b|"
                r"station|wall (?:display|tablet)|kiosk|\bdoor|presence|away mode|frigate|reolink|\bpoe\b", re.I), "House"),
    (re.compile(r"health|sleep|garmin|recovery|\btrain|\blifts?\b|\bgym\b|workout|readiness|meditat|habit|\bpain\b|"
                r"bedtime|watch-off", re.I), "Health"),
    (re.compile(r"\bplan\b|fresh start|school board|candidac|signature|clerk|\bllc\b|coursework|course calendar|"
                r"assignment|\bweek\b|focus|milestone|capacity|session prep|client|board meeting|voter|volunteer|"
                r"supporter|forms checklist|license|compliance|\btax\b|\bva\b|two-minute|make it smaller|overwhelm|"
                r"brain dump|dated records|launch list|arrival at", re.I), "Plan"),
    (re.compile(r"inbox|e-?mail|\bmail\b|gmail|package|usps|amazon|\breply|draft|outreach|unsubscribe|shipment",
                re.I), "Inbox"),
    (re.compile(r"character|personality|noticed|decision log|pending questions|how we've been|\bmood\b|anniversar|"
                r"learned today|aside|search everything|promises|pick up where|your people|gift|\bus\b", re.I), "Basil"),
]


def area_of(run: dict[str, Any]) -> str:
    text = f"{run.get('name', '')} {str(run.get('id', '')).replace('-', ' ')}"
    for pattern, area in AREAS:
        if pattern.search(text):
            return area
    return "Today"


def try_tab(run: dict[str, Any]) -> str:
    text = f"{run.get('name', '')} {run.get('id', '')}".replace("-", " ")
    for pattern, tab in TRY_TABS:
        if pattern.search(text):
            return tab
    return "Today"


class Roadmap:
    def __init__(self, path: Path, db: Any, changelog: Path | None = None) -> None:
        self.path = Path(path)
        self.db = db
        self.changelog = Path(changelog) if changelog else self.path.with_name("CHANGELOG_AUTO.md")
        self._parsed: dict[Path, tuple[tuple[int, int], list[dict[str, Any]]]] = {}

    def _read(self, path: Path, parser: Any) -> list[dict[str, Any]]:
        """The file parsed, again only when it has changed: the changelog is large and grows every night. The
        result is shared, so callers copy before they change anything."""
        try:
            stat = path.stat()
        except FileNotFoundError:
            return []
        stamp = (stat.st_mtime_ns, stat.st_size)
        hit = self._parsed.get(path)
        if hit is None or hit[0] != stamp:
            hit = self._parsed[path] = (stamp, parser(path.read_text(encoding="utf-8")))
        return hit[1]

    def starred(self) -> list[str]:
        try:
            return list(json.loads(self.db.get_setting(STARS_KEY, "[]") or "[]"))
        except json.JSONDecodeError:
            return []

    def star(self, item_id: str, on: bool) -> list[str]:
        if not ITEM_ID.fullmatch(item_id or ""):
            raise ValueError("not a roadmap item id")  # a stray value must never push the user's real stars out
        stars = [s for s in self.starred() if s != item_id]
        if on:
            stars.insert(0, item_id)
        # room for every item: a cap of 50 let one batch of new stars silently drop the ones the user chose
        self.db.set_setting(STARS_KEY, json.dumps(stars[:STARS_MAX]))
        return stars

    def runs(self, limit: int = 5) -> list[dict[str, Any]]:
        return [dict(r) for r in self._read(self.changelog, parse_runs)[:limit]]

    def demo_for(self, item_id: str) -> str:
        """The newest safe live-demo phrase logged for an item, or ''."""
        return next((r["demo"] for r in self.runs(limit=10_000) if r["id"] == item_id and r.get("demo")), "")

    def debrief_line(self, now: datetime, name: str = "friend", top: int = 3) -> str:
        """The morning debrief, said aloud: how much shipped overnight, the ones the user asked for first, what waits
        on him. The whole night counts, whether or not he has tapped "Got it" on the card. Empty when nothing
        shipped, so a "what's new?" can fall through to the brain."""
        night = self.overnight(now, include_seen=True)
        items, waiting = night["items"], night["waiting"]
        shipped = sum(1 for i in items if i["result"] == "shipped")
        if not shipped:
            return ""
        names = [i["name"].strip('"').replace(",", "") for i in items[:top]]  # a comma in a name reads as a list
        listed = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
        hello = f"Good morning, {name}." if 5 <= now.hour < 12 else f"{name}."
        wait = (f" {len(waiting)} {'thing is' if len(waiting) == 1 else 'things are'} waiting on you."
                if waiting else "")
        return (f"{hello} While you slept I shipped {shipped} upgrade{'' if shipped == 1 else 's'}. "
                f"The ones you asked for first: {listed}.{wait} The rest is in the roadmap.")

    def overnight(self, now: datetime, include_seen: bool = False) -> dict[str, Any]:
        """What the overnight runs shipped since the last 9 PM start that the user hasn't dismissed yet, newest
        first, each with where to try it. Failed runs are left out; partial ones say so."""
        start = now.replace(hour=OVERNIGHT_START_HOUR, minute=0, second=0, microsecond=0)
        if now < start:
            start -= timedelta(days=1)
        since = start.strftime("%Y-%m-%d %H:%M")
        seen = "" if include_seen else (self.db.get_setting(OVERNIGHT_SEEN, "") or "")
        items: list[dict[str, Any]] = []
        waiting: list[dict[str, Any]] = []
        latest_of: set[str] = set()
        # what the item is, in one line: its newest summary, unless that only talks about a slice ("Second slice
        # finishes it: ..."), in which case the night's newest one that describes the thing itself
        said: dict[str, list[str]] = {}
        for r in self.runs(limit=10_000):  # newest first
            if (r["at"] >= since and r["summary"] and r["result"] in ("shipped", "partial")
                    and not r.get("nothing_built")):
                said.setdefault(r["id"], []).append(r["summary"])
        about = {k: _what_it_is(next((s for s in v if not SLICE_TALK.match(s)), v[-1])) for k, v in said.items()}
        demos: dict[str, str] = {}  # the newest live-demo phrase any of the night's entries gave for each item
        for r in self.runs(limit=10_000):
            if r["at"] >= since and r.get("demo"):
                demos.setdefault(r["id"], r["demo"])
        # every entry, not the last few dozen: one night logs well over a hundred, and the morning card must
        # still show what shipped at 9 PM. Newest first, so an item's latest entry speaks for it: a slice
        # logged "partial" and then finished shows once, as shipped, and one that later failed drops out.
        # The every-night items (the review, the vision round) are Basil planning his work, not upgrades to try.
        nightly = self._nightly()
        for r in self.runs(limit=10_000):
            if r["at"] < since or r["id"] in latest_of or r["id"] in nightly:
                continue
            latest_of.add(r["id"])
            if r["at"] <= seen or r["result"] not in ("shipped", "partial"):
                continue
            if r["result"] == "partial" and (r.get("nothing_built") or NOT_STARTED.match(r["summary"] or "")):
                # nothing was built: the run only marked it as waiting on the user (hardware, a sign-in, a choice),
                # so it's a line at the foot of the card, not an "in progress" item to try
                waiting.append({"at": r["at"], "name": r["name"], "id": r["id"], "why": to_you(r["summary"])})
                continue
            items.append({"at": r["at"], "name": r["name"], "id": r["id"], "result": r["result"],
                          "summary": to_you(r["summary"]), "about": to_you(about.get(r["id"], r["summary"])),
                          "try": try_tab(r), "area": area_of(r), "demo": demos.get(r["id"], "")})
        # The card shows the first eight of a night's hundred: lead with what the user asked for most (his stars,
        # then the ★s on the item's line), not with whatever the last run happened to finish.
        weight = self._weights()
        items.sort(key=lambda i: -weight.get(i["id"], 0))  # stable: newest first within the same weight
        starred = set(self.starred())
        for i in items:
            i["starred"] = i["id"] in starred
        counts = {a: sum(1 for i in items if i["area"] == a) for a in AREA_ORDER}
        return {"items": items, "waiting": waiting, "latest": max((i["at"] for i in items + waiting), default=""),
                "areas": [{"area": a, "count": n} for a, n in counts.items() if n]}

    def nights(self, limit: int = 14) -> list[dict[str, Any]]:
        """Each past night's debrief from the changelog, newest first. A night runs from 9 PM until 9 PM the next
        day (the builder starts at 9), so every entry belongs to exactly one night, labelled by its evening."""
        groups: dict[str, list[dict[str, Any]]] = {}
        for r in self.runs(limit=100_000):
            try:
                at = datetime.strptime(r["at"], "%Y-%m-%d %H:%M")
            except ValueError:
                continue
            evening = (at if at.hour >= OVERNIGHT_START_HOUR else at - timedelta(days=1)).date()
            groups.setdefault(evening.isoformat(), []).append(r)
        weight = self._weights()
        starred = set(self.starred())
        nightly = self._nightly()
        out = []
        for night in sorted(groups, reverse=True)[:limit]:
            latest: dict[str, dict[str, Any]] = {}
            for r in groups[night]:  # newest first: an item's last word that night speaks for it
                latest.setdefault(r["id"], r)
            runs = list(latest.values())
            waiting = [r for r in runs if r["result"] == "partial"
                       and (r.get("nothing_built") or NOT_STARTED.match(r.get("summary") or ""))]
            built = [r for r in runs if r["result"] in ("shipped", "partial") and r not in waiting]
            work = [r for r in built if r["id"] not in nightly]  # the review and the vision round don't count
            shipped = [r for r in work if r["result"] == "shipped"]
            picks = sorted((r for r in shipped if r["id"] in starred), key=lambda r: -weight.get(r["id"], 0))[:3]
            day = datetime.fromisoformat(night)
            out.append({
                "night": night, "label": f"{day:%a %b} {day.day}", "shipped": len(shipped),
                "partial": len(work) - len(shipped), "failed": sum(1 for r in runs if r["result"] == "failed"),
                "picks": [r["name"] for r in picks], "waiting": [r["name"] for r in waiting],
                "items": [{"name": r["name"], "id": r["id"], "result": r["result"], "summary": to_you(r["summary"]),
                           "at": r["at"], "area": area_of(r)} for r in built],
            })
        return out

    def _nightly(self) -> set[str]:
        """Ids of the items marked "(every night)": the nightly review and the vision round."""
        return {i["id"] for s in self._read(self.path, parse) for i in s["items"]
                if EVERY_NIGHT in i["desc"].lower()}

    def _weights(self) -> dict[str, float]:
        starred = set(self.starred())
        # The user's star, then the ★s on the line, then the big (L) overhauls ahead of small items with as many ★s
        return {i["id"]: (10 if i["id"] in starred else 0) + i["stars"] + (0.5 if i["effort"] == "L" else 0)
                for s in self._read(self.path, parse) for i in s["items"]}

    def dismiss_overnight(self, through: str) -> str:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", through or ""):
            raise ValueError("through must be 'YYYY-MM-DD HH:MM'")
        self.db.set_setting(OVERNIGHT_SEEN, max(through, self.db.get_setting(OVERNIGHT_SEEN, "") or ""))
        return self.db.get_setting(OVERNIGHT_SEEN, "") or ""

    def snapshot(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {"sections": [], "starred": [], "open": 0, "done": 0, "runs": []}
        # copied: the page's fields are added to the items below
        sections = [{**s, "items": [dict(i) for i in s["items"]]} for s in self._read(self.path, parse)]
        starred = self.starred()
        known = {i["id"] for s in sections for i in s["items"]}
        # waiting on the user: an item whose latest run built nothing because it needs him (hardware, a sign-in, a choice)
        latest: dict[str, dict[str, Any]] = {}
        for r in self.runs(limit=10_000):  # newest first
            latest.setdefault(r["id"], r)
        needs = {k for k, r in latest.items() if r["result"] == "partial"
                 and (r.get("nothing_built") or NOT_STARTED.match(r.get("summary") or ""))}
        for s in sections:
            live = [i for i in s["items"] if not i["dropped"]]
            s["done"] = sum(1 for i in live if i["done"])
            s["total"] = len(live)
            for i in s["items"]:
                i["starred"] = i["id"] in starred
                i["needs_you"] = i["id"] in needs and not i["done"]
                i["desc"] = to_you(i["desc"])  # the backlog is written about the user; the page talks to him
        items = [i for s in sections for i in s["items"] if not i["dropped"]]
        return {"sections": sections, "starred": [x for x in starred if x in known],
                "open": sum(1 for i in items if not i["done"]), "done": sum(1 for i in items if i["done"]),
                "runs": [{**r, "summary": to_you(r.get("summary") or "")} for r in self.runs()]}
