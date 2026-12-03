"""Package upgrades from Garlic (BACKLOG §24): a package the OSV check flags becomes a queued overnight upgrade.

Garlic's weekly dependency sweep (securitywatch.check_deps) asks the OSV database which of Basil's Python packages
and the HUD's browser packages have published vulnerabilities. For each one flagged, this works out the smallest
version that fixes every advisory against it (one ``/v1/query`` per package; the full records carry the "fixed"
versions) and keeps it in a queue (setting ``garlic.upgrades``). The overnight builder takes queued upgrades right
after the user's own requests (scripts/next_task.py): snapshot, upgrade, full suite, changelog, roll back on red.
A job drops out by itself once the installed version reaches its target, or when the next sweep no longer flags it.

Read-only here: nothing is installed by Basil himself, only planned. Package upgrades stay inside the PC (no
account, no money, no message), and every one runs behind the builder's tests and snapshot.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Awaitable, Callable, Iterable

log = logging.getLogger(__name__)

QUEUE_KEY = "garlic.upgrades"
OSV_QUERY = "https://api.osv.dev/v1/query"
Post = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]
ECOSYSTEMS = {"PyPI": "python", "npm": "npm"}


def _key(v: str) -> tuple:
    """A sortable version; packaging when it's there (it nearly always is), plain numbers otherwise."""
    try:
        from packaging.version import Version

        return (0, Version(v))
    except Exception:  # noqa: BLE001 - an odd version string still sorts, roughly
        return (1, tuple(int(p) if p.isdigit() else 0 for p in re.split(r"[.\-+]", str(v))))


def newer(a: str, b: str) -> bool:
    ka, kb = _key(a), _key(b)
    return ka[0] == kb[0] and ka > kb


def fixed_in(vuln: dict[str, Any], ecosystem: str, name: str, current: str) -> str:
    """The smallest version above ``current`` that one advisory says fixes it, or "" when none is published."""
    fixes: list[str] = []
    for aff in vuln.get("affected") or []:
        pkg = (aff or {}).get("package") or {}
        if str(pkg.get("ecosystem")) != ecosystem or str(pkg.get("name", "")).lower() != name.lower():
            continue
        for rng in aff.get("ranges") or []:
            for ev in (rng or {}).get("events") or []:
                f = str((ev or {}).get("fixed") or "")
                if f and newer(f, current):
                    fixes.append(f)
    return min(fixes, key=_key) if fixes else ""


def target(vulns: list[dict[str, Any]], ecosystem: str, name: str, current: str) -> tuple[str, list[str]]:
    """The version that fixes every advisory with a published fix, and the ids no published version fixes yet."""
    best, unfixed = "", []
    for v in vulns:
        f = fixed_in(v, ecosystem, name, current)
        if not f:
            unfixed.append(str(v.get("id") or "?"))
        elif not best or newer(f, best):
            best = f
    return best, unfixed


def job_id(ecosystem: str, name: str, to: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", f"{name}-{to}".lower()).strip("-")
    return f"dep-{ECOSYSTEMS.get(ecosystem, 'pkg')}-{slug}"


async def plan(post: Post, ecosystem: str, flagged: Iterable[tuple[str, str, list[str]]],
               failed: set[str] | None = None) -> list[dict[str, Any]]:
    """One upgrade job per flagged package that has a published fix. ``failed`` collects the packages whose details
    couldn't be fetched, so their queued job isn't mistaken for no longer needed."""
    jobs = []
    for name, version, ids in flagged:
        try:
            data = await post(OSV_QUERY, {"package": {"name": name, "ecosystem": ecosystem}, "version": version})
        except Exception as exc:  # noqa: BLE001 - offline: next week's sweep plans it
            log.info("OSV details for %s failed: %s", name, exc)
            if failed is not None:
                failed.add(name)
            continue
        to, unfixed = target(list(data.get("vulns") or []), ecosystem, name, version)
        if not to:
            continue  # nothing published fixes it yet: Garlic's finding stays, there's no upgrade to queue
        jobs.append({"id": job_id(ecosystem, name, to), "ecosystem": ecosystem, "name": name, "from": version,
                     "to": to, "ids": list(ids)[:6], "unfixed": unfixed[:6]})
    return jobs


class UpgradeQueue:
    def __init__(self, db: Any, clock: Any = None) -> None:
        self.db, self.clock = db, clock

    def jobs(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(QUEUE_KEY, "[]") or "[]")
        except ValueError:
            return []
        return [j for j in data if isinstance(j, dict) and j.get("id")] if isinstance(data, list) else []

    def replace(self, ecosystem: str, jobs: list[dict[str, Any]], unread: set[str] | None = None) -> list[dict[str, Any]]:
        """This sweep's answer for one ecosystem: new jobs queued, ones no longer flagged dropped, the rest kept."""
        when = self.clock.now().isoformat(timespec="minutes") if self.clock is not None else ""
        old = {j["id"]: j for j in self.jobs()}
        planned = {j["id"] for j in jobs}
        keep = [j for j in old.values() if j.get("ecosystem") != ecosystem
                or (j.get("name") in (unread or set()) and j["id"] not in planned)]
        for j in jobs:
            keep.append({**j, "queued_at": (old.get(j["id"]) or {}).get("queued_at") or when})
        self.db.set_setting(QUEUE_KEY, json.dumps(keep))
        return keep


def flagged_from(check: dict[str, Any]) -> list[tuple[str, str, list[str]]]:
    return [(str(p[0]), str(p[1]), list(p[2])) for p in check.get("pkgs") or [] if isinstance(p, list) and len(p) == 3]


def pending(jobs: list[dict[str, Any]], installed: Callable[[str, str], str]) -> list[dict[str, Any]]:
    """The jobs still to do: the installed version hasn't reached the target yet (checked fresh, every pick)."""
    out = []
    for j in jobs:
        have = installed(str(j.get("ecosystem")), str(j.get("name")))
        if have and not newer(str(j.get("to")), have):
            continue  # already upgraded (by a run, or by hand)
        out.append(j)
    return out


def brief(job: dict[str, Any]) -> str:
    """What next_task.py prints for one queued upgrade: the pick and exactly how to do it."""
    py = job.get("ecosystem") == "PyPI"
    install = (f'.\\.venv\\Scripts\\python.exe -m pip install "{job["name"]}=={job["to"]}"' if py
               else f'cd hud; npm install {job["name"]}@{job["to"]}')
    where = ("if requirements.txt names it, raise its floor to >= the new version; then "
             ".\\.venv\\Scripts\\python.exe scripts\\lock_python.py --write so requirements.lock pins the new "
             "version's hashes" if py
             else "package.json and package-lock.json change with it; then npx tsc --noEmit -p . and npm run build")
    unfixed = f" Still unfixed upstream: {', '.join(job['unfixed'])}." if job.get("unfixed") else ""
    return (f"1. [BUILD] Package upgrade from Garlic: {job['name']} {job['from']} -> {job['to']}  ({job['id']})\n"
            f"   why: Garlic's OSV sweep flagged it ({', '.join(job.get('ids') or [])}); security upgrades go right "
            f"after the user's requests.{unfixed}\n"
            f"   how: snapshot.py {job['id']}; {install}; {where}; full suite; log it as "
            f"\"### … · BUILD · Package upgrade: {job['name']} {job['to']} ({job['id']}) · shipped|failed\". "
            f"On red, put the old version back ({job['from']}) and log failed. It leaves the queue by itself once "
            f"{job['to']} is installed; skip it with --skip {job['id']}.")
