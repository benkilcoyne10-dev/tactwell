"""Outbound map (BACKLOG §24): every host Basil's own code contacts, and which part of Basil contacted it.

One aiohttp trace hook, added to every ``aiohttp.ClientSession`` Basil opens (``install()`` wraps the session's
constructor once at start-up, so no module has to remember to opt in), records the host of each request: when it was
first and last seen, how many requests, and the Basil module that opened the session. It never records paths, query
strings, headers or bodies: the host is enough to answer "what leaves this PC, and to where".

The map is kept in memory and saved to the settings table when a new host appears (and at most every five minutes
otherwise). Garlic's nightly sweep compares it against the last sweep: a host never seen before is a finding, said
once, unless it came from a page the user asked Basil to watch (page and price watches go wherever he points them).

httpx clients get the same treatment (an event hook on every ``Client`` / ``AsyncClient`` of httpx and httpx2), which covers
Claude's own calls: the Anthropic SDK's clients are httpx subclasses, so api.anthropic.com shows up under the Basil
module that built the SDK client.

Everything else that speaks HTTP goes through the standard library's ``http.client``: requests and urllib3 (Google's
sign-in through google-auth, Garmin through garminconnect), httplib2 (Google's Calendar and Gmail API client) and
urllib. One wrapper on ``HTTPConnection.putrequest`` sees each of those requests' host. Before it (Nov 29), the map
missed Google and Garmin entirely: oauth2.googleapis.com turned up in a traceback but never on the map.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import sys
import threading
import time
from typing import Any, Callable
from urllib.parse import urlsplit

log = logging.getLogger(__name__)

KEY = "outbound.hosts"
SAVE_EVERY_S = 300.0
KEEP = 500  # hosts kept (oldest-seen dropped first): far more than Basil talks to
# modules that fetch wherever the user points them: a new host from these is his doing, never a finding
USER_DIRECTED = frozenset({"basil.cos.pagewatch", "basil.cos.pricewatch"})
NOT_COVERED = ("Only connections made outside aiohttp, httpx and Python's http.client: raw sockets (none to the "
               "internet today) and other programs Basil starts, such as tailscale.")
# what the hooks can see: 1 = aiohttp and httpx; 2 = also http.client (requests, urllib3, httplib2, urllib). When it goes
# up, hosts Basil always talked to appear for the first time, and Garlic takes them as known once instead of flagging them.
COVERAGE = 2


def local_host(host: str) -> bool:
    """Basil's own machine, the house LAN or the tailnet: not 'leaving the PC' in the sense the user cares about."""
    h = (host or "").strip("[]").lower()
    if h in ("localhost", "") or h.endswith((".local", ".lan", ".home", ".internal", ".localhost", ".ts.net")):
        return True
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip in ipaddress.ip_network("100.64.0.0/10")


def caller_module(skip: int = 2) -> str:
    """The first Basil module up the stack that isn't this one (the code that opened the session)."""
    f = sys._getframe(skip)  # noqa: SLF001 - once per session, not per request
    while f is not None:
        name = str(f.f_globals.get("__name__", ""))
        if name.startswith("basil") and name != __name__:
            return name
        f = f.f_back
    return "unknown"


