"""Print the roadmap item the next overnight run should do, in the order basil.roadmap.pick_next sets.

    .venv\\Scripts\\python.exe scripts\\next_task.py              the next item, with its exact BACKLOG.md line
    .venv\\Scripts\\python.exe scripts\\next_task.py --top 10     the next ten, in order
    .venv\\Scripts\\python.exe scripts\\next_task.py --skip ID    leave an item out (repeatable), e.g. one that needs the user

The user's stars come from data/basil.db (opened read-only); the run history from CHANGELOG_AUTO.md.

The user's own requests come before everything, the vision round included: what he told Basil to "tell Claude" and then
said yes to (data/claude_requests/, see basil/claude_inbox.py). They print as [REQUEST] items with exactly how to
claim and close them; there's no BACKLOG.md line to tick.

Next come the security upgrades Garlic's weekly OSV sweep queued (basil/cos/depupgrades.py, setting
garlic.upgrades): one package each, dropped by themselves once the fixed version is installed.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from basil.claude_inbox import ClaudeInbox, builder_brief, queue_line  # noqa: E402
from basil.cos.depupgrades import brief  # noqa: E402
from basil.roadmap import STARS_KEY, parse, parse_runs, pick_next  # noqa: E402


def owner_requests(runs: list[dict], skip: list[str]) -> list[dict]:
    """The user's confirmed "tell Claude" requests to take, oldest first, after closing any the changelog already closed."""
    try:
        inbox = ClaudeInbox(ROOT / "data" / "claude_requests", ROOT / "CHANGELOG_AUTO.md")
        inbox.reconcile(runs)
        return inbox.queue(skip)
    except Exception as exc:  # noqa: BLE001 - the roadmap still gets picked if the inbox can't be read
        print(f"(the user's requests in data/claude_requests couldn't be read: {exc})")
        return []


def setting(key: str, default: str = "") -> str:
    db = ROOT / "data" / "basil.db"
    if not db.is_file():
        return default
    try:
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=5)
        try:
            row = con.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        finally:
            con.close()
        return str(row[0]) if row else default
    except sqlite3.Error:
        return default


def stars() -> list[str]:
    try:
        return list(json.loads(setting(STARS_KEY, "[]")))
    except json.JSONDecodeError:
        return []


def installed(ecosystem: str, name: str) -> str:
    """The version installed right now: this .venv for Python, the HUD's lockfile for npm."""
    if ecosystem == "PyPI":
        from importlib import metadata

        try:
            return metadata.version(name)
        except metadata.PackageNotFoundError:
            return ""
    try:
        lock = json.loads((ROOT / "hud" / "package-lock.json").read_text(encoding="utf-8"))
        return str(((lock.get("packages") or {}).get(f"node_modules/{name}") or {}).get("version") or "")
    except (OSError, ValueError):
        return ""


def garlic_upgrades(skip: list[str]) -> list[dict]:
    """Security upgrades Garlic's OSV sweep queued (basil/cos/depupgrades.py), not yet installed, oldest first."""
    from basil.cos.depupgrades import QUEUE_KEY, pending

    try:
        jobs = json.loads(setting(QUEUE_KEY, "[]"))
    except json.JSONDecodeError:
        return []
    jobs = [j for j in jobs if isinstance(j, dict) and j.get("id") and j["id"] not in skip]
    return sorted(pending(jobs, installed), key=lambda j: str(j.get("queued_at") or ""))


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Print the next roadmap item for the overnight run.")
    ap.add_argument("--top", type=int, default=1, help="how many items to list, in order")
    ap.add_argument("--skip", action="append", default=[], help="an item id to leave out (repeatable)")
    args = ap.parse_args()
    backlog = (ROOT / "BACKLOG.md").read_text(encoding="utf-8")
    lines = backlog.splitlines()
    sections = parse(backlog)
    log = ROOT / "CHANGELOG_AUTO.md"
    runs = parse_runs(log.read_text(encoding="utf-8")) if log.is_file() else []
    starred = stars()
    skip = list(args.skip)
    now = datetime.now()
    shown = 0
    requests = owner_requests(runs, skip)  # what the user asked for himself goes first, the vision round included
    if requests and args.top <= 1:
        print(builder_brief(requests[0]))
        return 0
    for rec in requests[:max(1, args.top)]:
        shown += 1
        print(queue_line(rec, shown))
    upgrades = garlic_upgrades(skip)  # then security fixes Garlic queued, ahead of the roadmap
    if upgrades and not shown and args.top <= 1:
        print(brief(upgrades[0]))
        return 0
    for job in upgrades[:max(0, args.top - shown)]:
        shown += 1
        print(f"{shown}. [BUILD] Package upgrade from Garlic: {job['name']} {job['from']} -> {job['to']}  ({job['id']})")
    for n in range(shown, max(1, args.top)):
        item, why = pick_next(sections, starred, runs, skip, now=now)
        if item is None:
            if n == 0:
                print("Nothing open: do the top [RESEARCH] round you can think of and append builds to §21.")
            break
        skip.append(item["id"])
        runs.insert(0, {"kind": item["kind"].upper(), "result": "shipped", "id": item["id"],  # as if it shipped
                        "at": now.strftime("%Y-%m-%d %H:%M")})
        print(f"{n + 1}. [{item['kind'].upper()}] {item['name']}  ({item['id']})")
        print(f"   why: {why} · when {item['when'] or '-'} · effort {item['effort'] or '-'} · {'★' * item['stars'] or 'no stars'}")
        if args.top <= 1:
            print(f"   what: {item['desc']}")
            for s in item["sources"]:
                print(f"   source: {s['label']}: {s['url']}")
            print(f"   BACKLOG.md line {item['line']}: {lines[item['line'] - 1]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
