"""Door drift check (SECURITY.md T10): every route on Basil's live router that skips the API token must be one of
the doors in SECURITY.md's "Network doors" table. A route that skips the token and isn't documented is a finding,
so a new open door can't slip in unnoticed.

`skips_token` is the one rule the auth middleware itself uses, so the check and the lock can't disagree.
Plain code: reads the router and one markdown file. No network.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

PUSH_ACT = "/api/push/act/"


def push_act_path(method: str, path: str) -> bool:
    """POST /api/push/act/<one token>: the only push route a notification button may call without the token."""
    rest = path[len(PUSH_ACT):] if path.startswith(PUSH_ACT) else ""
    return method == "POST" and bool(rest) and "/" not in rest


def skips_token(method: str, path: str) -> bool:
    """True when a request to this path never needs the API token (local requests aside)."""
    return not path.startswith(("/api", "/ws")) or path == "/api/ping" or push_act_path(method, path)


_ALTS = re.compile(r"^/\{\w+:(?P<alts>[^{}]+)\}$")
_PATTERN = re.compile(r"\\?/\(\?P<\w+>(?P<alts>[^()]+)\)")  # the compiled form of a single-segment alternation


def route_paths(app: Any) -> list[tuple[str, str]]:
    """(method, path) for every route on an aiohttp app; regex alternations like /{name:a\\.svg|b\\.js} are
    expanded into their literal files, static folders give their prefix. HEAD twins of GET are dropped."""
    out: set[tuple[str, str]] = set()
    for route in app.router.routes():
        method = route.method
        if method == "HEAD":
            continue
        info = route.resource.get_info() if route.resource is not None else {}
        path = info.get("path") or info.get("formatter") or info.get("prefix") or ""
        if not path:
            continue
        alts = None
        m = _ALTS.match(path)
        if m and "(" not in m.group("alts"):
            alts = m.group("alts")
        elif info.get("pattern") is not None:  # aiohttp keeps /{name:a|b} as formatter /{name} + this regex
            pm = _PATTERN.fullmatch(getattr(info["pattern"], "pattern", ""))
            alts = pm.group("alts") if pm else None
        if alts:
            for alt in alts.split("|"):
                out.add((method, "/" + alt.replace("\\", "")))
        else:
            out.add((method, path))
    return sorted(out, key=lambda mp: (mp[1], mp[0]))


def documented_doors(security_md: str) -> set[str]:
    """Paths named in backticks in the "Network doors" table (rows D1…), method words dropped."""
    m = re.search(r"^## Network doors\s*$(?P<body>.*?)(?=^## |\Z)", security_md, re.M | re.S)
    if not m:
        return set()
    doors: set[str] = set()
    for row in m.group("body").splitlines():
        if not re.match(r"^\|\s*D\d+\s*\|", row):
            continue
        door = row.split("|")[2] if row.count("|") >= 3 else ""
        for span in re.findall(r"`([^`]+)`", door):
            for word in span.split():
                if word.startswith("/"):
                    doors.add(word.rstrip(","))
    return doors


def _covered(path: str, doors: set[str]) -> bool:
    if path in doors:
        return True
    return any(d != "/" and path.startswith(d.rstrip("/") + "/") for d in doors)


def drift(routes: Iterable[tuple[str, str]], doors: set[str]) -> list[str]:
    """Token-free routes that aren't in the door table, as 'METHOD /path'."""
    return [f"{m} {p}" for m, p in routes if skips_token(m, p) and not _covered(p, doors)]


def check_doors(routes: list[tuple[str, str]] | None, security_md: Path) -> dict[str, Any]:
    from .cos.securitywatch import check

    name = "Open doors match SECURITY.md"
    if routes is None:
        return check("doors", name, "unknown", "Basil's router wasn't available to this sweep.")
    try:
        doors = documented_doors(security_md.read_text(encoding="utf-8"))
    except OSError:
        return check("doors", name, "warn", "SECURITY.md is missing, so the open doors can't be checked.",
                     fix="Restore SECURITY.md from the last snapshot.")
    if not doors:
        return check("doors", name, "warn", "SECURITY.md has no Network doors table to check against.",
                     fix="Restore the door table in SECURITY.md.")
    extra = drift(routes, doors)
    open_n = sum(1 for m, p in routes if skips_token(m, p))
    if extra:
        shown = ", ".join(extra[:4]) + (f" and {len(extra) - 4} more" if len(extra) > 4 else "")
        return check("doors", name, "warn",
                     f"{len(extra)} route{'s' if len(extra) != 1 else ''} skip the API token but aren't in "
                     f"SECURITY.md's door table: {shown}.",
                     fix="Put it behind /api (so it needs the token), or add it to the door table with who can "
                         "knock and what it reaches.", key="doors:" + "|".join(sorted(extra)))
    return check("doors", name, "ok", f"All {open_n} routes that skip the token are in SECURITY.md's door table.")