class OutboundMap:
    def __init__(self, db: Any = None, now: Callable[[], float] = time.time) -> None:
        self.db, self.now = db, now
        self.hosts: dict[str, dict[str, Any]] = {}
        self._saved = 0.0
        # requests and httplib2 calls run on worker threads (asyncio.to_thread) while aiohttp's land on the loop
        self._lock = threading.RLock()
        if db is not None:
            try:
                data = json.loads(db.get_setting(KEY, "") or "{}")
                if isinstance(data, dict):
                    self.hosts = {h: v for h, v in data.items() if isinstance(v, dict)}
            except ValueError:
                pass

    def record(self, url: Any, module: str) -> None:
        host = (urlsplit(str(url)).hostname or "").lower()
        if not host:
            return
        ts = self.now()
        with self._lock:
            row = self.hosts.get(host)
            new = row is None
            if new:
                row = self.hosts[host] = {"first": ts, "last": ts, "count": 0, "modules": [], "local": local_host(host)}
            row["last"] = ts
            row["count"] = int(row.get("count", 0)) + 1
            if module not in row["modules"]:
                row["modules"] = (row["modules"] + [module])[-8:]
            if new or ts - self._saved >= SAVE_EVERY_S:
                self.save()

    def save(self) -> None:
        with self._lock:
            if len(self.hosts) > KEEP:
                for h in sorted(self.hosts, key=lambda h: self.hosts[h].get("last", 0))[:len(self.hosts) - KEEP]:
                    del self.hosts[h]
            self._saved = self.now()
            if self.db is not None:
                try:
                    self.db.set_setting(KEY, json.dumps(self.hosts))
                except Exception:  # noqa: BLE001 - the map never breaks a request
                    log.exception("saving the outbound map failed")

    def snapshot(self) -> dict[str, Any]:
        """For the API, the tool and Garlic: outside hosts first (most recent first), then the local ones."""
        with self._lock:
            rows = [{"host": h, **v, "modules": list(v.get("modules") or [])} for h, v in self.hosts.items()]
        rows.sort(key=lambda r: (bool(r.get("local")), -float(r.get("last", 0))))
        outside = [r for r in rows if not r.get("local")]
        return {"hosts": rows, "outside": len(outside), "local": len(rows) - len(outside),
                "summary": (f"Basil's code has contacted {len(outside)} outside host{'s' if len(outside) != 1 else ''}"
                            f" and {len(rows) - len(outside)} on this PC or the house network." if rows else
                            "No outbound requests recorded yet."),
                "not_covered": NOT_COVERED, "coverage": COVERAGE}

    # ------------------------------------------------------------------ the hook
    def trace_config(self, module: str) -> Any:
        import aiohttp

        tc = aiohttp.TraceConfig()

        async def on_start(_session: Any, _ctx: Any, params: Any) -> None:
            try:
                self.record(params.url, module)
            except Exception:  # noqa: BLE001
                log.exception("outbound map record failed")

        tc.on_request_start.append(on_start)
        tc.freeze()
        return tc


_installed: dict[str, Any] = {}


def install(omap: OutboundMap) -> None:
    """Every aiohttp.ClientSession opened from now on reports its requests to ``omap``. Idempotent: a second call
    just points the hook at the new map (tests, a rebuilt app)."""
    import aiohttp

    _installed["map"] = omap
    if _installed.get("orig") is not None:
        return
    orig = aiohttp.ClientSession.__init__
    _installed["orig"] = orig

    def __init__(self: Any, *args: Any, **kwargs: Any) -> None:  # noqa: N807
        m = _installed.get("map")
        if m is not None:
            try:
                tc = m.trace_config(caller_module())
                kwargs["trace_configs"] = [*(kwargs.get("trace_configs") or []), tc]
            except Exception:  # noqa: BLE001 - never stop a session from opening
                log.exception("outbound hook failed")
        orig(self, *args, **kwargs)

    aiohttp.ClientSession.__init__ = __init__  # type: ignore[method-assign]
    _install_httpx()
    _install_http_client()


def _record(module: str, url: Any) -> None:
    m = _installed.get("map")
    if m is None:
        return
    try:
        m.record(url, module)
    except Exception:  # noqa: BLE001 - the map never breaks a request
        log.exception("outbound map record failed")


def _install_httpx() -> None:
    """The same hook for httpx and httpx2 (the Anthropic SDK's transport, whichever it ships with): a request event hook
    added to every client."""
    import importlib

    pairs = []
    for name in ("httpx", "httpx2"):
        try:
            mod = importlib.import_module(name)
        except ImportError:
            continue
        pairs += [(name, mod.Client, False), (name, mod.AsyncClient, True)]
    for name, cls, is_async in pairs:
        key = f"httpx:{name}.{cls.__name__}"
        if key in _installed:
            continue
        orig = cls.__init__
        _installed[key] = (cls, orig)

        def make(orig: Any, is_async: bool) -> Any:
            def __init__(self: Any, *args: Any, **kwargs: Any) -> None:  # noqa: N807
                try:
                    module = caller_module()
                    if is_async:
                        async def hook(request: Any) -> None:
                            _record(module, request.url)
                    else:
                        def hook(request: Any) -> None:  # type: ignore[misc]
                            _record(module, request.url)
                    hooks = dict(kwargs.get("event_hooks") or {})
                    hooks["request"] = [*(hooks.get("request") or []), hook]
                    kwargs["event_hooks"] = hooks
                except Exception:  # noqa: BLE001 - never stop a client from opening
                    log.exception("outbound httpx hook failed")
                orig(self, *args, **kwargs)
            return __init__

        cls.__init__ = make(orig, is_async)  # type: ignore[method-assign]


def _request_host(conn: Any, url: Any) -> str:
    """The host a ``putrequest`` is really for: an absolute URL's own host (a request through an HTTP proxy names its
    target there), else a tunnel's target (HTTPS through a proxy), else the connection's own host."""
    text = str(url or "")
    if text.lower().startswith(("http://", "https://")):
        return (urlsplit(text).hostname or "").lower()
    return str(getattr(conn, "_tunnel_host", None) or getattr(conn, "host", "") or "").strip("[]").lower()


