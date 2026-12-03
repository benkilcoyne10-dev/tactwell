"""Package upgrades from Garlic: OSV findings become queued, tested overnight upgrades."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from basil.cos.depupgrades import (UpgradeQueue, brief, fixed_in, flagged_from, job_id, newer, pending, plan,
                                   target)


def vuln(vid: str, name: str, *fixed: str, eco: str = "PyPI") -> dict[str, Any]:
    events = [{"introduced": "0"}] + [{"fixed": f} for f in fixed]
    return {"id": vid, "affected": [{"package": {"name": name, "ecosystem": eco},
                                     "ranges": [{"type": "ECOSYSTEM", "events": events}]}]}


def test_versions_compare_as_versions_not_strings() -> None:
    assert newer("2.10.0", "2.9.1") and not newer("2.9.1", "2.10.0") and not newer("1.0", "1.0.0")


def test_fixed_in_takes_the_smallest_fix_above_what_is_installed() -> None:
    v = vuln("GHSA-a", "Requests", "1.5.0", "2.20.0", "2.31.0")  # backports on older lines don't help 2.19
    assert fixed_in(v, "PyPI", "requests", "2.19.0") == "2.20.0"
    assert fixed_in(v, "npm", "requests", "2.19.0") == ""  # another ecosystem's record
    assert fixed_in(vuln("GHSA-b", "requests"), "PyPI", "requests", "2.19.0") == ""


def test_target_fixes_every_advisory_and_names_the_unfixed() -> None:
    to, unfixed = target([vuln("A", "x", "1.2.0"), vuln("B", "x", "1.4.1"), vuln("C", "x")], "PyPI", "x", "1.1.0")
    assert (to, unfixed) == ("1.4.1", ["C"])
    assert job_id("PyPI", "Pillow", "11.0.1") == "dep-python-pillow-11-0-1"


async def test_plan_queries_each_package_and_skips_ones_with_no_fix() -> None:
    calls: list[dict[str, Any]] = []

    async def post(url: str, body: dict[str, Any]) -> dict[str, Any]:
        calls.append(body)
        assert url == "https://api.osv.dev/v1/query"
        name = body["package"]["name"]
        return {"vulns": [vuln("A", name, "3.0.0")] if name == "aiohttp" else [vuln("B", name)]}

    jobs = await plan(post, "PyPI", [("aiohttp", "2.9.0", ["A"]), ("nofix", "1.0", ["B"])])
    assert [j["id"] for j in jobs] == ["dep-python-aiohttp-3-0-0"]
    assert jobs[0]["from"] == "2.9.0" and jobs[0]["to"] == "3.0.0" and jobs[0]["ids"] == ["A"]
    assert len(calls) == 2

    async def offline(url: str, body: dict[str, Any]) -> dict[str, Any]:
        raise OSError("offline")

    assert await plan(offline, "PyPI", [("aiohttp", "2.9.0", ["A"])]) == []  # next week's sweep tries again


def test_queue_replaces_one_ecosystem_and_keeps_the_first_queued_time(db, clock) -> None:  # type: ignore[no-untyped-def]
    q = UpgradeQueue(db, clock)
    py = {"id": "dep-python-x-2", "ecosystem": "PyPI", "name": "x", "from": "1", "to": "2", "ids": [], "unfixed": []}
    npm = {"id": "dep-npm-y-3", "ecosystem": "npm", "name": "y", "from": "2", "to": "3", "ids": [], "unfixed": []}
    q.replace("PyPI", [py])
    q.replace("npm", [npm])
    first = {j["id"]: j["queued_at"] for j in q.jobs()}
    from datetime import timedelta

    clock.advance(timedelta(days=7))
    q.replace("PyPI", [py])  # still flagged a week later: same job, same place in line
    assert {j["id"]: j["queued_at"] for j in q.jobs()} == first
    q.replace("PyPI", [])  # fixed: gone; npm untouched
    assert [j["id"] for j in q.jobs()] == ["dep-npm-y-3"]


def test_flagged_from_reads_the_check() -> None:
    assert flagged_from({"pkgs": [["a", "1", ["X"]], ["bad"]]}) == [("a", "1", ["X"])]
    assert flagged_from({}) == []


def test_pending_drops_what_is_already_installed() -> None:
    jobs = [{"id": "a", "ecosystem": "PyPI", "name": "a", "to": "2.0"},
            {"id": "b", "ecosystem": "PyPI", "name": "b", "to": "2.0"},
            {"id": "c", "ecosystem": "npm", "name": "c", "to": "1.1"}]
    have = {"a": "2.0.1", "b": "1.9", "c": ""}
    assert [j["id"] for j in pending(jobs, lambda eco, name: have[name])] == ["b", "c"]


def test_brief_tells_the_builder_exactly_what_to_do() -> None:
    job = {"id": "dep-python-requests-2-31-0", "ecosystem": "PyPI", "name": "requests", "from": "2.19.0",
           "to": "2.31.0", "ids": ["GHSA-a"], "unfixed": ["GHSA-c"]}
    text = brief(job)
    assert text.startswith("1. [BUILD] Package upgrade from Garlic: requests 2.19.0 -> 2.31.0")
    assert 'pip install "requests==2.31.0"' in text and "snapshot.py dep-python-requests-2-31-0" in text
    assert "Still unfixed upstream: GHSA-c." in text and "--skip dep-python-requests-2-31-0" in text
    npm = brief({**job, "ecosystem": "npm", "name": "react", "to": "19.1.2", "unfixed": []})
    assert "npm install react@19.1.2" in npm and "npm run build" in npm


def test_next_task_offers_upgrades_after_owners_requests() -> None:
    src = (Path(__file__).resolve().parent.parent / "scripts" / "next_task.py").read_text(encoding="utf-8")
    assert src.index("requests = owner_requests(") < src.index("upgrades = garlic_upgrades(skip)") < src.index(
        "pick_next(sections")


def test_next_task_reads_the_queue_and_installed_versions(monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "next_task_mod", Path(__file__).resolve().parent.parent / "scripts" / "next_task.py")
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    jobs = [{"id": "dep-python-pytest-999-0", "ecosystem": "PyPI", "name": "pytest", "from": "1", "to": "999.0",
             "queued_at": "2026-11-29T01:00"},
            {"id": "dep-python-pytest-1-0", "ecosystem": "PyPI", "name": "pytest", "from": "0.1", "to": "1.0",
             "queued_at": "2026-11-28T01:00"}]
    monkeypatch.setattr(mod, "setting", lambda key, default="": json.dumps(jobs))
    out = mod.garlic_upgrades([])
    assert [j["id"] for j in out] == ["dep-python-pytest-999-0"]  # pytest is already past 1.0
    assert mod.garlic_upgrades(["dep-python-pytest-999-0"]) == []
    assert mod.installed("npm", "definitely-not-a-package") == ""
