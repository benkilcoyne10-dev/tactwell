"""Last night's overnight runs on one screen, for the nightly review (BACKLOG.md §22) that opens every night.

    .venv\\Scripts\\python.exe scripts\\night_review.py                  the last finished night
    .venv\\Scripts\\python.exe scripts\\night_review.py --night 2026-11-27

It reads CHANGELOG_AUTO.md, BACKLOG.md and the user's stars (read-only; nothing is written) and prints what the
review acts on: how the night went, quiet stretches where nothing was logged, items that stalled or failed,
test failures carried from entry to entry instead of fixed, tools that weren't there, restarts, what waits on
The user, entries Basil → Roadmap can't show, and the order the next runs will take.
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from basil.roadmap import (EVERY_NIGHT, RUN, STALLED_SLICES, made_something, parse,  # noqa: E402
                           parse_runs, pick_next)
from scripts.appllama_budget import SPENT  # noqa: E402

START = time(21, 0)  # the builder's first fire
LAST_WORK = time(6, 15)  # the 5:40 fire's run ends around here
QUIET_MIN = 45  # minutes with no entry while runs should be going back to back
PASSED = re.compile(r"(\d[\d,]*)\s+(?:Python\s+)?(?:tests\s+)?passed", re.I)
TEST_FILE = re.compile(r"tests/[\w/]+\.py(?:::\w+)?")
FAILED = re.compile(r"\b(\d+\s+failed|failed:|failures?\b|errors?\b|flak\w*)", re.I)
EXCUSE = re.compile(r"\b(external|flak\w*|unrelated|not (?:mine|this run's|touched)|didn't touch)\b", re.I)
TOOL_DOWN = re.compile(r"(Appllama|browser pane|in-app browser|WebSearch|WebFetch|permission check\w*|[\w-]+ MCP)"
                       r"[^.;]{0,60}?(not available|unavailable|wasn't available|isn't available|not connected|"
                       r"refused|blocked|stalled|needs re-?authoriz\w*)", re.I)
RESTART = re.compile(r"\brestart(?:ed|ing)?\b", re.I)
NO_RESTART = re.compile(r"\bno restart\b|\bwithout a restart\b|\bnot restarted\b", re.I)
NEEDS = re.compile(r"\(needs [^:)]{2,20}:\s*(?P<what>[^)]*)\)", re.I)  # "(needs <owner>: the box)": whoever the backlog names


def last_night(now: datetime) -> date:
    """The last night that has finished: at 9 PM Nov 29 or 2 AM Nov 30 that's the night of Nov 28; from 7 AM
    on Nov 30 it's the night of Nov 29."""
    return now.date() - timedelta(days=2 if now.hour < 7 else 1)


def entries(text: str) -> list[dict[str, Any]]:
    """Every changelog entry in file order (newest first) with its heading fields and its lines."""
    out: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for n, line in enumerate(text.splitlines(), 1):
        if line.startswith("### "):
            m = RUN.match(line.strip())
            current = {**m.groupdict(), "line": n, "body": []} if m else None
            if current is not None:
                out.append(current)
            continue
        if line.startswith(("# ", "## ")):
            current = None
        elif current is not None:
            current["body"].append(line)
    for e in out:
        e["when"] = datetime.strptime(e["at"], "%Y-%m-%d %H:%M")
        body = e["body"]
        e["summary"] = next((b.strip() for b in body if b.strip() and not b.lstrip().startswith("- ")), "")
        for key in ("Files", "Tests", "Snapshot", "Notes"):
            e[key.lower()] = next((b.split(":", 1)[1].strip() for b in body if b.lstrip().startswith(f"- {key}:")),
                                  None)
    return out


def unreadable(text: str) -> list[tuple[int, str]]:
    """Entry headings that next_task.py and Basil → Roadmap can't read (so the run never shows up there)."""
    bad = []
    for n, line in enumerate(text.splitlines(), 1):
        if re.match(r"^\s*###\s+\d{4}-\d{2}-\d{2}", line) and (line.startswith(" ") or not RUN.match(line.strip())):
            bad.append((n, line.strip()[:120]))
    return bad


def window(night: date) -> tuple[datetime, datetime]:
    return datetime.combine(night, START), datetime.combine(night + timedelta(days=1), LAST_WORK)


def quiet_stretches(times: list[datetime], night: date, minutes: int = QUIET_MIN) -> list[tuple[datetime, datetime]]:
    """Gaps of `minutes` or more between entries inside the builder's hours (from 9 PM, until the last fire's run
    should be done): a run that stalled, stopped early, or never started."""
    start, end = window(night)
    points = [start] + sorted(t for t in times if start <= t <= end) + [end]
    return [(a, b) for a, b in zip(points, points[1:]) if (b - a) >= timedelta(minutes=minutes)]


def _num(s: str) -> int:
    return int(s.replace(",", ""))


