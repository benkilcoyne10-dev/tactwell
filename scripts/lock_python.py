"""Hash-pinned lock for Basil's Python packages (BACKLOG §24, "Package upgrades from Garlic").

requirements.txt says what Basil needs (floors, ">="). requirements.lock says exactly what's installed: every
package in .venv pinned to its version with the sha256 of each file PyPI publishes for that version. Installing
from it with

    .\\.venv\\Scripts\\python.exe -m pip install --require-hashes -r requirements.lock

refuses any file whose hash doesn't match, so a swapped or tampered package on the index can't slip in.

    .\\.venv\\Scripts\\python.exe scripts\\lock_python.py --write   # (re)write the lock from .venv (reads PyPI)
    .\\.venv\\Scripts\\python.exe scripts\\lock_python.py --check   # what drifted since (no network); exit 1 if any

The hashes come from PyPI's JSON API (read-only, https://pypi.org/pypi/<name>/<version>/json), the same digests
pip checks. A package that isn't on PyPI (a local or editable install) is listed as a comment and left out.
After a Garlic upgrade the builder runs --write again so the lock follows the new version.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from importlib import metadata
from pathlib import Path
from typing import Callable, Iterable

ROOT = Path(__file__).resolve().parent.parent
LOCK = ROOT / "requirements.lock"
PYPI = "https://pypi.org/pypi/{name}/{version}/json"
SKIP = {"pip", "setuptools", "wheel"}  # the installer's own tools: pip refuses to hash-pin pip itself cleanly

Fetch = Callable[[str], dict]


def norm(name: str) -> str:
    """PEP 503 normal form: "PyYAML", "pyyaml" and "py_yaml" are one package."""
    return re.sub(r"[-_.]+", "-", name).lower()


def installed() -> dict[str, str]:
    """Every distribution in this interpreter's environment, {normalized name: version}."""
    out: dict[str, str] = {}
    for d in metadata.distributions():
        name = d.metadata.get("Name") if d.metadata else None
        if name and norm(name) not in SKIP:
            out[norm(name)] = d.version
    return dict(sorted(out.items()))


def hashes_from(payload: dict) -> list[str]:
    """The sha256 digests of every file PyPI publishes for one release (wheels for each platform and the sdist),
    sorted and deduplicated, so the lock installs on the laptop, the future local-brain box or CI alike."""
    found = {u.get("digests", {}).get("sha256", "") for u in payload.get("urls") or []}
    return sorted(h for h in found if re.fullmatch(r"[0-9a-f]{64}", h or ""))


def fetch_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "basil-lock/1", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:  # noqa: S310 (fixed https URL)
        return json.loads(r.read().decode("utf-8"))


def build(pkgs: dict[str, str], fetch: Fetch = fetch_json) -> tuple[list[tuple[str, str, list[str]]], list[str]]:
    """(pins, missing): each package with its hashes, and the ones PyPI has no files for."""
    pins, missing = [], []
    for name, version in sorted(pkgs.items()):
        try:
            hs = hashes_from(fetch(PYPI.format(name=name, version=version)))
        except Exception:  # noqa: BLE001 (404 for a local package, or the network)
            hs = []
        if hs:
            pins.append((name, version, hs))
        else:
            missing.append(f"{name}=={version}")
    return pins, missing


def render(pins: Iterable[tuple[str, str, list[str]]], missing: Iterable[str] = ()) -> str:
    lines = ["# requirements.lock: written by scripts/lock_python.py --write from .venv; don't edit by hand.",
             "# Install with: python -m pip install --require-hashes -r requirements.lock"]
    for m in missing:
        lines.append(f"# not on PyPI, left out: {m}")
    for name, version, hs in pins:
        lines.append(f"{name}=={version} \\")
        lines.extend(f"    --hash=sha256:{h}" + (" \\" if i < len(hs) - 1 else "") for i, h in enumerate(hs))
    return "\n".join(lines) + "\n"


def parse(text: str) -> dict[str, tuple[str, list[str]]]:
    """{name: (version, hashes)} from a lock file."""
    out: dict[str, tuple[str, list[str]]] = {}
    current = ""
    for raw in text.splitlines():
        line = raw.strip().rstrip("\\").strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^([A-Za-z0-9][\w.-]*)==([^\s\\]+)$", line)
        if m:
            current = norm(m[1])
            out[current] = (m[2], [])
            continue
        h = re.match(r"^--hash=sha256:([0-9a-f]{64})$", line)
        if h and current:
            out[current][1].append(h[1])
    return out


def drift(lock: dict[str, tuple[str, list[str]]], have: dict[str, str]) -> list[str]:
    """Plain lines for what no longer matches: changed versions, packages added or removed since the lock."""
    out = []
    for name, (version, _) in sorted(lock.items()):
        if name not in have:
            out.append(f"{name}: in the lock ({version}) but not installed")
        elif have[name] != version:
            out.append(f"{name}: lock has {version}, installed {have[name]}")
    for name, version in sorted(have.items()):
        if name not in lock:
            out.append(f"{name}: installed ({version}) but not in the lock")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true", help="write requirements.lock from .venv (reads PyPI)")
    g.add_argument("--check", action="store_true", help="list drift since the lock (no network)")
    a = ap.parse_args(argv)
    have = installed()
    if a.write:
        pins, missing = build(have)
        LOCK.write_text(render(pins, missing), encoding="utf-8", newline="\n")
        print(f"requirements.lock: {len(pins)} packages pinned with hashes"
              + (f"; left out (not on PyPI): {', '.join(missing)}" if missing else ""))
        return 0
    if not LOCK.exists():
        print("no requirements.lock yet: run --write")
        return 1
    lock = parse(LOCK.read_text(encoding="utf-8"))
    missing = {norm(m.split("==")[0]) for m in re.findall(r"^# not on PyPI, left out: (\S+)", LOCK.read_text(
        encoding="utf-8"), re.M)}
    found = drift(lock, {k: v for k, v in have.items() if k not in missing})
    print("\n".join(found) if found else f"requirements.lock matches .venv ({len(lock)} packages)")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