def _install_http_client() -> None:
    """requests, urllib3, httplib2 and urllib all send through ``http.client.HTTPConnection.putrequest`` (urllib3's own
    connection class calls it through super()): one wrapper there records the host of every request they make."""
    import http.client

    if "http.client" in _installed:
        return
    cls = http.client.HTTPConnection
    orig = cls.putrequest
    _installed["http.client"] = (cls, orig)

    def putrequest(self: Any, method: str, url: str, *args: Any, **kwargs: Any) -> Any:
        try:
            host = _request_host(self, url)
            if host:
                scheme = "https" if isinstance(self, http.client.HTTPSConnection) else "http"
                _record(caller_module(), f"{scheme}://{'[' + host + ']' if ':' in host else host}/")
        except Exception:  # noqa: BLE001 - the map never breaks a request
            log.exception("outbound http.client hook failed")
        return orig(self, method, url, *args, **kwargs)

    cls.putrequest = putrequest  # type: ignore[method-assign]


def uninstall() -> None:
    import aiohttp

    orig = _installed.pop("orig", None)
    _installed.pop("map", None)
    if orig is not None:
        aiohttp.ClientSession.__init__ = orig  # type: ignore[method-assign]
    for key in [k for k in _installed if k.startswith("httpx:")]:
        cls, init = _installed.pop(key)
        cls.__init__ = init
    if "http.client" in _installed:
        cls, put = _installed.pop("http.client")
        cls.putrequest = put


def check_outbound(snap: dict[str, Any] | None, seen_before: list[str] | None,
                   seen_coverage: int | None = None) -> list[dict[str, Any]]:
    """Garlic: outside hosts never seen at the last sweep. The first sweep sets the baseline quietly, and so does the
    first sweep after the map learns to see more (``seen_coverage`` below the map's ``coverage``): those hosts were
    always there, just out of sight."""
    from .cos.securitywatch import check

    name = "Where Basil connects"
    if not snap:
        return [check("outbound", name, "unknown", "The outbound map isn't running.")]
    outside = [r for r in snap.get("hosts") or [] if not r.get("local")]
    if seen_before is None:
        return [check("outbound", name, "ok", f"Baseline set: {len(outside)} outside host"
                                              f"{'s' if len(outside) != 1 else ''} Basil's code talks to.")]
    known = set(seen_before)
    fresh = [r for r in outside if r["host"] not in known]
    if fresh and seen_coverage is not None and int(snap.get("coverage") or COVERAGE) > int(seen_coverage):
        names = ", ".join(r["host"] for r in fresh[:5]) + (f" and {len(fresh) - 5} more" if len(fresh) > 5 else "")
        return [check("outbound", name, "ok",
                      f"The map now also sees requests, httplib2 and urllib calls: {len(fresh)} host"
                      f"{'s' if len(fresh) != 1 else ''} Basil already talked to now show{'' if len(fresh) != 1 else 's'} "
                      f"up ({names}). Counted as known from here on.")]
    theirs = [r for r in fresh if not set(r.get("modules") or []) <= USER_DIRECTED]
    out: list[dict[str, Any]] = []
    for r in theirs[:5]:
        mods = ", ".join(m.removeprefix("basil.") for m in r.get("modules") or []) or "unknown"
        out.append(check("outbound", name, "warn",
                         f"First time Basil's code contacted {r['host']} ({r.get('count', 0)} request"
                         f"{'s' if r.get('count', 0) != 1 else ''}, from {mods}).",
                         fix="If you didn't add something that talks to it, ask Claude what in Basil calls it.",
                         key=f"outbound:{r['host']}", once=True))
    if not out:
        extra = f"; {len(fresh)} new from pages you asked me to watch" if fresh else ""
        out.append(check("outbound", name, "ok", f"No new outside hosts: {len(outside)} known{extra}."))
    return out


def register_outbound_tools(registry: Any, omap: OutboundMap) -> None:
    from .skills.registry import Tool, obj_schema

    async def outbound_map(a: dict[str, Any], c: Any) -> Any:
        snap = omap.snapshot()
        limit = max(1, min(int(a.get("limit") or 25), 100))
        return {**snap, "hosts": [{k: r[k] for k in ("host", "count", "modules", "local")} for r in snap["hosts"][:limit]]}

    registry.register(Tool(
        "outbound_map", "Every host Basil's own code has contacted (outside ones first), how many requests and which "
                        "part of Basil made them. Hosts only, never paths or contents.",
        obj_schema({"limit": {"type": "integer"}}), outbound_map, category="system", timeout_s=10))