def review(changelog: str, backlog: str, night: date, stars: list[str] | None = None,
           now: datetime | None = None) -> dict[str, Any]:
    start, end = window(night)
    every = entries(changelog)
    tonight = sorted((e for e in every if start <= e["when"] < end), key=lambda e: e["when"])
    latest: dict[str, dict[str, Any]] = {}
    for e in tonight:
        latest[e["id"]] = e  # oldest first, so the night's last word on each item wins
    results = Counter(e["result"] for e in latest.values())
    counts = [_num(m.group(1)) for e in tonight for m in [PASSED.search(e["tests"] or "")] if m]
    suite = [c for c in counts if c >= 0.8 * max(counts)] if counts else []  # leave out runs of a few files

    sections = parse(backlog)
    items = {i["id"]: i for s in sections for i in s["items"]}
    open_ids = {k for k, i in items.items() if not i["done"] and not i["dropped"]}
    runs = parse_runs(changelog)  # newest first, with nothing_built
    slices = Counter(r["id"] for r in runs if r["result"] == "partial" and not r.get("nothing_built"))
    fails = Counter(r["id"] for r in runs if r["result"] == "failed")
    last_word = {}
    for r in runs:
        last_word.setdefault(r["id"], r)
    nightly = {k for k, i in items.items() if EVERY_NIGHT in i["desc"].lower()}
    parked = {k for k, i in items.items() if NEEDS.search(i["desc"])}  # already waiting on the user
    in_progress = sorted(((k, slices[k]) for k in open_ids - nightly - parked
                          if last_word.get(k, {}).get("result") == "partial" and not last_word[k].get("nothing_built")),
                         key=lambda kv: -kv[1])
    stalled = [(k, n) for k, n in in_progress if n >= STALLED_SLICES]

    carried: Counter = Counter()
    excused: list[str] = []
    for e in tonight:
        tests = e["tests"] or ""
        if FAILED.search(tests) and not re.search(r"\b0 failed\b", tests):
            for t in set(TEST_FILE.findall(tests)):
                carried[t.split("::")[0]] += 1
            if EXCUSE.search(tests):
                excused.append(f"{e['at'][11:]} {e['name']}")
    tools: Counter = Counter()
    for e in tonight:
        for m in TOOL_DOWN.finditer(" ".join(x or "" for x in (e["notes"], e["tests"], e["summary"]))):
            tools[re.sub(r"\s+", " ", m.group(1)).strip().lower()] += 1
    restarts = sum(1 for e in tonight
                   if RESTART.search(" ".join(x or "" for x in (e["notes"], e["tests"])))
                   and not NO_RESTART.search(" ".join(x or "" for x in (e["notes"], e["tests"]))))
    missing = [f"{e['at'][11:]} {e['name']}: no {', '.join(k for k in ('summary', 'tests', 'snapshot') if not e[k])}"
               for e in tonight if not (e["summary"] and e["tests"] and e["snapshot"])]
    # The user wants his Appllama credits used on real design research for HUD and app builds (scripts/appllama_budget.py)
    appllama = sum(int(m.group(1).replace(",", "")) for e in tonight for m in SPENT.finditer("\n".join(e["body"])))
    design = sum(1 for e in tonight if re.search(r"hud/src|basil-phone", e["files"] or "", re.I))
    waiting = [(k, NEEDS.search(i["desc"])["what"].strip()) for k, i in items.items()
               if k in open_ids - nightly and NEEDS.search(i["desc"])]
    # the order the next runs take (as next_task.py prints it), with tonight's shipped items counted
    order: list[str] = []
    skip: list[str] = []
    sim = list(runs)
    for _ in range(5):
        item, why = pick_next(sections, stars or [], sim, skip, now=now or datetime.now())
        if item is None:
            break
        order.append(f"{item['name']} ({item['id']}): {why}")
        skip.append(item["id"])
        sim.insert(0, {"kind": item["kind"].upper(), "result": "shipped", "id": item["id"],
                       "at": (now or datetime.now()).strftime("%Y-%m-%d %H:%M")})
    return {
        "night": night, "entries": len(tonight), "items": len(latest),
        "shipped": results["shipped"], "partial": results["partial"], "failed": results["failed"],
        "first": tonight[0]["when"] if tonight else None, "last": tonight[-1]["when"] if tonight else None,
        "suite": (suite[0], suite[-1]) if suite else None,
        "quiet": quiet_stretches([e["when"] for e in tonight], night),
        "in_progress": in_progress, "stalled": stalled,
        "failed_items": sorted((k, n) for k, n in fails.items() if k in open_ids),
        "carried": sorted(((t, n) for t, n in carried.items() if n >= 2), key=lambda tn: -tn[1]),
        "failing_once": sorted(t for t, n in carried.items() if n == 1), "excused": excused,
        "tools": tools.most_common(), "restarts": restarts, "missing": missing, "waiting": waiting,
        "appllama": appllama, "design_entries": design,
        "unreadable": unreadable(changelog), "order": order,
        "made_nothing": [f"{e['at'][11:]} {e['name']}" for e in tonight
                         if e["result"] == "partial" and not made_something("- Files: " + (e["files"] or ""))],
    }


def render(r: dict[str, Any]) -> str:
    night: date = r["night"]
    out = [f"Night of {night:%a %b} {night.day} (9 PM → 6:15 AM): {r['entries']} entries on {r['items']} items · "
           f"{r['shipped']} shipped · {r['partial']} partial · {r['failed']} failed"]
    if r["first"]:
        out.append(f"  first entry {r['first']:%H:%M}, last {r['last']:%H:%M}"
                   + (f" · suite {r['suite'][0]:,} → {r['suite'][1]:,} passed" if r["suite"] else ""))

    def block(title: str, rows: list[str], hint: str = "") -> None:
        if rows:
            out.append(f"\n{title}" + (f"  ({hint})" if hint else ""))
            out.extend(f"  - {row}" for row in rows)

    block("Quiet stretches: nothing logged for 45+ min while runs should be going",
          [f"{a:%H:%M} → {b:%H:%M} ({int((b - a).total_seconds() // 60)} min)" for a, b in r["quiet"]],
          "a stall, a run that stopped early, or no run: find out which")
    block("Carried test failures: the same test failing in 2+ entries",
          [f"{t} in {n} entries" for t, n in r["carried"]], "fix it tonight, before building")
    block("Failed once in a Tests line", r["failing_once"], "check it passes now")
    block("Failures written off as external, flaky or not this run's", r["excused"],
          "a failure is fixed or explained, never carried")
    block("Stalled: still open after 4+ slices", [f"{k}: {n} slices" for k, n in r["stalled"]],
          "split it into items that each ship in one run, re-scope it, or mark it needs the user")
    block("Left half-built (the picker finishes these first)",
          [f"{k}: {n} slice{'' if n == 1 else 's'}" for k, n in r["in_progress"] if n < STALLED_SLICES])
    block("Partial entries that changed nothing but the backlog", r["made_nothing"])
    block("Open items that failed (2 failures and the picker skips them)", [f"{k}: {n}" for k, n in r["failed_items"]])
    block("Tools that weren't there", [f"{t}: {n} entries" for t, n in r["tools"]],
          "a lesson in the BACKLOG.md header if it keeps happening; the Appllama MCP is the user's to re-authorize")
    if r["restarts"]:
        out.append(f"\nRestarts: {r['restarts']} entries restarted Basil (each drops \"Hey Basil\" on both stations "
                   "for ~20 s; at most one per item, none for HUD-only work)")
    if r["design_entries"] or r["appllama"]:
        out.append(f"\nAppllama: {r['appllama']} credits logged on {r['design_entries']} HUD or app "
                   f"entr{'y' if r['design_entries'] == 1 else 'ies'}"
                   + ("; HUD and app builds went without design research: The user wants the month's credits used "
                      "(scripts/appllama_budget.py sets tonight's share)" if r["design_entries"] and not r["appllama"]
                      else " (scripts/appllama_budget.py sets tonight's share from what's left)"))
    block("Entries missing a part Basil → Roadmap shows", r["missing"])
    block("Changelog headings Basil can't read (they never reach Roadmap or the brief)",
          [f"line {n}: {h}" for n, h in r["unreadable"]], "fix the heading to the exact format")
    block("Waiting on the user", [f"{k}: {what}" for k, what in r["waiting"]],
          "remove the mark where the blocker is gone, per tonight's changelog and notes")
    block("Next picks", r["order"])
    return "\n".join(out)


def stars() -> list[str]:
    import json
    import sqlite3

    db = ROOT / "data" / "basil.db"
    if not db.is_file():
        return []
    try:
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=5)
        try:
            row = con.execute("SELECT value FROM settings WHERE key = 'roadmap.stars'").fetchone()
        finally:
            con.close()
        return list(json.loads(row[0])) if row else []
    except (sqlite3.Error, ValueError):
        return []


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Last night's overnight runs, for the nightly review.")
    ap.add_argument("--night", type=date.fromisoformat, help="the evening the night started (default: last night)")
    args = ap.parse_args()
    now = datetime.now()
    night = args.night or last_night(now)
    log = (ROOT / "CHANGELOG_AUTO.md").read_text(encoding="utf-8")
    backlog = (ROOT / "BACKLOG.md").read_text(encoding="utf-8")
    print(render(review(log, backlog, night, stars(), now=now)))
    try:  # The user's own requests (data/claude_requests) go ahead of every pick above
        from basil.claude_inbox import ClaudeInbox

        waiting = ClaudeInbox(ROOT / "data" / "claude_requests", ROOT / "CHANGELOG_AUTO.md").queue([])
        if waiting:
            print(f"\nThe user's requests waiting: {len(waiting)} (next_task.py puts them first): "
                  + "; ".join(str(w.get("request", ""))[:60] for w in waiting[:3]))
    except Exception:  # noqa: BLE001 - the review still prints without the inbox
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
