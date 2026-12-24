"""HTTP + WebSocket server for the HUD (aiohttp).

* ``/ws`` streams every bus event to the HUD and takes chat messages back.
* ``/api/...`` is a small REST API for state, devices, scenarios, voice, memory, skills,
  confirmations, tasks, open loops, notifications, gym, health, briefing and MCP status.
* ``/`` serves the built HUD from ``hud/dist``.

By default it binds to 127.0.0.1. Set BASIL_API_TOKEN to require a token on every request
(header ``X-Basil-Token`` or ``?token=``), which you should do before binding to your LAN.
"""
from __future__ import annotations

from . import paid

import asyncio
import base64
import contextlib
import faulthandler
import hashlib
import json
import logging
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from aiohttp import WSMsgType, web
import aiohttp.web_fileresponse as _fileresponse

from . import measure
from . import generic
from .app import BasilApp
from .atomic import disk_full
from .automations import web as automations_web
from .companion import host as beside_host
from .cos import billcheck, docsin
from .senses import web as senses_web
from .integrations import voicelog
from .claude_runner import handoff_running
from .brand import NAME, assistant, said
from .cos._extra import extra
from . import assistant_choice, feedback, garmin_link, house_choice, keybox, updates


# Big files (the 54 MB Android app, briefing audio) went out with Windows' TransmitFile, and Tailscale's proxy on this
# PC aborted them partway (the tablet's download stopped at 1.1 MB, WinError 10053). Plain chunked sends
# get through, so on Windows every file goes out that way.
if sys.platform == "win32":
    _fileresponse.NOSENDFILE = True  # type: ignore[misc]
from .brain import governor
from .brain.backup import LocalTrouble
from .brain.jobs import JOB_MODEL_KEY, job_costs
from .brain.local_engine import NUM_CTX
from .cos.discreet import PHONE_LABELS, SILENCE
from .doors import push_act_path, skips_token
from .events import Event
from .hal import sunrise_lamp
from .hal.offline import HouseOffline
from .integrations import health_import
from .memory.store import light_action
from .screens import Screen
from .redact import redact
from .security import ConfirmationError, same_secret, verify_pin, OWN_CODE
from .unblock import Unblock

log = logging.getLogger(__name__)
HUD_DIST = Path(__file__).resolve().parent.parent / "hud" / "dist"
APP_KEY = web.AppKey("basil", BasilApp)
CLIENTS_KEY = web.AppKey("clients", dict)  # websocket -> its Screen
STOP_KEY = web.AppKey("stop", asyncio.Event)  # set to stop serve(), which then reports a restart was asked for
LIVE_KEY = web.AppKey("device_connections", dict)  # device id -> the connections its open requests are on
DEVICE_KEY = web.RequestKey("device", str)  # the device key behind this request, by header or ticket
# who's asking, set by auth_middleware: "local" (this PC), "master" (the .env token), "device:<id>" (a device's own
# key, basil/devicekeys.py), "ticket", or "" (a route that needs no token)
AUTH_KEY = web.RequestKey("auth", str)
QUIET_TOPICS = {"brain.tool_input"}  # partial JSON deltas: too chatty for the HUD


MAX_HEALTH_UPLOAD = 1024 ** 3  # an Apple export of many years is a few hundred MB zipped


def _json(data: Any, status: int = 200) -> web.Response:
    return web.json_response(data, status=status, dumps=lambda d: json.dumps(d, default=str))


def _error(message: str, status: int = 400) -> web.Response:
    return _json({"error": message}, status)


async def _body(request: web.Request) -> dict[str, Any]:
    if not request.can_read_body:
        return {}
    try:
        data = await request.json()
    except json.JSONDecodeError as exc:
        raise web.HTTPBadRequest(text=f"bad JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise web.HTTPBadRequest(text="JSON body must be an object")
    return data


# Headers a proxy or tunnel adds on its way in: Tailscale serve, nginx and Apache with the usual lines, Caddy, Traefik,
# IIS ARR, Cloudflare Tunnel, Fastly, Envoy, ngrok, VS Code port forwarding. A browser on this PC sends none of them.
PROXY_HEADERS = ("X-Forwarded-For", "Forwarded", "X-Forwarded-Host", "X-Real-IP", "Tailscale-User-Login",
                 "Tailscale-User-Name", "Tailscale-Headers-Info", "X-Forwarded-Proto", "X-Forwarded-Port",
                 "X-Forwarded-Server", "X-Forwarded-Prefix", "Via", "X-Original-URL", "X-Original-Host", "X-Host",
                 "CF-Connecting-IP", "CF-Ray", "True-Client-IP", "X-Client-IP", "X-Cluster-Client-IP",
                 "Fastly-Client-IP", "X-ARR-LOG-ID", "X-ARR-SSL", "X-Envoy-External-Address")
LOOPBACK = ("127.0.0.1", "::1", "::ffff:127.0.0.1")
LOCAL_HOSTS = ("127.0.0.1", "localhost", "[::1]", "::1")
LOCAL_ORIGIN = re.compile(r"^https?://(?:127\.0\.0\.1|localhost|\[::1\])(?::\d{1,5})?$", re.I)
# a page from another port on this PC is another website (a dev server, another app's page): only Basil's own port
# counts, and the HUD's dev server, which proxies to Basil (hud/vite.config.ts). BASIL_DEV_ORIGIN_PORTS adds others.
DEV_ORIGIN_PORTS = frozenset({"5173"})


def local_origin(origin: str, host_header: str) -> bool:
    """A page on this PC, served by Basil itself (same port as the request) or the HUD's dev server (D15-13)."""
    origin = origin.strip()
    if not LOCAL_ORIGIN.match(origin):
        return False
    scheme, _, rest = origin.partition("://")
    port = rest.rsplit(":", 1)[1] if re.search(r":\d{1,5}$", rest) else ("443" if scheme.lower() == "https" else "80")
    host = host_header.strip()
    own = host.rsplit(":", 1)[1] if re.search(r":\d{1,5}$", host) else "80"
    extra = {p.strip() for p in os.environ.get("BASIL_DEV_ORIGIN_PORTS", "").split(",") if p.strip()}
    return port == own or port in DEV_ORIGIN_PORTS | extra


def from_another_site(request: web.Request) -> bool:
    """A request some other website's page made from a browser on this PC (browsers always say where a page
    came from on a cross-site POST or WebSocket). "null" counts: sandboxed frames and local files send it."""
    origin = request.headers.get("Origin")
    if origin is not None and not local_origin(origin, request.headers.get("Host", "")):
        return True
    return request.headers.get("Sec-Fetch-Site", "").strip().lower() == "cross-site"


def is_local_request(request: web.Request) -> bool:
    """True only for a browser on this PC talking to Basil directly. Anything that came through a
    proxy (Tailscale serve, a reverse proxy) or over the network is not local, even though a proxy
    on this machine connects from 127.0.0.1. Neither is a page from another website open in a browser
    here: without this, any site the user visits could post to Basil's API or read his event stream with no
    token (Garlic)."""
    if request.remote not in LOOPBACK:
        return False
    if os.environ.get("BASIL_BEHIND_PROXY") == "1":  # a hosting proxy whose headers we can't count on
        return False
    if proxied(request):
        return False
    if from_another_site(request):
        return False
    host = request.headers.get("Host", "").rsplit(":", 1)[0] if not request.headers.get("Host", "").startswith("[") \
        else request.headers.get("Host", "").split("]")[0] + "]"
    return host in LOCAL_HOSTS


def _is_push_act(request: web.Request) -> bool:
    """The one route a phone notification button may call without the API token: a POST carrying a single
    one-time action token (see push_actions). Nothing else under /api/push, and no other method."""
    return push_act_path(request.method, request.path)


def knock_source(request: web.Request) -> str:
    """Which device a request came from, for the wrong-token lockout. Behind Tailscale serve (which connects from
    this PC) that's the client address it forwards; otherwise the socket's own address. Hashed, so no address
    is kept in memory as-is. Only the last X-Forwarded-For entry counts: that's the one the proxy on this PC
    wrote. A proxy that adds to the header (nginx, a hosting proxy) keeps the client's own made-up entries in
    front of it, so the first one would let a guesser dodge the lockout, or aim it at someone else's address.
    In Docker every request can arrive from the network's gateway, a LAN caller's too (Docker Desktop), so the
    gateway's header is never trusted: they share one source, and _through_lockout lets a long token or a device's
    own key through a lockout."""
    import hashlib

    addr = request.remote or ""
    if addr in LOOPBACK:
        # every header line: some proxies add their own line instead of appending to the client's
        fwd = ",".join(request.headers.getall("X-Forwarded-For", [])).split(",")[-1].strip()
        addr = fwd or request.headers.get("X-Real-IP", "").strip() or addr
    return hashlib.sha256(addr.encode()).hexdigest()[:16]


def proxied(request: web.Request) -> bool:
    """The request says it came through a proxy or tunnel on this PC, or it was sent the way nginx's bare
    ``proxy_pass`` sends one (HTTP/1.0, Host rewritten, nothing added): no browser has spoken HTTP/1.0 in decades."""
    return any(h in request.headers for h in PROXY_HEADERS) or request.version < (1, 1)


def _host_name(host_header: str) -> str:
    host = host_header.strip().lower()
    return host.split("]")[0] + "]" if host.startswith("[") else host.rsplit(":", 1)[0]


def tokenless_refusal(request: web.Request) -> str | None:
    """With no BASIL_API_TOKEN set, Basil only listens on this PC, but a browser here still visits other
    sites. Two tricks would let one of them use Basil's API with no token at all (threat model, SECURITY.md
    T2/T3): a cross-site POST or WebSocket (CSRF), and DNS rebinding, where evil.example re-points at
    127.0.0.1 so its page reads Basil as "same origin" (the Host header still says evil.example). Refuse
    both. Basil's own pages on this PC are unaffected. Another device (a Tailscale name) always needs a token."""
    host = _host_name(request.headers.get("Host", ""))
    if host.endswith(".ts.net"):
        return "to use Tactwell from another device, press Connect a phone in Tactwell on the PC first"
    # tokenless Tactwell listens on this PC only, so a caller anywhere else (a container, a host set by hand) is
    # never trusted on a Host header it wrote itself
    if request.remote not in LOOPBACK:
        return "not on this PC: press Connect a phone in Tactwell on the PC first"
    # a proxy on this PC (Tailscale serve, a reverse proxy) connects from 127.0.0.1 and may pass a local Host,
    # but its own headers (or nginx's HTTP/1.0) say another device sent the request
    if os.environ.get("BASIL_BEHIND_PROXY") == "1" or proxied(request):
        return "came through a proxy: press Connect a phone in Tactwell on the PC first"
    if host not in LOCAL_HOSTS:
        return "unknown host (DNS rebinding?)"
    origin = (request.headers.get("Origin") or "").strip()
    if origin:
        same = origin.lower().split("://", 1)[-1].rstrip("/") == request.headers.get("Host", "").strip().lower()
        if not same and not local_origin(origin, request.headers.get("Host", "")):
            return "request from another website"
    if request.headers.get("Sec-Fetch-Site", "").strip().lower() == "cross-site":
        return "request from another website"
    return None


def _device_key(app: web.Application, header: str) -> str | None:
    """The device a per-device key belongs to (basil/devicekeys.py), or None. Fail-safe: any trouble reading the
    keys means "not a device key", so the master token always keeps working."""
    keys = getattr(app[APP_KEY], "device_keys", None)
    if keys is None:
        return None
    try:
        return keys.check(header)
    except Exception:  # noqa: BLE001
        log.debug("device key check failed", exc_info=True)
        return None


def strong_token(token: str) -> bool:
    """Too long and varied to guess over the network: 32 or more characters, 10 or more different ones. What
    Connect a phone and docs/LINUX.md make (secrets.token_urlsafe(32)) has 43."""
    return len(token) >= 32 and len(set(token)) >= 10


def _through_lockout(app: web.Application, header: str, token: str) -> bool:
    """A lockout is there to stop guessing. Every device behind Docker's port forward, or behind a proxy that doesn't
    name the device, shares one address, so one device's wrong tokens locked them all out, right token and all.
    A token too long to guess needs no such guard: the right one and a device's own key (always long) get in.
    A short token keeps the full lockout."""
    if not header:
        return False
    if strong_token(token) and same_secret(header, token):
        return True
    return _device_key(app, header) is not None


# what a link's ticket opens: the pictures and sound a page can only name by URL (hud/src/api.ts withToken). It used to
# open every read, so ten minutes of one leaked camera link was the user's memories, health and live chat (Dec 22).
TICKET_PATHS = re.compile(r"/api/(?:cameras/thumbs/[^/]+|cameras/[^/]+/frame\.jpg|briefing/episodes/[^/]+|home/photo/[^/]+)")


@web.middleware
async def owner_middleware(request: web.Request, handler: Any) -> web.StreamResponse:
    """A new install has no routes for the owner's own features."""
    if request.app[APP_KEY].generic and generic.hidden_route(request.path):
        return _error("not part of this install", 404)
    return await handler(request)


@web.middleware
async def auth_middleware(request: web.Request, handler: Any) -> web.StreamResponse:
    token = request.app[APP_KEY].settings.api_token
    request[AUTH_KEY] = ""
    if not token and request.path.startswith(("/api", "/ws")):
        why = tokenless_refusal(request)
        if why:
            knocks = getattr(request.app[APP_KEY], "knocks", None)
            if knocks is not None:
                knocks.add("a web page", request.path)
            return _error(f"refused: {why}", 403)
    # skips_token is the same rule Garlic's door drift check walks the router with (basil/doors.py)
    local = is_local_request(request)
    if local:
        request[AUTH_KEY] = "local"
    if token and not skips_token(request.method, request.path) and not local:
        knocks = getattr(request.app[APP_KEY], "knocks", None)
        source = knock_source(request)
        header = request.headers.get("X-Basil-Token", "")
        if not header and request.query.get("ticket"):
            pass  # a live ticket was minted with the token: a lockout never stops one (checked below)
        elif knocks is not None and hasattr(knocks, "locked_for") and (wait := knocks.locked_for(source)) \
                and not _through_lockout(request.app, header, token):
            return web.json_response({"error": "too many wrong tokens from this device; try again later"},
                                     status=429, headers={"Retry-After": str(wait)})
        harmless = False  # refused, but not a guess at the token: never counted toward a lockout
        if header:
            ok = same_secret(header, token)
            if ok:
                request[AUTH_KEY] = "master"
            elif (device := _device_key(request.app, header)) is not None:
                ok, request[AUTH_KEY] = True, f"device:{device}"  # this device's own revocable key
                request[DEVICE_KEY] = device
        elif request.query.get("ticket"):  # a short-lived, read-only ticket instead of the token in the URL
            book, given = _tickets(request.app), request.query["ticket"]
            if book.is_socket(given):  # opens /ws once and nothing else; that socket may send chat
                ok = request.path == "/ws" and book.spend(given, request.method)
                request[AUTH_KEY] = "socket" if ok else ""
            else:
                ok = bool(TICKET_PATHS.fullmatch(request.path)) and book.valid(given, request.method)
                request[AUTH_KEY] = "ticket" if ok else ""
            if ok and (owner := book.device_of(given)):
                if request.app[APP_KEY].device_keys.revoked(owner):  # revoking a device voids its tickets (SR7)
                    ok, request[AUTH_KEY] = False, ""
                else:
                    request[DEVICE_KEY] = owner
            # a ticket is never the token: an old or made-up one says nothing about the token, so it's refused
            # without counting (open HUDs after a restart locked the tablet station out, voice included)
            harmless = not ok
        else:  # the old ?token= on URLs: accepted until the grace date, so tablets and phones can update
            given = request.query.get("token", "")
            ok = bool(given) and query_token_allowed() and same_secret(given, token)
            request[AUTH_KEY] = "master" if ok else ""
            # the right token past the grace date, or a device's own key (a page builds its first links before
            # its first ticket arrives): refused, since a key never goes in a URL, but it isn't a guess
            harmless = not ok and bool(given) and (same_secret(given, token)
                                                   or _device_key(request.app, given) is not None)
        if not ok:
            if knocks is not None and not harmless:  # Garlic counts these (never the token tried)
                via = "tailscale" if "Tailscale-User-Login" in request.headers else \
                    "a proxy" if proxied(request) else \
                    "a web page" if from_another_site(request) else "the network"
                knocks.add(via, request.path)
                if hasattr(knocks, "fail") and knocks.fail(source):
                    log.warning("locked out a device after %d wrong tokens in a minute (%s)", knocks.LOCK_AFTER, via)
            return _error("missing or wrong API token", 401)
    owner = request.get(DEVICE_KEY, "")
    if not owner:
        return await handler(request)
    # a long request (the event socket, the surround stream) is remembered, so revoking the device drops it (SR7)
    live = request.app[LIVE_KEY].setdefault(owner, set())
    conn = request.transport
    live.add(conn)
    try:
        return await handler(request)
    finally:
        live.discard(conn)


# the Basil Android app as the overnight builder ships it (outside data/); the download serves whichever is newer
DIST_APK = Path(__file__).resolve().parent.parent / "dist" / "android" / "basil-android.apk"


def phone_room(request: web.Request) -> str:
    """Whose voice turn this is on the app's path: a wall station names itself (``?station=tablet``, the living
    room tablet), so its turns are its own conversation and Basil never calls it "your phone"; without a
    name it's the phone in the user's pocket."""
    from .voice.stations import clean_name

    return clean_name(request.query.get("station")) or "phone"


_GREETED = re.compile(r"\W*(?:hey|hi|okay|ok)\b", re.I)


def nearly_named(heard: str) -> bool:
    """Words that open the way a misheard "hey" and the assistant's chosen name do: a greeting, or a first word close
    to the name ("Hassle, what time is it?" for Basil, "Junebug, is the door locked?" for Juniper)."""
    first = re.match(r"\W*([A-Za-z']{4,})", heard)
    name = (assistant().split() or [NAME])[0].lower()
    return bool(_GREETED.match(heard) or first and SequenceMatcher(None, first[1].lower(), name).ratio() >= 0.5)


async def wake_heard(request: web.Request, voice: Any, heard: str, room: str) -> bool:
    """A station that woke on a guessed "hey basil" (``?wake=heard``: mid-phrase) needs the wake word in what was
    heard, the PC mic's rule: the tablet's tiny wake grammar forces room talk and songs onto "hey basil". Words that
    nearly have it get the meant-for-me check instead of being thrown away (half of a clear voice's questions were).
    A finished phrase (``wake=finished``), a follow-up, a tap on Talk and the phone in the user's pocket need none."""
    if request.query.get("wake") != "heard":
        return True
    try:
        if voice.answers(heard, room, True):
            return True
    except Exception:  # noqa: BLE001 - never lose a real question to a failed check
        return True
    try:
        return nearly_named(heard) and bool(await voice.addressed(heard, room, fresh=True))
    except Exception:  # noqa: BLE001 - a guess the check can't settle stays a guess
        return False


async def finished_wake_meant(request: web.Request, voice: Any, heard: str, room: str) -> bool:
    """A station sure of its "hey basil" (``?wake=finished``) whose words don't have the name in them: meant for Basil,
    or a song, a TV, people talking? The tablet took the user's mom's "It's really good. You can model that
    past certain" for a whole "hey basil" and Basil answered it. The app keeps 1.5 s from before the wake, so the user's own
    "hey basil" is in the words almost always; that costs nothing, and only words without it are asked about."""
    if request.query.get("wake") != "finished":
        return True
    try:
        if voice.wake.match(heard)[0]:
            return True
        return bool(await voice.addressed(heard, room, fresh=True))
    except Exception:  # noqa: BLE001 - never lose a real question to a failed check
        return True


def phone_text(data: Any) -> str | None:
    """What a device heard for itself ({"text": ...}), tidied and capped; None when there's nothing usable."""
    if not isinstance(data, dict):
        return None
    text = " ".join(str(data.get("text") or "").split())[:500]
    return text or None


def newest_apk(paths: list[Path]) -> Path | None:
    """The most recently built of the APKs that exist, or None when none has been built."""
    found = [p for p in paths if p.is_file()]
    return max(found, key=lambda p: p.stat().st_mtime) if found else None


QUERY_TOKEN_UNTIL = "2027-01-15"  # after this, ?token= on /api and /ws URLs stops working (tickets only)


def query_token_allowed(today: str | None = None) -> bool:
    from datetime import date

    return (today or date.today().isoformat()) <= QUERY_TOKEN_UNTIL


def _tickets(app: web.Application) -> Any:
    from .tickets import TicketBook

    book = getattr(app[APP_KEY], "tickets", None)
    if book is None:  # signed with a key made from the API token, so tickets survive a restart
        book = app[APP_KEY].tickets = TicketBook(secret=getattr(app[APP_KEY].settings, "api_token", "") or "")
    return book


@web.middleware
async def public_name(request: web.Request, handler: Any) -> web.StreamResponse:
    """Every JSON answer says the public name (see brand)."""
    resp = await handler(request)
    if isinstance(resp, web.Response) and resp.content_type == "application/json" and isinstance(resp.body, bytes):
        resp.body = said(resp.body)
    return resp


# posted by devices and helpers on their own, not by a person pressing something
DEVICE_REPORTS = re.compile(r"/api/(inbox/ingest|stations/heartbeat|health/recovery|cameras/[^/]+/upload)$")


@web.middleware
async def asked_middleware(request: web.Request, handler: Any) -> web.StreamResponse:
    """A change request from a screen is the user asking; reading a page or a device report is not."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return await handler(request)
    with paid.unattended() if DEVICE_REPORTS.search(request.path) else paid.asked():
        return await handler(request)


@web.middleware
async def error_middleware(request: web.Request, handler: Any) -> web.StreamResponse:
    try:
        return await handler(request)
    except web.HTTPException:
        raise
    except KeyError as exc:
        return _error(str(exc).strip("'\""), 404)
    except (ValueError, ConfirmationError, PermissionError) as exc:
        return _error(str(exc), 400)
    except Exception as exc:  # noqa: BLE001
        log.exception("request failed: %s", request.path)
        return _error(_failed(exc), 507 if disk_full(exc) else 500)


def _failed(exc: BaseException) -> str:
    """What broke, for the person who asked: a full disk in plain words, and never a secret."""
    if disk_full(exc):
        return "This PC's disk is full, so nothing was saved. Free some space, then ask again."
    if isinstance(exc, LocalTrouble):
        return str(exc)
    return redact(f"{type(exc).__name__}: {exc}")


# Every response carries these (threat model: no other site can frame the HUD or run script in it, and a URL
# that still carries ?token= or ?ticket= never leaks in a Referer). The HUD loads only its own bundle plus the
# Geist fonts from Google Fonts; React sets inline style attributes, so styles allow 'unsafe-inline' (scripts never).
CSP = "; ".join((
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
    "font-src 'self' data: https://fonts.gstatic.com",
    "img-src 'self' data: blob: https://i.scdn.co",  # i.scdn.co: Spotify's album art, the Music card's only outside image
    "media-src 'self' data: blob:",
    "connect-src 'self'",
    "worker-src 'self'",
    "manifest-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
))
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
    # the mic (voice, brain dump), the camera (a photo to Basil), location (place reminders) and keeping the wall
    # screen awake: Basil's own pages only; everything else off
    "Permissions-Policy": "microphone=(self), camera=(self), geolocation=(self), screen-wake-lock=(self), "
                          "payment=(), usb=(), serial=(), bluetooth=(), hid=(), midi=(), display-capture=(), "
                          "browsing-topics=(), interest-cohort=()",
}


PARTIAL_MAX_BYTES = 32_000 * 30 + 44  # 30 s of 16 kHz mono, 16-bit


HOST_OK = re.compile(r"^[A-Za-z0-9.\-]+(:\d{1,5})?$|^\[[0-9a-fA-F:]+\](:\d{1,5})?$")


async def _security_headers(request: web.Request, response: web.StreamResponse) -> None:
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    host = request.headers.get("Host", "").strip()
    if HOST_OK.match(host):  # the event socket on this same host, spelled out (older browsers' 'self' skips ws:)
        response.headers["Content-Security-Policy"] = CSP.replace(
            "connect-src 'self'", f"connect-src 'self' ws://{host} wss://{host}")


# Vite names every built file by its content hash, so a file under /assets never changes: the phone may keep it for a
# year and never ask for it again. index.html stays no-cache, so a new build is picked up on the next open, and the
# old builds' files stay in dist (vite.config.ts), so a phone mid-update still finds its lazy pieces. The compressed
# copies (.br, .gz) that `npm run build` writes beside them are sent by aiohttp's FileResponse on its own.
ASSET_CACHE = "private, max-age=31536000, immutable"


async def _asset_cache(request: web.Request, response: web.StreamResponse) -> None:
    if request.path.startswith("/assets/") and response.status in (200, 206, 304):
        response.headers["Cache-Control"] = ASSET_CACHE


def _hud_file(request: web.Request, path: Path, content_type: str) -> web.Response:
    """index.html and the root files (sw.js, the manifest, icons), tagged by their bytes and re-checked on every open.

    build_release.py stamps every file in the zip 1980-01-01 and index.html is often the same size from one build to
    the next, so aiohttp's ETag (time and size) never changed: after an update the browser kept getting 304 and ran
    the old dashboard until Ctrl+F5. A tag from the content changes with the build, and an old browser's tag from
    0.1.4 never matches it. These files are small, so reading them per request costs nothing worth keeping."""
    body = path.read_bytes()
    tag = '"' + hashlib.sha256(body).hexdigest()[:32] + '"'
    headers = {"ETag": tag, "Cache-Control": "no-cache"}
    asked = {t.strip().removeprefix("W/") for t in request.headers.get("If-None-Match", "").split(",")}
    if tag in asked:
        return web.Response(status=304, headers=headers)
    return web.Response(body=body, headers={**headers, "Content-Type": content_type})


def create_app(basil: BasilApp) -> web.Application:
    app = web.Application(middlewares=[auth_middleware, public_name, error_middleware, asked_middleware, owner_middleware], client_max_size=25 * 1024 * 1024)
    app.on_response_prepare.append(_security_headers)
    app.on_response_prepare.append(_asset_cache)
    app[APP_KEY] = basil
    app[CLIENTS_KEY] = {}
    basil.screens_fn = lambda: len(app[CLIENTS_KEY])
    app[LIVE_KEY] = {}
    r = app.router

    # ------------------------------------------------------------------ websocket
    async def broadcast(event: Event) -> None:
        if event.topic in QUIET_TOPICS or not app[CLIENTS_KEY]:
            return
        message = json.dumps({"type": "event", **event.to_dict()}, default=str)
        for screen in list(app[CLIENTS_KEY].values()):
            screen.send(message)  # queued only: a publish never waits on a screen

    async def ws_handler(request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        transport = request.transport
        screen = app[CLIENTS_KEY][ws] = Screen(ws, transport.abort if transport else lambda: None)
        try:
            screen.send(json.dumps({"type": "hello", "state": await basil.state()}, default=str))
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    data = json.loads(msg.data)
                except json.JSONDecodeError:
                    screen.send(json.dumps({"type": "error", "error": "bad JSON"}))
                    continue
                if data.get("type") == "chat" and str(data.get("text", "")).strip():
                    if first_time(data):
                        basil.bus.spawn(_chat_task(screen, data), name="ws-chat")
                elif data.get("type") == "ping":
                    screen.send(json.dumps({"type": "pong"}))
        finally:
            app[CLIENTS_KEY].pop(ws, None)
            screen.close()
        return ws

    seen_chats: dict[str, None] = {}  # ids of the newest typed messages, oldest first

    def first_time(data: dict[str, Any]) -> bool:
        """False when this typed message already reached Basil: a screen on a bad line resends what it isn't sure
        arrived. A message without an id always counts."""
        mid = str(data.get("id") or "")[:64]
        if not mid:
            return True
        if mid in seen_chats:
            return False
        seen_chats[mid] = None
        if len(seen_chats) > 500:
            del seen_chats[next(iter(seen_chats))]
        return True

    async def _chat_task(screen: Screen, data: dict[str, Any]) -> None:
        from .cos import braindump
        from .voice.pipeline import CURRENT_CLIENT

        braindump.WRITTEN.set(braindump.written_at(data.get("written"), basil.clock.now()))  # this task only
        # the HUD that typed it: "show me the plan" moves that screen only, and a spoken reply plays there
        token = CURRENT_CLIENT.set(str(data.get("client") or "")[:64] or None)
        try:
            reply = await basil.chat(str(data["text"]), session=data.get("session", "console"), source="hud")
            screen.send(json.dumps({"type": "reply", "reply": reply}, default=str))  # after the turn's events
        except Exception as exc:  # noqa: BLE001
            seen_chats.pop(str(data.get("id") or "")[:64], None)  # it failed: sending it again is fine
            screen.send(json.dumps({"type": "error", "error": _failed(exc)}))
        finally:
            CURRENT_CLIENT.reset(token)

    unsub = basil.bus.subscribe("*", broadcast)

    async def on_shutdown(_: web.Application) -> None:
        unsub()
        for ws, screen in list(app[CLIENTS_KEY].items()):
            screen.close()
            with contextlib.suppress(Exception):  # a stuck screen mustn't hold up shutdown
                await asyncio.wait_for(ws.close(), 2)

    app.on_shutdown.append(on_shutdown)
    r.add_get("/ws", ws_handler)

    # ------------------------------------------------------------------ state and devices
    async def ping(request: web.Request) -> web.Response:
        # "busy": replies to the user in progress and how long since they last spoke, for a planned restart to wait on
        return _json({"ok": True, "hardware": basil.hardware.mode, "brain": basil.brain.available,
                      "busy": basil.busy.state()})

    async def state(request: web.Request) -> web.Response:
        return _json(await basil.state())

    async def user_name_set(request: web.Request) -> web.Response:
        data = await _body(request)
        name = basil.set_user_name(None if data.get("skip") else str(data.get("name") or ""))
        return _json({"user_name": name, "needs_name": basil.needs_name()})

    async def device(request: web.Request) -> web.Response:
        data = await _body(request)
        home = basil.hardware.home
        kind = data.get("kind")
        if kind == "light":
            result = await home.set_light(data["room"], data.get("on"), data.get("brightness"), data.get("color"),
                                          source="hud")
        elif kind == "lock":
            if data.get("locked") is False:
                return _json(await _registry_call("set_lock", {"door": data["door"], "locked": False}))
            result = await home.set_lock(data["door"], True, source="hud")
        elif kind == "garage":
            if data.get("open") is True:
                return _json(await _registry_call("set_garage", {"open": True}))
            result = await home.set_garage(False, source="hud")
        elif kind == "thermostat":
            result = await home.set_thermostat(data.get("target_f"), data.get("mode"), source="hud")
        elif kind == "mode":
            result = await home.set_house_mode(data["mode"], source="hud")
        elif kind == "motion" and hasattr(home, "trigger_motion"):
            result = await home.trigger_motion(data["room"], bool(data.get("active", True)), source="hud")
        else:
            return _error("kind must be light, lock, garage, thermostat, mode or motion (simulator)")
        # The user's own taps: routines and the skill writer read this log
        if kind == "light":
            on = data.get("on") is not False
            basil.memory.log_action(f"light.{data['room']}", light_action(on, data.get("brightness")), source="hud")
        elif kind == "thermostat" and data.get("target_f") is not None:
            basil.memory.log_action("thermostat", f"{round(float(data['target_f']))}F", source="hud")
        elif kind == "mode":
            basil.memory.log_action("house_mode", data["mode"], source="hud")
        return _json(result)

    async def _registry_call(name: str, args: dict[str, Any]) -> Any:
        """Unlocking and opening go through the same gate as the model's tools."""
        from .skills.registry import ToolContext

        result = await basil.registry.execute(name, args, ToolContext(session="hud", source="hud"))
        return result.data if result.data is not None else {"result": result.content, "is_error": result.is_error}

    async def scenarios(request: web.Request) -> web.Response:
        if basil.scenarios is None:
            return _json([])
        return _json(basil.scenarios.list())

    async def simulate(request: web.Request) -> web.Response:
        if basil.scenarios is None:
            return _error("scenarios only run in simulator mode", 409)
        result = await basil.scenarios.run(request.match_info["key"])
        await basil.vision.poll_once()
        return _json(result)

    r.add_get("/api/ping", ping)
    r.add_get("/api/state", state)

    async def station_alone(request: web.Request) -> web.Response:
        """May a shared screen show a personal card? Only a yes or no; the reason stays in the debug log."""
        read = await basil.closeness.alone.read(request.query.get("room") or "living_room")
        return _json({"alone": read["alone"] is True})

    r.add_get("/api/station/alone", station_alone)
    r.add_post("/api/user-name", user_name_set)
    async def undo_peek(request: web.Request) -> web.Response:
        return _json(basil.undo.peek())

    async def undo_last(request: web.Request) -> web.Response:
        entry = (await _body(request)).get("id")  # a notice's Undo names its own entry; none means the newest
        if entry is not None and (not isinstance(entry, int) or isinstance(entry, bool)):
            return _error("id must be a number", 400)
        return _json(await basil.undo.undo(entry))  # never unlocks or opens: those stay behind the confirmation gate

    async def newsletters(request: web.Request) -> web.Response:
        basil.newsletters.maybe_refresh()  # a day-old copy refreshes in the background
        return _json(basil.newsletters.snapshot())

    async def newsletters_scan(request: web.Request) -> web.Response:
        try:
            return _json(await basil.newsletters.scan())
        except Exception as exc:  # noqa: BLE001
            return _error(f"couldn't read Gmail: {exc}", 502)

    async def newsletters_mark(request: web.Request) -> web.Response:
        data = await _body(request)
        try:  # bookkeeping only: Basil never unsubscribes; the user does it on the sender's page
            return _json(basil.newsletters.mark(str(data.get("addr", "")), str(data.get("status", ""))))
        except ValueError as exc:
            return _error(str(exc))

    r.add_get("/api/newsletters", newsletters)
    r.add_post("/api/newsletters/scan", newsletters_scan)
    r.add_post("/api/newsletters/mark", newsletters_mark)
    r.add_post("/api/device", device)
    r.add_get("/api/undo", undo_peek)
    r.add_post("/api/undo", undo_last)
    r.add_get("/api/scenarios", scenarios)
    r.add_post("/api/simulate/{key}", simulate)

    # ------------------------------------------------------------------ cameras and vision
    async def cameras(request: web.Request) -> web.Response:
        cams = await basil.hardware.cameras.list_cameras()
        seen = basil.vision.latest
        return _json([{**c, "latest": (e := seen.get(c["id"], {})).get("analysis"),
                       "analysed_at": e.get("analysed_at"), "error": e.get("error")} for c in cams])

    async def frame(request: web.Request) -> web.Response:
        jpeg = await basil.hardware.cameras.get_frame(request.match_info["cam"])
        if jpeg is None:
            return _error("no frame from that camera", 404)
        return web.Response(body=jpeg, content_type="image/jpeg", headers={"Cache-Control": "no-store"})

    async def upload(request: web.Request) -> web.Response:
        cams = basil.hardware.cameras
        if not hasattr(cams, "upload"):
            return _error("uploads only work with simulated cameras", 409)
        data = await request.read()
        if not data:
            return _error("send the image bytes as the request body")
        return _json(await cams.upload(request.match_info["cam"], data))

    async def clear_upload(request: web.Request) -> web.Response:
        cams = basil.hardware.cameras
        return _json({"cleared": bool(hasattr(cams, "clear_upload") and cams.clear_upload(request.match_info["cam"]))})

    async def analyze(request: web.Request) -> web.Response:
        data = await _body(request)
        return _json(await basil.vision.analyze_now(request.match_info["cam"], data.get("question")))

    async def camera_summaries(request: web.Request) -> web.Response:
        return _json(basil.camera_memory.summaries())

    async def camera_thumb(request: web.Request) -> web.StreamResponse:
        path = basil.camera_memory.picture(request.match_info["name"])
        return web.FileResponse(path) if path else _error("no picture for that event", 404)

    r.add_get("/api/cameras", cameras)
    r.add_get("/api/cameras/events", camera_summaries)
    r.add_get("/api/cameras/thumbs/{name}", camera_thumb)
    r.add_get("/api/cameras/{cam}/frame.jpg", frame)
    r.add_post("/api/cameras/{cam}/upload", upload)
    r.add_delete("/api/cameras/{cam}/upload", clear_upload)
    r.add_post("/api/cameras/{cam}/analyze", analyze)

    # ------------------------------------------------------------------ chat and voice
    async def chat(request: web.Request) -> web.Response:
        from .share_images import chat_text, decode_images

        data = await _body(request)
        images = decode_images(data.get("images"))  # screenshots shared from the phone (checked, sniffed, capped)
        text = chat_text(str(data.get("text", "")), images)
        if not text:
            return _error("text is required")
        from .voice.pipeline import CURRENT_CLIENT

        if not first_time(data):
            return _json({"duplicate": True})
        token = CURRENT_CLIENT.set(str(data.get("client") or "")[:64] or None)  # the asking HUD, as over the socket
        try:
            return _json(await basil.chat(text, session=data.get("session", "console"), source="hud",
                                          images=images or None))
        except Exception:
            seen_chats.pop(str(data.get("id") or "")[:64], None)  # it failed: sending it again is fine
            raise
        finally:
            CURRENT_CLIENT.reset(token)

    async def share_target(request: web.Request) -> web.Response:
        """The phone's share sheet, when Basil's service worker didn't catch it first: carry the text over to
        the chat. Stores nothing, so it needs no token (it only redirects)."""
        from .share_images import share_redirect

        fields: dict[str, str] = {}
        had_file = False
        try:
            form = await request.post()
            for key in ("title", "text", "url"):
                if isinstance(form.get(key), str):
                    fields[key] = str(form[key])
            had_file = any(not isinstance(v, str) for v in form.values())
        except Exception:  # noqa: BLE001  (a malformed share still lands in the chat)
            log.debug("share-target form unreadable", exc_info=True)
        raise web.HTTPSeeOther(share_redirect(fields, had_file))

    async def voice(request: web.Request) -> web.Response:
        audio = await request.read()
        wake = request.query.get("wake", "0") in ("1", "true", "yes")
        from .voice.pipeline import CURRENT_CLIENT
        from .voice.stations import clean_name, wav_level

        station = clean_name(request.query.get("station"))
        room = request.query.get("room") or station or "living_room"
        here = is_local_request(request)
        log.info("voice clip from a HUD: %.1f s, %s%s%s", max(0, len(audio) - 44) / 32000, station or room,
                 " on this PC" if here else "", ", always listening" if wake else "")
        # This PC's own listener (BASIL_LOCAL_MIC) owns this PC's mic. An always-listening clip from a HUD on this
        # same PC is a second, worse copy: Chrome's auto-gain lifts a quiet room (and whatever's left of Spotify)
        # into endless "speech", so it sent 20 s clips back to back. Turned away before transcribing;
        # Talk pressed on that HUD (no wake) still works.
        if wake and not station and here and getattr(basil, "mic", None) is not None:
            return _json({"heard": "", "reply": "", "handled_by": "pc_mic", "spoken": {}})
        # Several always-listening stations can hear the same "Basil, ...": only the loudest one answers.
        if station and wake and not await basil.stations.claim(station, wav_level(audio)):
            return _json({"heard": "", "reply": "", "handled_by": "other_station", "spoken": {}})
        from .hal.simulator import ASKED_AT_PC

        token = CURRENT_CLIENT.set(request.query.get("client") or None)  # reply plays only on the asking HUD
        at_pc = ASKED_AT_PC.set(here and not station)  # ...and on the HUD here, out of this PC's desk mic
        # a clip from the HUD's follow-up mic (opened by itself after a spoken answer): answered only if it was
        # meant for Basil, not someone else in the room
        follow = request.query.get("follow", "0") in ("1", "true", "yes")
        # the talk button: with neither this nor ``wake`` a clip can be hands-free listening, which hears the room too
        pressed = not wake and not follow and request.query.get("pressed") == "1"
        try:
            result = await basil.voice.handle_audio(audio, room=room, require_wake=wake,
                                                    **({"implicit": True} if follow else {}),
                                                    **({"pressed": True} if pressed else {}))
        finally:
            ASKED_AT_PC.reset(at_pc)
            CURRENT_CLIENT.reset(token)
        await heard_at_station(station, result.handled_by)
        return _json(result.to_dict())

    partial_busy = asyncio.Lock()  # one half-finished clip at a time: the words so far never slow the real answer

    async def voice_partial(request: web.Request) -> web.Response:
        """The words so far while a phone's talk button is held: a WAV in, its text out. Transcribed on this PC and
        forgotten: nothing is saved, answered or acted on. Busy, too long or no speech engine: no words this time."""
        if partial_busy.locked() or (request.content_length or 0) > PARTIAL_MAX_BYTES:
            return _json({"text": ""})
        async with partial_busy:
            audio = await request.read()
            if not audio or len(audio) > PARTIAL_MAX_BYTES:
                return _json({"text": ""})
            try:
                return _json({"text": (await basil.voice.stt.transcribe(audio)).strip()})
            except Exception as exc:  # noqa: BLE001 - live words are a nicety; the whole clip still gets its answer
                log.info("no live words this time (%s)", type(exc).__name__)
                return _json({"text": ""})

    async def heard_at_station(station: str, handled_by: str) -> None:
        """The user was answered at a station, so announcements follow them there. "phone" is their pocket, not a station."""
        if station and station != "phone" and handled_by not in ("ignored", "error"):
            basil.stations.heard(station)
            await basil.bus.publish("station.heard", {"station": station, "active": basil.stations.active()})

    async def voice_phone(request: web.Request) -> web.Response:
        """The Basil phone app (Hey Basil, screen locked): a WAV in, and back the words Basil heard, his reply and
        the reply spoken as audio, so the phone plays it itself. Nothing plays on the HUDs."""
        import base64

        from .voice.pipeline import CURRENT_CLIENT

        audio = await request.read()
        measure.HEARD_AT.set(time.monotonic())
        if not audio:
            return _error("no audio", 400)
        client = request.query.get("client") or "android"
        room = phone_room(request)
        token = CURRENT_CLIENT.set(client)
        try:
            try:
                heard = (await basil.voice.stt.transcribe(audio)).strip()
            except Exception as exc:  # noqa: BLE001
                return _json({"heard": "", "reply": "", "handled_by": "error", "error": _failed(exc)})
            if not heard or basil.voice.duplicate(heard) or not await wake_heard(request, basil.voice, heard, room):
                return _json({"heard": heard, "reply": "", "handled_by": "ignored"})
            if request.query.get("wake") == "follow" and not await basil.voice.addressed(heard, room):
                return _json({"heard": heard, "reply": "", "handled_by": "ignored"})
            if not await finished_wake_meant(request, basil.voice, heard, room):
                return _json({"heard": heard, "reply": "", "handled_by": "ignored"})
            await basil.bus.publish("voice.transcript", {"room": room, "text": await basil.voice.shown(heard),
                                                         "client": client})
            result = await basil.voice.handle_text(heard, room=room, speak=False, checked=True)
        finally:
            CURRENT_CLIENT.reset(token)
        await heard_at_station(room, result.handled_by)
        out: dict[str, Any] = {"heard": result.heard, "reply": result.reply, "handled_by": result.handled_by}
        if result.reply and room == "phone" and basil.discreet.active:
            out.update(audio_b64=base64.b64encode(SILENCE).decode(), mime="audio/wav", volume=1.0)
            await push_quietly(result.reply)
        elif result.reply:
            speech = await basil.tts.render(result.reply)
            if speech.audio is not None:
                from .voice.audio import lead_silence

                # the phone's speaker starts cold: the first words would go waking it up (as in _ClipSink)
                out.update(audio_b64=base64.b64encode(lead_silence(speech.audio)).decode(), mime=speech.mime)
            out["volume"] = basil.voice.night_volume if basil.voice.soft() else 1.0
        return _json(out)

    async def push_quietly(reply: str) -> None:
        """Discreet mode: the words go to the phone's notifications, with no sound."""
        try:
            await basil.push.send("Basil", reply, tag="basil-reply", silent=True, labels=PHONE_LABELS)
        except Exception as exc:  # noqa: BLE001 - the reply is still in the chat
            log.warning("discreet reply not pushed (%s)", type(exc).__name__)

    async def voice_woke(request: web.Request) -> web.Response:
        """A station just heard "hey basil", before the user's question. ``peak`` (the loudest 100 ms of the phrase at its
        mic, 16-bit) and ``floor`` (its room's level just before, 16-bit, optional) go in the station arbiter, so the
        station that heard the user most clearly answers and the other stands down."""
        from .voice.stations import clean_name

        station = clean_name(request.query.get("station"))
        try:
            peak = max(0.0, float(request.query.get("peak") or 0))
        except ValueError:
            peak = 0.0
        try:  # the room's own level before the wake (16-bit), from a station app that sends it: compared as SNR
            floor: float | None = max(0.0, float(request.query["floor"])) / 32768.0
        except (KeyError, ValueError):
            floor = None
        if station:
            basil.stations.woke(station, peak / 32768.0, floor)
        # The music isn't touched here: a station's wake is only a guess until its words are heard ("basil keeps turning my music down with whatever it's doing and I'm not talking to it"). Once the words have
        # "hey basil" in them, Basil's answer turns it down, if the main speaker is in that station's room.
        return _json({"ok": True})

    def louder_station(request: web.Request, room: str) -> str:
        """For a station's wake turn (``wake=heard|finished``): another station that heard the same "hey basil"
        louder, which answers instead, or "". For example, a PC mic can hear someone talking to the tablet in another
        room."""
        if room == "phone" or request.query.get("wake") not in ("heard", "finished"):
            return ""
        try:
            return str(basil.stations.louder(room) or "")
        except Exception:  # noqa: BLE001 - never lose a question to a failed comparison
            return ""

    class _ClipSink:
        """Stands in for the HUD speakers on one phone turn: each spoken clip goes down that phone's stream."""
        supports_queue = True

        def __init__(self, room: str = "") -> None:
            self.room = room
            self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
            self.quiet_at = 0.0  # when the clips handed over so far have played out on the phone (monotonic)

        async def speak(self, room: Any, text: str, audio: bytes | None = None, mime: str = "audio/wav",
                        queue: bool = False, client: Any = None, volume: float = 1.0, **kw: Any) -> dict[str, Any]:
            import base64

            from .hal.simulator import wav_seconds
            from .voice.audio import lead_silence

            if audio and self.room == "phone" and basil.discreet.active:  # asked as it speaks: the reply to "discreet mode" too
                audio, mime = SILENCE, "audio/wav"
            if audio:
                now = time.monotonic()
                # the turn's first clip, or one after a real pause: the speaker has gone quiet and would swallow the
                # first words waking up. A clip that follows within a second still finds it awake (no extra gap).
                if now >= self.quiet_at + 1.0:
                    audio = lead_silence(audio)
                self.quiet_at = max(now, self.quiet_at) + wav_seconds(audio)
                await self.queue.put({"type": "clip", "text": text, "mime": mime, "volume": volume,
                                      "audio_b64": base64.b64encode(audio).decode()})
            return {"spoken": bool(audio)}

        async def stop(self, room: Any = None) -> None:
            return None

    async def voice_phone_stream(request: web.Request) -> web.StreamResponse:
        """The phone app's fast path: what Basil heard, then his reply as spoken clips the moment each is ready (one
        JSON object per line), then the whole reply. The phone plays clip by clip, so it starts talking within a
        couple of seconds instead of after the whole answer. Nothing plays on the HUDs."""
        from .voice.latency import TurnTimer
        from .voice.pipeline import CURRENT_CLIENT

        timer = TurnTimer()  # where this turn's time goes: hearing, thinking, talking (Basil → Systems)
        # A device that hears for itself (the tablet's own speech to text) sends {"text": ...} instead of a WAV:
        # no transcription on the laptop, so the reply starts sooner and the laptop does less.
        on_device: str | None = None
        audio = b""
        if request.content_type == "application/json":
            try:
                on_device = phone_text(await request.json())
            except ValueError:
                on_device = None
            if not on_device:
                return _error("no text", 400)
        else:
            audio = await request.read()
            if not audio:
                return _error("no audio", 400)
        measure.HEARD_AT.set(time.monotonic())  # the words or the clip are in
        client = request.query.get("client") or "android"
        room = phone_room(request)
        resp = web.StreamResponse(headers={"Content-Type": "application/x-ndjson", "Cache-Control": "no-cache"})
        await resp.prepare(request)
        gone = False

        async def send(obj: dict[str, Any]) -> None:
            nonlocal gone
            if gone:
                return
            try:
                await resp.write((json.dumps(said(obj)) + "\n").encode())
            except (ConnectionError, RuntimeError):
                gone = True  # the phone hung up: Basil finishes the turn, nobody is listening

        other = louder_station(request, room)
        if other:  # The user is nearer another station: it answers, and nothing here is even transcribed
            log.info("voice: the %s heard \"hey basil\" louder than the %s: left to it", other, room)
            await send({"type": "done", "heard": "", "reply": "", "handled_by": "other_station"})
            return resp
        try:
            heard = on_device if on_device is not None else (await basil.voice.stt.transcribe(audio)).strip()
        except Exception as exc:  # noqa: BLE001
            await send({"type": "done", "heard": "", "reply": "", "handled_by": "error",
                        "error": _failed(exc)})
            return resp
        if not heard or basil.voice.duplicate(heard) or not await wake_heard(request, basil.voice, heard, room):
            await send({"type": "done", "heard": heard, "reply": "", "handled_by": "ignored"})
            return resp
        # a follow-up (no "hey basil" of its own): answered only if it was meant for Basil, not the room
        if request.query.get("wake") == "follow" and not await basil.voice.addressed(heard, room):
            await send({"type": "done", "heard": heard, "reply": "", "handled_by": "ignored"})
            return resp
        if not await finished_wake_meant(request, basil.voice, heard, room):
            await send({"type": "done", "heard": heard, "reply": "", "handled_by": "ignored"})
            return resp
        timer.heard()
        await send({"type": "heard", "text": heard, "on_device": on_device is not None})
        await basil.bus.publish("voice.transcript", {"room": room, "text": await basil.voice.shown(heard), "client": client,
                                                     "on_device": on_device is not None})
        sink = _ClipSink(room)
        token = CURRENT_CLIENT.set(client)
        try:
            turn = asyncio.ensure_future(basil.voice.handle_text(heard, room=room, speak=True, checked=True,
                                                                 speakers=sink))
        finally:
            CURRENT_CLIENT.reset(token)
        while True:
            getter = asyncio.ensure_future(sink.queue.get())
            done, _ = await asyncio.wait({turn, getter}, return_when=asyncio.FIRST_COMPLETED)
            if getter in done:
                item = getter.result()
                if item.get("type") == "clip":
                    timer.clip()
                await send(item)
                continue
            getter.cancel()
            break
        while not sink.queue.empty():
            item = sink.queue.get_nowait()
            if item.get("type") == "clip":
                timer.clip()
            await send(item)
        timer.done()
        try:
            result = turn.result()
            await heard_at_station(room, result.handled_by)
            try:
                basil.voice_latency.record(timer, "tablet" if on_device is not None or room != "phone" else "phone",
                                           result.handled_by)
            except Exception:  # noqa: BLE001  (timing is a nicety: never fail the turn over it)
                log.debug("voice timing not recorded", exc_info=True)
            await send({"type": "done", "heard": result.heard, "reply": result.reply, "handled_by": result.handled_by,
                        "volume": basil.voice.night_volume if basil.voice.soft() else 1.0})
            if result.reply and room == "phone" and basil.discreet.active:
                await push_quietly(result.reply)
        except Exception as exc:  # noqa: BLE001
            log.exception("phone voice turn failed")
            await send({"type": "done", "heard": heard, "reply": "", "handled_by": "error", "error": str(exc)[:200]})
        return resp

    async def android_apk(request: web.Request) -> web.StreamResponse:
        """The Basil phone app, once it's been built (no secrets inside: it pairs from the HUD)."""
        path = newest_apk([Path(basil.settings.data_dir) / "android" / "basil-android.apk", DIST_APK])
        if path is None:
            raise web.HTTPNotFound(text="The Basil phone app hasn't been built yet.")
        return web.FileResponse(path, headers={"Content-Type": "application/vnd.android.package-archive",
                                               "Content-Disposition": 'attachment; filename="basil-android.apk"'})

    async def wall_get(request: web.Request) -> web.Response:
        """What the wall stations should be showing right now (a station that loads mid-throw catches up)."""
        return _json({"showing": basil.wall.current(), "screen": basil.wall.commanded_screen()})

    async def wall_post(request: web.Request) -> web.Response:
        """The HUD's own "throw to the wall": {view, minutes} or {clear: true}. A person at a screen."""
        from .wall import DEFAULT_MIN, page_for

        body = await _body(request)
        if body.get("clear"):
            return _json(await basil.wall.clear("hud"))
        found = page_for(str(body.get("view") or ""))
        if found is None:
            return _error("not a page the wall can show")
        try:
            minutes = int(body.get("minutes") or DEFAULT_MIN)
        except (TypeError, ValueError):
            return _error("minutes must be a number")
        return _json(await basil.wall.show(found[0], found[1], minutes, "hud"))

    async def guest_get(request: web.Request) -> web.Response:
        if (off := switched_off(request)) is not None:
            return off
        return _json(basil.guest.status())

    async def guest_post(request: web.Request) -> web.Response:
        """The HUD's guest mode button: {on: true|false}. A person at a screen."""
        if (off := switched_off(request)) is not None:
            return off
        on = (await _body(request)).get("on")
        if not isinstance(on, bool):
            return _error("on must be true or false")
        return _json(await basil.guest.set(on, "hud"))

    r.add_get("/api/guest", guest_get)
    r.add_post("/api/guest", guest_post)

    async def mission_modes_get(request: web.Request) -> web.Response:
        return _json(basil.mission_modes.status())

    async def mission_modes_post(request: web.Request) -> web.Response:
        """HUD, phone and chat surfaces: enable, start, switch, pause, extend, note, exit, undo."""
        body = await _body(request)
        action = str(body.get("action") or "").strip().lower()
        source = "hud"
        mm = basil.mission_modes
        try:
            if action in ("enable", "on") or body.get("enabled") is True:
                return _json(await mm.set_enabled(True, source))
            if action in ("disable", "off") or body.get("enabled") is False:
                return _json(await mm.set_enabled(False, source))
            if action in ("start", "switch"):
                return _json(await mm.start(str(body.get("id") or ""), source, body.get("minutes"),
                                            str(body.get("task") or "")))
            if action in ("exit", "stop", "end"):
                return _json(await mm.exit(source))
            if action == "undo":
                return _json(await mm.undo(source))
            if action == "pause":
                return _json(await mm.pause(source))
            if action == "resume":
                return _json(await mm.resume(source))
            if action == "extend":
                return _json(await mm.extend(source, int(body.get("minutes") or 10)))
            if action == "note":
                return _json(await mm.note(str(body.get("text") or ""), source))
            if action == "config":
                return _json(await mm.configure(str(body.get("id") or ""), body.get("minutes"), source))
        except PermissionError as exc:
            return _error(str(exc), 403)
        except (TypeError, ValueError) as exc:
            return _error(str(exc), 400)
        return _error("action must be enable, disable, start, switch, exit, undo, pause, resume, extend, note or config")

    r.add_get("/api/mission-modes", mission_modes_get)
    r.add_post("/api/mission-modes", mission_modes_post)

    async def stations_get(request: web.Request) -> web.Response:
        """Stations Basil knows about; `?station=` is this tablet's heartbeat."""
        from .voice.stations import clean_name

        basil.stations.seen(clean_name(request.query.get("station")))
        return _json(basil.stations.status())

    r.add_get("/api/stations", stations_get)
    r.add_get("/api/wall", wall_get)
    r.add_post("/api/wall", wall_post)

    async def voice_text(request: web.Request) -> web.Response:
        data = await _body(request)
        result = await basil.voice.handle_text(str(data.get("text", "")), room=data.get("room", "living_room"),
                                               require_wake=bool(data.get("require_wake", False)))
        return _json(result.to_dict())

    async def voice_interrupt(request: web.Request) -> web.Response:
        data = await _body(request)
        room = data.get("room")
        return _json(await basil.voice.interrupt(str(room) if room else None))

    async def say(request: web.Request) -> web.Response:
        from .hal.simulator import ASKED_AT_PC

        data = await _body(request)
        # "Read it to me" on the HUD here: The user is at this PC, so it comes out of the speakerphone, not the main speaker
        token = ASKED_AT_PC.set(is_local_request(request))
        try:
            return _json(await basil.voice.say(str(data.get("text", "")), data.get("room")))
        finally:
            ASKED_AT_PC.reset(token)

    async def reset_session(request: web.Request) -> web.Response:
        basil.brain.reset(request.match_info["session"])
        return _json({"reset": request.match_info["session"]})

    r.add_post("/api/chat", chat)
    r.add_post("/api/voice", voice)
    r.add_post("/api/voice/partial", voice_partial)
    r.add_post("/api/voice/text", voice_text)
    r.add_post("/api/voice/interrupt", voice_interrupt)
    r.add_post("/api/voice/phone", voice_phone)
    r.add_post("/api/voice/phone/stream", voice_phone_stream)
    r.add_post("/api/voice/woke", voice_woke)
    r.add_get("/download/basil-android.apk", android_apk)
    r.add_post("/api/say", say)
    r.add_post("/api/sessions/{session}/reset", reset_session)

    async def scout_report(request: web.Request) -> web.Response:
        s = basil.settings
        return _json({"enabled": s.scout_enabled, "day": s.scout_day, "time": s.scout_time,
                      "last": basil.scout.last()})

    async def scout_run(request: web.Request) -> web.Response:
        return _json(await basil.scout.run(reason="hud"))

    async def home_layout(request: web.Request) -> web.Response:
        return _json({"layout": basil.home_layout})

    async def setup_checklist(request: web.Request) -> web.Response:
        from .setup import checklist

        return _json(await checklist(basil))

    async def setup_draft_map(request: web.Request) -> web.Response:
        from .setup import write_draft

        try:
            return _json(await write_draft(basil))
        except Exception as exc:  # noqa: BLE001
            return _json({"error": f"{type(exc).__name__}: {exc}"}, status=400)

    async def usage(request: web.Request) -> web.Response:
        return _json(basil.usage.summary(int(request.query.get("days", "7"))))

    async def phone(request: web.Request) -> web.Response:
        """Tailscale status for the phone card, on this PC only. Never the token or a link with it: a phone gets
        a key of its own from "Connect a phone" below."""
        from .phone import tailscale_status

        if not is_local_request(request):
            return _error("open this from the PC running Basil", 403)
        ts = await tailscale_status(basil.settings.port)
        return _json({"tailscale": ts, "token_set": bool(basil.settings.api_token)})

    async def phone_connect(request: web.Request) -> web.Response:
        """"Connect a phone": a token if there's none, Tailscale serve, then a new key for this one phone and its
        link as a QR code. The link carries that key, so: this PC only. Never logs the token or the key."""
        from .phone import connect, ensure_token, phone_url, qr_svg

        if not is_local_request(request):
            return _error("open this from the PC running Basil", 403)
        ensure_token(basil)
        out = await connect(basil.settings.port)
        if out["state"] != "serving":
            return _json(out)
        try:
            dev = basil.device_keys.mint("Phone")
        except ValueError as exc:
            return _json({"state": "error", "detail": str(exc)})
        url = phone_url(out["https_url"], dev["key"])
        resp = _json({"state": "ready", "https_url": out["https_url"], "device": dev["id"], "phone_url": url,
                      "qr": qr_svg(url).decode("utf-8")})
        resp.headers["Cache-Control"] = "no-store"
        return resp

    # ------------------------------------------------------------------ per-device keys (SECURITY.md T6)
    async def devices_get(request: web.Request) -> web.Response:
        """Every device with its own key (never the key itself), and who's asking ("me")."""
        return _json({"devices": basil.device_keys.list(), "me": request.get(AUTH_KEY, "")})

    async def devices_self(request: web.Request) -> web.Response:
        """This device (signed in with the master token) gets its own key, returned once, for it to keep instead."""
        if request.get(AUTH_KEY) != "master":
            return _error("only a device signed in with the master token can swap it for its own key", 403)
        body = await _body(request)
        try:
            return _json(basil.device_keys.mint(str(body.get("name") or "Device")))
        except ValueError as exc:
            return _error(str(exc), 409)

    async def devices_revoke(request: web.Request) -> web.Response:
        """Revoke one device's key: from this PC, with the master token, or a device revoking itself."""
        dev_id = request.match_info["dev_id"]
        who = request.get(AUTH_KEY, "")
        if who not in ("local", "master") and who != f"device:{dev_id}":
            return _error("revoking another device takes this PC or the master token", 403)
        if not basil.device_keys.revoke(dev_id):
            raise web.HTTPNotFound()
        # at once, not at its next sign-in: what it holds open is cut, and its notifications stop (SR7)
        for conn in list(request.app[LIVE_KEY].pop(dev_id, ())):
            if conn is not None and conn is not request.transport:  # a device revoking itself still gets this answer
                conn.abort()
        basil.push.drop_device(dev_id)
        return _json({"ok": True})

    r.add_get("/api/devices", devices_get)
    r.add_post("/api/devices/self", devices_self)
    r.add_post("/api/devices/{dev_id}/revoke", devices_revoke)

    async def briefing_episodes(request: web.Request) -> web.Response:
        return _json(basil.briefing_episodes())

    async def briefing_episode(request: web.Request) -> web.StreamResponse:
        name = request.match_info["name"]
        known = {e["file"] for e in basil.briefing_episodes()}
        path = basil.settings.data_dir / "briefings" / name
        if name not in known or not path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(path)

    async def push_key(request: web.Request) -> web.Response:
        try:
            key = basil.push.public_key()
        except ImportError:  # the Mac test package leaves out cryptography and pywebpush
            return _error("Phone notifications aren't part of this install (it has no cryptography package)", 503)
        return _json({"public_key": key, "subscribed": len(basil.push.subscriptions())})

    async def push_subscribe(request: web.Request) -> web.Response:
        data = await _body(request)
        try:
            count = basil.push.subscribe(data.get("subscription") or {}, str(data.get("label", "")),
                                         device=request.get(DEVICE_KEY, ""))
        except ValueError as exc:
            return _error(str(exc))
        return _json({"subscribed": count})

    async def push_unsubscribe(request: web.Request) -> web.Response:
        data = await _body(request)
        return _json({"subscribed": basil.push.unsubscribe(str(data.get("endpoint", "")))})

    async def push_test(request: web.Request) -> web.Response:
        sent = await basil.push.send("Basil", "Notifications are on. I'll tell you about alerts and reminders here.",
                                     tag="basil-test")
        return _json({"sent": sent})

    async def push_act(request: web.Request) -> web.Response:
        """A button on a phone notification ("Done", "Snooze 1 h"). The one-time token in the path is the
        whole authorisation: single use, 24 h, and only ever a plan step, a reminder snooze or a loop close."""
        from .push_actions import perform

        action = basil.push.tokens.use(request.match_info["token"])
        if action is None:
            return _error("that button has expired or was already used", 410)
        try:
            said = await perform(basil, action)
        except KeyError:
            return _error("that item is gone", 404)
        await basil.bus.publish("push.acted", {"kind": action["kind"], "text": said})
        return _json({"ok": True, "text": said})

    async def notify(request: web.Request) -> web.Response:
        """A note from the user's own scripts and scheduled tasks to his phone and the HUD: {"text", "urgent"?}.
        Recorded like any notice; never spoken (whoever sent it isn't in the room)."""
        data = await _body(request)
        text = " ".join(str(data.get("text") or "").split())[:500]
        if not text:
            return _error("text is required", 400)
        return _json(await basil.notifier.notify("note", text, urgent=bool(data.get("urgent")), speak=False))

    async def protocols_list(request: web.Request) -> web.Response:
        from .protocols import PROTOCOLS

        return _json([{"key": p.key, "name": p.name, "icon": p.icon, "summary": p.summary} for p in PROTOCOLS.values()
                      if not (basil.generic and p.key == "training")])

    async def protocol_run(request: web.Request) -> web.Response:
        from .protocols import PROTOCOLS, run

        p = PROTOCOLS.get(request.match_info["key"])
        if p is None or (basil.generic and p.key == "training"):
            raise web.HTTPNotFound()
        result = await run(p, basil.hardware.home, basil.clock, source="hud", hooks=basil.protocol_hooks)
        await basil.bus.publish("protocol.ran", result)
        return _json(result)

    async def light_show_get(request: web.Request) -> web.Response:
        return _json(basil.light_shows.status())

    async def light_show_run(request: web.Request) -> web.Response:
        which = request.match_info["which"]
        if which == "stop":
            text = await basil.light_shows.stop()
        elif which in ("1", "2"):
            data = await _body(request)
            try:
                bpm = float(data["bpm"]) if data.get("bpm") else None
            except (TypeError, ValueError):
                return _json({"error": "bpm must be a number"}, status=400)
            song = str(data.get("song") or "").strip()[:120] or None
            text = await basil.light_shows.start(int(which), song, bpm)  # from the HUD: never in quiet hours
        else:
            raise web.HTTPNotFound()
        return _json({"text": text, **basil.light_shows.status()})

    async def alerts_ack(request: web.Request) -> web.Response:
        data = await _body(request)
        return _json({"acknowledged": basil.escalator.acknowledge(data.get("key") or None),
                      "open": list(basil.escalator.open)})

    async def alerts_snooze(request: web.Request) -> web.Response:
        """Snooze one alert (or everything being chased) for ``minutes`` (default 60): quiet that long, then the rule
        says it again if it's still true (Dec 8, alert manager)."""
        data = await _body(request)
        try:
            minutes = float(data.get("minutes") or 60)
        except (TypeError, ValueError):
            return _error("minutes must be a number", 400)
        if not 1 <= minutes <= 24 * 60:
            return _error("minutes must be 1 to 1440", 400)
        key = str(data.get("key") or "")
        keys = [key] if key else list(basil.escalator.open)
        for k in keys:
            basil.escalator.drop(k)
            basil.rules.snooze(k, minutes * 60)
        return _json({"snoozed": keys, "minutes": minutes, "open": list(basil.escalator.open)})

    async def fresh_start(request: web.Request) -> web.Response:
        return _json(basil.fresh.snapshot())

    async def fresh_start_mark(request: web.Request) -> web.Response:
        data = await _body(request)
        try:
            item = await basil.fresh.mark(request.match_info["key"], str(data.get("status") or "done"))
        except KeyError:
            raise web.HTTPNotFound() from None
        except ValueError as exc:
            return _json({"error": str(exc)}, status=400)
        return _json({"item": item, "progress": basil.fresh.progress(), "next": basil.fresh.next()})

    async def home_occupation(request: web.Request) -> web.Response:
        from .cos.fresh_start import home_occupation_check

        try:
            garage = float(request.query["garage"])
            gym = float(request.query["gym"]) if request.query.get("gym") else None
            return _json(home_occupation_check(garage, gym))
        except (KeyError, ValueError) as exc:
            return _json({"error": f"give garage (and optional gym) square feet: {exc}"}, status=400)

    async def inbox_get(request: web.Request) -> web.Response:
        return _json(basil.inbox.snapshot())

    async def inbox_scan(request: web.Request) -> web.Response:
        return _json(await basil.inbox.scan())

    async def inbox_ingest(request: web.Request) -> web.Response:
        """Feed mail in from another source (e.g. a Claude session with Gmail access). Triage runs right away."""
        data = await _body(request)
        messages = data.get("messages")
        if not isinstance(messages, list):
            return _json({"error": "send {\"messages\": [{id, from, subject, snippet, date}]}"}, status=400)
        return _json(await basil.inbox.ingest_and_triage(messages[:100], source=str(data.get("source") or "gmail")))

    async def inbox_decide(request: web.Request) -> web.Response:
        if own_code_running(request):
            return _error("a command or skill Basil started is running on this PC; tap again when it's done", 409)
        data = await _body(request)
        try:
            out = await basil.inbox.decide(request.match_info["msg_id"], int(request.match_info["pid"]),
                                           bool(data.get("approve", True)), data.get("edits") or None)
        except KeyError:
            raise web.HTTPNotFound() from None
        except (ValueError, RuntimeError) as exc:
            return _json({"error": str(exc)}, status=400)
        return _json(out)

    async def inbox_dismiss(request: web.Request) -> web.Response:
        try:
            return _json(await basil.inbox.dismiss_all(request.match_info["msg_id"]))
        except KeyError:
            raise web.HTTPNotFound() from None

    async def inbox_read_aloud(request: web.Request) -> web.Response:
        """The Inbox speaker button: Basil reads that email aloud on the HUD that asked."""
        from .voice.pipeline import CURRENT_CLIENT

        data = await _body(request)
        item = basil.db.one("SELECT msg_id, sender, subject, summary, snippet, received, source, updated_at FROM "
                            "inbox_items WHERE msg_id=?", (request.match_info["msg_id"],))
        if not item or item.get("source") not in ("google", "gmail"):
            raise web.HTTPNotFound()
        text = await basil.mailreader.read(item)
        token = CURRENT_CLIENT.set(str(data.get("client") or "")[:64] or None)
        try:
            await basil.voice.say(text)
        finally:
            CURRENT_CLIENT.reset(token)
        return _json({"text": text})

    def _context_suggestions(now: Any, events: list[dict[str, Any]], pending: list[dict[str, Any]]) -> list[dict[str, Any]]:
        from datetime import timedelta

        from .cos.suggest import lift_to_log, suggestions

        y = (now.date() - timedelta(days=1)).isoformat()
        habit = basil.habits.find("train")
        done_y = (bool(basil.db.one("SELECT 1 AS x FROM habit_log WHERE key=? AND day=?", (habit["key"], y)))
                  if habit else None)
        lift = lift_to_log(now.date(), basil.db.query("SELECT * FROM workouts WHERE date=?", (y,)), done_y)
        # fixture calendar and mail (simulator, tests) never pass as the user's day
        if getattr(basil.google, "name", "") == "fixture":
            events = []
        mail = [i for i in pending if str(i.get("source") or "") not in ("fixture", "demo")]
        # the plan's next step is left out: the Next step card right beside these already shows it
        return suggestions(now, events=events, loops=basil.loops.list(), next_step=None, inbox=mail,
                           lift=lift, habit_key=habit["key"] if habit else "train")

    async def today(request: web.Request) -> web.Response:
        """One feed for the Today deck: status line, next move, calendar, what needs you, the house."""
        from datetime import timedelta

        now = basil.clock.now()
        # (the spoken status sentence isn't built here: Today shows its parts, and building it re-read the house,
        # inbox and plan on every refresh)
        out: dict[str, Any] = {"now": now.isoformat(timespec="minutes"), "user_name": basil.settings.user_name}
        if basil.fresh.available:
            snap = basil.fresh.snapshot()
            out["fresh"] = {"next": snap["next"], "progress": snap["progress"], "days_in": snap.get("days_in")}
        else:
            out["fresh"] = None
        events: list[dict[str, Any]] = []
        week: list[dict[str, Any]] = []
        if basil.google is not None:
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            try:
                week = await basil.google.events(start, start + timedelta(days=7))
            except Exception as exc:  # noqa: BLE001
                out["calendar_error"] = f"{type(exc).__name__}: {exc}"[:200]
            # only the week strip looks further than today and tomorrow
            after = (start + timedelta(days=2)).date().isoformat()
            events = [e for e in week if str(e.get("start", ""))[:10] < after]
        from .integrations.google import dedupe_events

        try:  # what kind of day it is, for the greeting ("Travel day."); never from the demo calendar
            from .cos.daykind import day_kind, deadlines_today

            me = basil.db.one("SELECT birthday FROM people WHERE name=? COLLATE NOCASE", (basil.settings.user_name,))
            out["day_kind"] = day_kind(
                now.date(), events=[] if getattr(basil.google, "name", "") == "fixture" else events, tz=now.tzinfo,
                moved_in=(basil.fresh.snapshot().get("moved_in") or "") if basil.fresh.available else "",
                deadlines=deadlines_today(now.date(), basil.fresh, basil.keydates), birthday=(me or {}).get("birthday") or "")
        except Exception:  # noqa: BLE001
            log.debug("day kind skipped", exc_info=True)
            out["day_kind"] = None
        out["calendar"] = {"provider": getattr(basil.google, "name", None),
                           "events": dedupe_events([e for e in events if e.get("end", "") >= now.isoformat()])[:8],
                           "week": [{k: e.get(k) for k in ("id", "title", "start", "end", "all_day")}
                                    for e in dedupe_events(week)]}
        pending = basil.inbox.pending()
        out["inbox"] = {"count": len(pending), "proposals": basil.inbox.counts().get("proposals", 0),
                        "top": [{"msg_id": i["msg_id"], "from": i["sender"], "who": i["who"], "summary": i["summary"],
                                 "kind": i["kind"]} for i in pending[:3]]}
        out["tasks_waiting"] = basil.board.needs_you()[:3]
        out["reminders"] = basil.reminders.upcoming(hours=24)[:3]
        out["loops_overdue"] = basil.loops.overdue(now.date())[:3]
        out["presence"] = {"state": basil.presence.state, "since": basil.presence.since}
        try:
            from .cos.headsup_why import why  # a tap on a tile says what made Basil bring it up

            out["heads_up"] = [{**h, "why": why(h)} for h in (await basil.headsup.items())[:4]]
        except Exception:  # noqa: BLE001
            out["heads_up"] = []
        try:  # what's on its way, from shipping emails
            out["arriving"] = basil.packages.arriving()[:6]
        except Exception:  # noqa: BLE001
            out["arriving"] = []
        # what Basil said or did on its own since you last looked (last 24 h)
        missed = basil.db.query("SELECT id, kind, text FROM notifications WHERE seen=0 AND ts>? ORDER BY id DESC",
                                (time.time() - 86400,))
        out["missed"] = {"count": len(missed), "ids": [m["id"] for m in missed],
                         "latest": missed[0]["text"][:140] if missed else ""}
        try:  # up to three one-tap next moves, computed locally from what's gathered above (no model call)
            out["suggest"] = _context_suggestions(now, events if basil.google is not None else [], pending)
        except Exception:  # noqa: BLE001
            log.debug("context suggestions skipped", exc_info=True)
            out["suggest"] = []
        try:  # Basil's one-line read on the day, built from what's already gathered above
            out["read"] = await basil.day_read(events=events if basil.google is not None else None,
                                               heads_up=out["heads_up"], arriving=out["arriving"])
        except Exception:  # noqa: BLE001
            log.debug("day read skipped", exc_info=True)
        try:  # overwhelm mode: too much waiting or a crunch week collapses Today to the single next thing
            out["overwhelm"] = _overwhelm(now, events if basil.google is not None else [], pending, out)
        except Exception:  # noqa: BLE001
            log.debug("overwhelm skipped", exc_info=True)
        return _json(out)

    def _overwhelm(now: Any, events: list[dict[str, Any]], pending: list[dict[str, Any]],
                   feed: dict[str, Any]) -> dict[str, Any]:
        from .cos.overwhelm import crunch_reason, needs_count, pick_one

        # fixture calendar and mail (simulator, tests) never pass as the user's day
        if getattr(basil.google, "name", "") == "fixture":
            events = []
        mail = [i for i in pending if str(i.get("source") or "") not in ("fixture", "demo")]
        waiting = basil.board.needs_you()
        reminders = basil.reminders.upcoming(hours=24)
        overdue = basil.loops.overdue(now.date())
        urgent = sum(1 for h in feed.get("heads_up") or [] if h.get("urgent"))
        needs = needs_count(proposals=len(mail),  # each email waiting on the user counts once tasks_waiting=len(waiting), reminders=len(reminders),
                            loops_overdue=len(overdue), urgent_heads_up=urgent)
        try:
            keydates = basil.keydates.upcoming(days=7)
        except Exception:  # noqa: BLE001
            keydates = []
        crunch = crunch_reason(now.date(), keydates, events)
        fresh = feed.get("fresh") or {}
        top = [{"msg_id": i["msg_id"], "from": i["sender"], "summary": i["summary"]} for i in mail[:1]]
        one = pick_one(today=now.date(), loops_overdue=overdue, tasks_waiting=waiting, inbox_top=top,
                       fresh_next=fresh.get("next"), reminders=reminders, crunch=crunch)
        return basil.overwhelm.state(needs=needs, crunch=crunch, one=one)

    async def braindump_sort(request: web.Request) -> web.Response:
        """A brain dump, sorted but not saved yet: {"text"} as JSON, or a WAV body (transcribed first)."""
        if request.content_type.startswith("audio/"):
            audio = await request.read()
            stt = getattr(getattr(basil, "voice", None), "stt", None)
            if stt is None:
                return _error("speech-to-text isn't set up", 503)
            try:
                text = await stt.transcribe(audio)
            except Exception as exc:  # noqa: BLE001
                return _error(f"couldn't transcribe that: {type(exc).__name__}", 502)
            if not text.strip():
                return _error("I didn't catch anything. Try again a little closer to the phone.", 422)
        else:
            text = str((await _body(request)).get("text") or "")
        try:
            return _json(await basil.braindump.sort(text))
        except ValueError as exc:
            return _error(str(exc), 400)

    async def braindump_save(request: web.Request) -> web.Response:
        from .cos.braindump import summary_line

        body = await _body(request)
        items = body.get("items")
        if not isinstance(items, list):
            return _error("send {\"items\": [...]}", 400)
        try:
            out = await basil.braindump.save(items, raw=str(body.get("text") or ""))
        except ValueError as exc:
            return _error(str(exc), 400)
        await basil.bus.publish("tasks.changed", {"source": "braindump"})
        return _json({**out, "summary": summary_line(out["counts"])})

    async def launch_get(request: web.Request) -> web.Response:
        return _json(basil.launch.list())

    async def trials_get(request: web.Request) -> web.Response:
        return _json(basil.trials.summary())

    async def trials_done(request: web.Request) -> web.Response:
        data = await _body(request)
        try:
            return _json(basil.trials.mark(int(request.match_info["tid"]), str(data.get("step") or "checkin")))
        except KeyError as e:
            return _json({"error": str(e)}, status=404)

    async def launch_add(request: web.Request) -> web.Response:
        body = await _body(request)
        if "niche" in body and not body.get("name"):
            return _json({"niche": basil.launch.set_niche(str(body.get("niche") or ""))})
        try:
            return _json(basil.launch.add(str(body.get("name") or ""), str(body.get("how") or ""),
                                          str(body.get("why") or "")), 201)
        except ValueError as exc:
            return _error(str(exc), 400)

    async def launch_update(request: web.Request) -> web.Response:
        body = await _body(request)
        pid = int(request.match_info["pid"])
        try:
            if body.get("action") == "draft":
                return _json(await basil.launch.draft(pid))
            if body.get("action") == "remove":
                return _json({"removed": basil.launch.remove(pid)})
            return _json(basil.launch.update(pid, **{k: body[k] for k in ("status", "how", "why", "draft") if k in body}))
        except KeyError:
            raise web.HTTPNotFound() from None
        except (ValueError, RuntimeError) as exc:
            return _error(str(exc), 400)

    async def overwhelm_set(request: web.Request) -> web.Response:
        body = await _body(request)
        try:
            return _json({"mode": basil.overwhelm.set(str(body.get("mode") or "auto"))})
        except ValueError as exc:
            return _error(str(exc), 400)

    async def log_errors(request: web.Request) -> web.Response:
        """The last few ERROR lines from Basil's log (the supervisor writes data/logs/basil.log), so a broken
        feature shows up in the HUD instead of hiding in a file. Tracebacks are summarised to their last line."""
        path = Path(basil.settings.data_dir) / "logs" / "basil.log"
        if not path.is_file():
            return _json({"today": 0, "recent": [], "log": False})
        with path.open("rb") as f:
            f.seek(max(0, path.stat().st_size - 400_000))
            lines = f.read().decode("utf-8", errors="replace").splitlines()
        today = basil.clock.now().date().isoformat()
        errors: list[dict[str, str]] = []
        for i, line in enumerate(lines):
            if " ERROR " not in line[:60]:
                continue
            detail = ""
            for nxt in lines[i + 1:i + 60]:  # the exception line that ends the traceback, if one follows
                if nxt[:4].isdigit() or nxt.startswith("===="):
                    break
                if nxt and not nxt.startswith((" ", "Traceback", "\t", "~", "^")):
                    detail = nxt.strip()
            errors.append({"at": line[:19], "message": line[24:].split(": ", 1)[-1][:200], "detail": detail[:240]})
        return _json({"today": sum(1 for e in errors if e["at"].startswith(today)), "recent": errors[-5:][::-1], "log": True})

    async def roadmap_get(request: web.Request) -> web.Response:
        snap = await asyncio.to_thread(basil.roadmap.snapshot)
        return _json({**snap, "outages": basil.reminders.outages()})

    async def keydates_get(request: web.Request) -> web.Response:
        try:
            days = max(7, min(365, int(request.query.get("days", 90))))
        except ValueError:
            return _error("days must be a number")
        return _json({"today": basil.clock.now().date().isoformat(), "days": days,
                      "items": basil.keydates.upcoming(days)})

    async def horizon_get(request: web.Request) -> web.Response:
        """The Plan page's ninety-day horizon: mission milestones, key dates and trips as lanes."""
        try:
            days = max(14, min(180, int(request.query.get("days", 90))))
        except ValueError:
            return _error("days must be a number")
        return _json(await basil.horizon.lanes(days))

    async def since_slept_get(request: web.Request) -> web.Response:
        """Today's and Mission Control's morning band: what moved since the 10 PM baseline (deltas only)."""
        return _json(basil.sinceslept.band())

    async def mission_hours_get(request: web.Request) -> web.Response:
        """Mission Control's hours card: this week's focus blocks and past events credited to each mission."""
        return _json(await basil.missionhours.week())

    async def hour_trade_get(request: web.Request) -> web.Response:
        """Whether the missions fit this week; when two compete for the same hours, both options."""
        return _json(await basil.hourtrade.report())

    async def whatif_sliders_get(request: web.Request) -> web.Response:
        """The what-if card's sliders: ?times=1.5 (pace) and an optional ?rate=40 (coaching price an hour)."""
        try:
            rate = request.query.get("rate", "")
            return _json(basil.whatif.sliders(float(request.query.get("times", "1")), float(rate) if rate else None))
        except ValueError as exc:
            return _error(str(exc), 400)

    async def mission_threads_get(request: web.Request) -> web.Response:
        """Each mission's live threads, upcoming events and people; ?mission=<id> for one."""
        mid = request.query.get("mission", "").strip()
        if mid:
            row = await basil.missionthreads.mission(mid)
            return _json(row) if row else _error(f"no mission {mid!r}", 404)
        return _json(await basil.missionthreads.board())

    async def page_watches_get(request: web.Request) -> web.Response:
        """The user's page watches: what's being watched, what each page shows now, and the ones that fired lately."""
        return _json(basil.pagewatch.status())

    async def calendar_defense_get(request: web.Request) -> web.Response:
        """Protected mission blocks in the next 7 days, anything that landed on them, and the next free slot."""
        return _json(await basil.caldefense.scan())

    async def week_went_get(request: web.Request) -> web.Response:
        """This week's hours by area (missions, work, family, sleep) against the plan and his usual night."""
        return _json(await basil.weekwent.week())

    async def hour_trade_post(request: web.Request) -> web.Response:
        """The user's pick: {"mission": id or name} wins this week's competing hours."""
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            return _error("send JSON: {\"mission\": \"coaching\"}")
        if not isinstance(body, (dict, type(None))):
            return _error("send JSON: {\"mission\": \"coaching\"}")
        try:
            return _json(await basil.hourtrade.choose(str((body or {}).get("mission") or "")))
        except ValueError as exc:
            return _error(str(exc))

    async def captains_log_get(request: web.Request) -> web.Response:
        """Memory's captain's log: one entry a day, newest first; ?q= searches the text."""
        try:
            limit = int(request.query.get("limit", 30))
        except ValueError:
            return _error("limit must be a number")
        clog = basil.captainslog
        today = clog.compose(basil.clock.now().date()) if clog.get(basil.clock.now().date()) is None else None
        return _json({"entries": clog.entries(limit, request.query.get("q", "")), "today_so_far": today})

    async def letter_get(request: web.Request) -> web.Response:
        """Memory's monthly letter: the newest kept one (or ?month=YYYY-MM) and the months there are letters for."""
        month = request.query.get("month", "").strip()
        if month and not re.fullmatch(r"\d{4}-\d{2}", month):
            return _error("month is YYYY-MM")
        return _json(basil.letters.view(month or None))

    async def handled_get(request: web.Request) -> web.Response:
        return _json(basil.handled.view())

    async def handled_done(request: web.Request) -> web.Response:
        if not basil.handled.close(int(request.match_info["id"])):
            return _error("That one is already off the list.", 404)
        return _json(basil.handled.view())

    async def since_slept_seen(request: web.Request) -> web.Response:
        basil.sinceslept.mark_seen()
        return _json(basil.sinceslept.band())

    async def trip_landing_get(request: web.Request) -> web.Response:
        """The travel card's landing line: the trip's final airport and its forecast at the hour he lands."""
        try:
            return _json({"line": await basil.headsup.trip_landing()})
        except Exception as exc:  # noqa: BLE001  (no calendar or weather: the card just goes without it)
            return _json({"line": "", "error": type(exc).__name__})

    async def conflicts_get(request: web.Request) -> web.Response:
        from datetime import timedelta

        try:
            days = max(1, min(14, int(request.query.get("days", 7))))
        except ValueError:
            return _error("days must be a number")
        today = basil.clock.now().date()
        found = []
        for offset in range(days):
            day = today + timedelta(days=offset)
            found += [{"date": day.isoformat(), "kind": c["kind"], "items": c["items"], "text": c["text"]}
                      for c in await basil.headsup.conflicts(day)]
        return _json({"today": today.isoformat(), "days": days, "conflicts": found})

    async def headsup_snooze_post(request: web.Request) -> web.Response:
        body = await _body(request)
        try:
            out = basil.headsup.snooze(str(body.get("key") or ""), str(body.get("until") or "1h"),
                                       str(body.get("text") or ""), str(body.get("at") or ""))
        except ValueError as exc:
            return _error(str(exc))
        await basil.bus.publish("headsup.snoozed", out)
        return _json(out)

    async def headsup_snooze_delete(request: web.Request) -> web.Response:
        key = request.query.get("key") or str((await _body(request)).get("key") or "")
        if not basil.headsup.unsnooze(key):
            return _error("nothing snoozed by that key", 404)
        await basil.bus.publish("headsup.snoozed", {"key": key, "until": None})
        return _json({"ok": True})

    async def headsup_muted_get(request: web.Request) -> web.Response:
        from .cos.mutes import TOPICS

        topics = [t for t in TOPICS if not (basil.generic and t == "coursework")]
        return _json({"muted": basil.headsup.muted(), "topics": topics})

    async def headsup_muted_post(request: web.Request) -> web.Response:
        body = await _body(request)
        try:
            out = basil.headsup.mute(str(body.get("which") or ""))
        except ValueError as exc:
            return _error(str(exc))
        await basil.bus.publish("headsup.muted", out)
        return _json(out)

    async def headsup_muted_delete(request: web.Request) -> web.Response:
        mute_id = request.query.get("id") or str((await _body(request)).get("id") or "")
        if not basil.headsup.unmute(mute_id):
            return _error("nothing muted by that id", 404)
        await basil.bus.publish("headsup.muted", {"id": mute_id, "undone": True})
        return _json({"ok": True})

    async def headsup_snooze_get(request: web.Request) -> web.Response:
        return _json({"snoozed": [{"key": k, **v} for k, v in basil.headsup.snoozed().items()],
                      "options": await basil.headsup.snooze_options()})

    async def overnight_get(request: web.Request) -> web.Response:
        # off the event loop: parsing BACKLOG.md and the changelog held it up ~100 ms
        return _json(await asyncio.to_thread(basil.roadmap.overnight, basil.clock.now().replace(tzinfo=None)))

    async def overnight_dismiss(request: web.Request) -> web.Response:
        data = await _body(request)
        try:
            return _json({"seen_through": basil.roadmap.dismiss_overnight(str(data.get("through", "")))})
        except ValueError as exc:
            return _error(str(exc))

    async def roadmap_star(request: web.Request) -> web.Response:
        data = await _body(request)
        raw = data.get("id")
        item = raw.strip() if isinstance(raw, str) else ""  # an object or list here is a client bug, not an id
        if not item:
            return _json({"error": "which item?"}, status=400)
        try:
            return _json({"starred": basil.roadmap.star(item, bool(data.get("on", True)))})
        except ValueError as exc:
            return _json({"error": str(exc)}, status=400)

    unblock = Unblock(basil.roadmap, getattr(basil, "claude_inbox", None), basil.clock)

    async def unblock_get(request: web.Request) -> web.Response:
        """Basil → Roadmap's "Waiting on you" card: what can't be built until the user answers (basil/unblock.py)."""
        return _json({"items": unblock.waiting()})

    async def unblock_answer(request: web.Request) -> web.Response:
        """The user's tap: {id, answer?, done?}. The only way an answer is written; no tool or voice path leads here."""
        if own_code_running(request):
            return _error("a command or skill Basil started is running on this PC; answer again when it's done", 409)
        data = await _body(request)
        item, words = data.get("id"), data.get("answer", "")
        if not isinstance(item, str) or not item.strip() or not isinstance(words, str):
            return _error("which item, and what's your answer?")
        try:
            line = unblock.answer(item.strip(), words, data.get("done") is True)
        except ValueError as exc:
            return _error(str(exc))
        return _json({"line": line, "items": unblock.waiting()})

    async def bond_get(request: web.Request) -> web.Response:
        return _json({"mood": await basil.mood.now(), "last_days": basil.mood.history(), "us": basil.bond.snapshot()})

    async def us_aside(request: web.Request) -> web.Response:
        """Today's dry aside for the Us page (empty when wit is off, something's wrong, or there's nothing new)."""
        from .brain.persona import wit_level

        return _json(await basil.aside.today(wit_level(basil.db)))

    async def us_questions(request: web.Request) -> web.Response:
        """Basil's unconfirmed guesses for the Us page; answered with POST /api/memories/{id}/answer."""
        return _json({"questions": basil.learning.questions(5), "total": len(basil.learning.proposals())})

    async def persona_get(request: web.Request) -> web.Response:
        from .brain.persona import CLOSENESS_LEVELS, WIT_LEVELS, closeness_level, wit_level

        return _json({"wit": wit_level(basil.db), "levels": list(WIT_LEVELS),
                      "closeness": closeness_level(basil.db), "closeness_levels": list(CLOSENESS_LEVELS)})

    async def persona_set(request: web.Request) -> web.Response:
        from .brain.persona import (CLOSENESS_LEVELS, WIT_LEVELS, closeness_level, set_closeness, set_wit,
                                    wit_level)

        data = await _body(request)
        sent = [(key, levels, save) for key, levels, save in (("wit", WIT_LEVELS, set_wit),
                                                              ("closeness", CLOSENESS_LEVELS, set_closeness))
                if key in data]
        if not sent:
            return _error("send wit or closeness")
        for key, levels, _ in sent:  # either setting, or both; nothing is saved unless every value sent is valid
            if str(data[key]).strip().lower() not in levels:
                return _error(f"{key} must be one of {', '.join(levels)}")
        for key, _, save in sent:
            save(basil.db, str(data[key]))
        out = {"wit": wit_level(basil.db), "closeness": closeness_level(basil.db)}
        await basil.bus.publish("persona.changed", out)
        return _json(out)

    async def settings_get(request: web.Request) -> web.Response:
        """Basil → Settings: every switch with its value, what it does and where it's saved."""
        from .voice.speaker_jobs import speaker_jobs

        jobs = speaker_jobs(basil.hardware.speakers, basil.bluetooth.connected())
        await basil.switchboard.load_cloud_voices()
        return _json({**basil.switchboard.page(), "speakers": jobs})

    # Signed updates for the one-click install (basil/updates.py): a daily check, applied by launch.ps1 at start
    updater = updates.Updater(basil.db)
    if basil.background:
        async def updates_on(_: web.Application) -> None:
            updater.start()

        async def updates_off(_: web.Application) -> None:
            await updater.stop()

        app.on_startup.append(updates_on)
        app.on_cleanup.append(updates_off)

    async def updates_get(request: web.Request) -> web.Response:
        return _json(updater.status())

    async def updates_set(request: web.Request) -> web.Response:
        """{"check": bool, "auto_install": bool} saves the switches; {"action": "restart"} installs the downloaded
        update now: this server stops and launch.ps1 starts the app again (it installs the update first)."""
        data = await _body(request)
        for key in ("check", "auto_install"):
            if key in data and not isinstance(data[key], bool):
                return _error(f"{key} is true or false", 400)
        if data.get("action") not in (None, "restart"):
            return _error("action is restart", 400)
        if data.get("action") == "restart":
            if not updater.status()["ready"] or not updates.one_click(updater.root):
                return _error("no update is ready to install", 409)
            (updater.folder / "approved").write_text("yes\n", encoding="ascii")
            updates.spawn_restart(updater.root)
            asyncio.get_running_loop().call_later(0.5, request.app[STOP_KEY].set)  # the answer goes out first
            return _json({**updater.status(), "restarting": True})
        if "check" in data:
            updater.set_switch(updates.CHECK_KEY, data["check"])
        if "auto_install" in data:
            updater.set_switch(updates.AUTO_KEY, data["auto_install"])
        return _json(updater.status())

    # What the app itself sends to Tactwell's site (basil/feedback.py): feedback on Send, and the daily install count
    counter = feedback.InstallCount(basil.db, basil.settings.data_dir,
                                    offline_fn=lambda: getattr(getattr(basil, "netwatch", None), "online", None) is False)
    if basil.background:
        async def count_on(_: web.Application) -> None:
            counter.start()

        async def count_off(_: web.Application) -> None:
            await counter.stop()

        app.on_startup.append(count_on)
        app.on_cleanup.append(count_off)

    async def feedback_get(request: web.Request) -> web.Response:
        return _json({"available": feedback.site() is not None, "issues": feedback.ISSUES_URL,
                      "install_count": counter.status()})

    async def feedback_set(request: web.Request) -> web.Response:
        """{"message": str, "email"?: str} sends feedback now; {"install_count": bool} saves that switch;
        {"install_count_told": true} says the note about the count was seen (both may come together)."""
        data = await _body(request)
        if "install_count" in data or "install_count_told" in data:
            for key in ("install_count", "install_count_told"):
                if key in data and not isinstance(data[key], bool):
                    return _error(f"{key} is true or false", 400)
            if data.get("install_count_told") is True:
                counter.mark_told()
            if "install_count" in data:
                counter.set_on(data["install_count"])
            return _json({"install_count": counter.status()})
        for key in ("message", "email"):
            if data.get(key) is not None and not isinstance(data[key], str):
                return _error(f"{key} is text", 400)
        try:
            await feedback.send_feedback(data.get("message"), data.get("email"))
        except feedback.FeedbackError as exc:
            return _error(str(exc), 400 if feedback.site() is not None else 409)
        return _json({"sent": True})

    async def ai_key_get(request: web.Request) -> web.Response:
        out = keybox.status(basil.settings.env_file)
        if not is_local_request(request):
            out.update(editable=False, why="The key can only be changed in a browser on the PC Basil runs on.")
        return _json(out)

    async def ai_key_set(request: web.Request) -> web.Response:
        """{"key": "..."} saves it; DELETE removes it. This PC only, and the key is never sent back."""
        if not is_local_request(request):
            return _error("The key can only be changed in a browser on the PC Basil runs on.", 403)
        key = (await _body(request)).get("key") if request.method == "POST" else ""
        if request.method == "POST" and not key:
            return _error(keybox.BAD)
        keybox.save(basil.settings.env_file, key)  # a refusal is a ValueError whose words never hold the key
        keybox.forget_clients(basil)
        out = {**keybox.status(basil.settings.env_file), "mode": basil.brain.mode()}
        await basil.bus.publish("aikey.changed", {"set": out["set"]})  # so every screen's "No API key" chip updates
        return _json(out)

    # The Garmin box: sign in once in a browser on this PC; the password isn't kept, only Garmin's token
    garmin = garmin_link.GarminLink(basil.settings)
    garmin_here = "Garmin can only be connected or disconnected in a browser on this PC."
    garmin_rounds: set[asyncio.Task[Any]] = set()

    async def garmin_get(request: web.Request) -> web.Response:
        out = garmin.status()
        out["editable"] = is_local_request(request)
        out["last"] = None
        with contextlib.suppress(ValueError):
            out["last"] = json.loads(basil.db.get_setting("garmin.last_sync", "") or "null")
        return _json(out)

    async def garmin_set(request: web.Request) -> web.Response:
        """POST {email, password}, then POST /code {code} if asked; DELETE disconnects. Nothing sent is echoed."""
        if not is_local_request(request):
            return _error(garmin_here, 403)
        try:
            if request.method == "DELETE":
                await basil.garmin_sync.reset(garmin.disconnect)
            else:
                data = await _body(request)
                if request.path.endswith("/code"):
                    await asyncio.to_thread(garmin.code, str(data.get("code") or "").strip())
                else:
                    await asyncio.to_thread(garmin.sign_in, str(data.get("email") or "").strip(),
                                            str(data.get("password") or ""))
                if garmin.status()["connected"] and not garmin.status()["waiting_for_code"]:
                    await basil.garmin_sync.reset()
                    task = asyncio.create_task(basil.garmin_sync.run_round(full=True))  # first numbers now
                    garmin_rounds.add(task)
                    task.add_done_callback(garmin_rounds.discard)
        except garmin_link.GarminLinkError as exc:
            return _error(str(exc))
        return await garmin_get(request)

    async def settings_set(request: web.Request) -> web.Response:
        """Change one server switch: {"key": "quiet_hours", "value": {"start": "22:30", "end": "07:00"}}."""
        data = await _body(request)
        try:
            out = basil.switchboard.set(str(data.get("key", "")), data.get("value"))
        except ValueError as exc:
            return _error(str(exc))
        await basil.bus.publish("settings.changed", out)
        if out["key"] == "wit":
            await basil.bus.publish("persona.changed", {"wit": out["value"]})
        return _json(out)

    async def voice_sample(request: web.Request) -> web.Response:
        try:
            audio, mime = await basil.switchboard.voice_sample()
        except ValueError as exc:
            return _error(str(exc))
        return _json({"audio_b64": base64.b64encode(audio).decode(), "mime": mime})

    async def assistant_get(request: web.Request) -> web.Response:
        return _json(assistant_choice.read(basil))

    async def assistant_set(request: web.Request) -> web.Response:
        """{"name": "Maple", "avatar": "leaf"} (either one), or {"skip": true} on the first run."""
        try:
            out = assistant_choice.save(basil, await _body(request))
        except ValueError as exc:
            return _error(str(exc))
        await basil.bus.publish("settings.changed", {"key": "assistant", "value": out["name"]})
        return _json(out)

    async def house_setup_get(request: web.Request) -> web.Response:
        return _json(house_choice.read(basil))

    async def house_setup_set(request: web.Request) -> web.Response:
        try:
            return _json(house_choice.save(basil, await _body(request)))
        except ValueError as exc:
            return _error(str(exc))

    async def house_setup_find(request: web.Request) -> web.Response:
        if (await _body(request)).get("consent") is not True:
            return _error("say yes first: send {\"consent\": true}")
        return _json(await house_choice.find())


    async def sunrise_get(request: web.Request) -> web.Response:
        try:
            return _json(await sunrise_lamp.read(basil.hardware.home))
        except (HouseOffline, PermissionError) as exc:
            return _json({"available": False, "why": str(exc)})

    async def sunrise_set(request: web.Request) -> web.Response:
        data = await _body(request)
        if not isinstance(data.get("enabled"), bool):
            return _error("send {\"enabled\": true or false}")
        try:
            return _json(await sunrise_lamp.save(basil.hardware.home, data["enabled"],
                                                 str(data.get("entity_id") or "") or None))
        except ValueError as exc:
            return _error(str(exc))
        except (HouseOffline, PermissionError) as exc:
            return _error(str(exc), 502)

    async def wake_light_get(request: web.Request) -> web.Response:
        return _json({**basil.wakelight.status(), "choices": await basil.wakelight.choices()})

    async def wake_light_set(request: web.Request) -> web.Response:
        try:  # the screen is the user's own hand: the same check as a typed request
            return _json(await basil.wakelight.save(await _body(request), "hud"))
        except (ValueError, TypeError, PermissionError) as exc:
            return _error(str(exc))

    async def rewind_strip(request: web.Request) -> web.Response:
        return _json({"days": basil.rewind.strip(int(request.query.get("days", 14)))})

    async def rewind_highlights(request: web.Request) -> web.Response:
        return _json({"slides": await basil.rewind.highlights(basil.rewind.clock.now().date())})

    async def rewind_day(request: web.Request) -> web.Response:
        from datetime import date as _date

        try:
            day = _date.fromisoformat(request.match_info["day"])
        except ValueError:
            return _json({"error": "use YYYY-MM-DD"}, status=400)
        out: dict[str, Any] = {"facts": await basil.rewind.day(day)}
        if request.query.get("diary", "1") != "0":
            out["diary"] = await basil.rewind.diary(day, refresh=request.query.get("refresh") == "1")
        return _json(out)

    async def mind_get(request: web.Request) -> web.Response:
        return _json(basil.curiosity.snapshot())

    async def mind_journal(request: web.Request) -> web.Response:
        """Basil's journal, newest first (the card shows only the latest entry)."""
        return _json({"entries": basil.curiosity.journal()[::-1]})

    async def mind_reflect(request: web.Request) -> web.Response:
        return _json(await basil.curiosity.reflect("hud"))

    async def mind_answer(request: web.Request) -> web.Response:
        data = await _body(request)
        try:
            if data.get("skip"):
                return _json(basil.curiosity.skip(request.match_info["qid"]))
            return _json(await basil.curiosity.answer(request.match_info["qid"], str(data.get("answer") or "")))
        except KeyError:
            raise web.HTTPNotFound() from None
        except ValueError as exc:
            return _json({"error": str(exc)}, status=400)

    async def weather(request: web.Request) -> web.Response:
        return _json(await basil.weather.get())

    async def habits_get(request: web.Request) -> web.Response:
        private = request.query.get("private", "1") != "0"
        return _json(basil.habits.snapshot(include_private=private, weeks=53))  # the heatmap shows up to a year

    async def habits_set(request: web.Request) -> web.Response:
        data = await _body(request)
        try:
            return _json(await basil.habits.set(request.match_info["key"], data.get("day") or None,
                                                bool(data.get("done", True))))
        except KeyError:
            raise web.HTTPNotFound() from None
        except ValueError as exc:
            return _json({"error": str(exc)}, status=400)

    async def habits_add(request: web.Request) -> web.Response:
        data = await _body(request)
        try:
            return _json(await basil.habits.add(str(data.get("name") or ""), private=bool(data.get("private"))))
        except ValueError as exc:
            return _json({"error": str(exc)}, status=400)

    async def habits_archive(request: web.Request) -> web.Response:
        return _json({"archived": await basil.habits.archive(request.match_info["key"])})

    async def house_line() -> dict[str, Any]:
        """The Systems House row: not ok when a house Basil should be reading can't be read."""
        mode = basil.hardware.mode
        try:
            state = await basil.hardware.home.get_state() if mode == "live" else {}
        except Exception as exc:  # noqa: BLE001
            state = {"connected": False, "note": f"Reading the house failed ({type(exc).__name__})"}
        if state.get("connected") is False:
            return {"name": "House", "ok": False, "detail": mode,
                    "error": state.get("note") or "Basil can't read the house"}
        return {"name": "House", "ok": True, "detail": mode}

    async def vitals(request: web.Request) -> web.Response:
        """The machine plus Basil's own subsystems, for the Systems card."""
        snap = basil.vitals.snapshot(str(basil.settings.data_dir))
        try:
            spend = basil.usage.summary(1).get("today", {})
        except Exception:  # noqa: BLE001
            spend = {}
        inbox = basil.inbox
        subsystems = [
            {"name": "Brain", "ok": basil.brain.available, "detail": basil.settings.model},
            {"name": "Gmail", "ok": inbox.google is not None and not inbox.last_error,
             "detail": ("send + read" if inbox.can_send else "read only") if inbox.google is not None else "not connected",
             "error": inbox.last_error},
            {"name": "Inbox agent", "ok": inbox.enabled, "detail": f"last scan {int((time.time() - inbox.last_scan) / 60)}m ago"
             if inbox.last_scan else "waiting for first scan"},
            {"name": "Voice", "ok": getattr(basil.tts, "backup_ok", None) is not False,
             "detail": f"{basil.tts.name} · {getattr(basil.stt, 'name', type(basil.stt).__name__)}"
             + (" · backup voice not working" if getattr(basil.tts, "backup_ok", None) is False else "")},
            {"name": "Weather", "ok": basil.weather.enabled, "detail": "Open-Meteo" if basil.weather.enabled else "off"},
            {"name": "Reflection", "ok": bool(basil.settings.reflect_time),
             "detail": f"nightly {basil.settings.reflect_time}" if basil.settings.reflect_time else "off"},
            await house_line(),
        ]
        try:
            from .voice.allowance import systems_line as credits_line

            credits = await credits_line(basil.tts, basil.db)
            if credits:
                subsystems.append(credits)
        except Exception:  # noqa: BLE001
            log.debug("voice credits line failed", exc_info=True)
        try:
            from .lockpin import systems_line

            pin = systems_line(basil.settings)
            subsystems.append({"name": "Unlock PIN", "ok": pin["ok"], "detail": pin["value"],
                               **({"error": f"not set · run {pin['hint']}"} if not pin["ok"] else {})})
        except Exception:  # noqa: BLE001
            log.debug("lock PIN line failed", exc_info=True)
        try:
            subsystems.extend(basil.station_health.systems_lines())  # each wall tablet's battery and check-in
        except Exception:  # noqa: BLE001
            log.debug("station lines failed", exc_info=True)
        s = basil.settings
        if s.hardware_mode == "live" and s.ha_url and s.ha_token:  # only once the Green is wired in
            try:
                check = getattr(basil, "zigbee_check", None)
                if check is None:
                    from .setup import ha_entries, ha_states
                    from .zigbee import ZigbeeCheck

                    check = basil.zigbee_check = ZigbeeCheck(lambda: ha_entries(s.ha_url, s.ha_token),
                                                             lambda: ha_states(s.ha_url, s.ha_token))
                subsystems.append(await check.systems_line())
            except Exception:  # noqa: BLE001
                log.debug("zigbee line failed", exc_info=True)
            if basil.habackup.line:  # silent until Home Assistant's backup sensor has been read
                subsystems.append(basil.habackup.line)
        if basil.settings.frigate_url:
            from .cos.camerawatch import CameraWatch

            subsystems.append(await CameraWatch(basil.db, basil.settings).systems_line())
        try:
            from .brain.localbench import systems_line as bench_line

            bench = bench_line(basil.settings.data_dir)  # only once scripts/bench_local_llm.py has run
            if bench:
                subsystems.append(bench)
        except Exception:  # noqa: BLE001
            log.debug("local bench line failed", exc_info=True)
        try:
            from .brain.localeval import systems_line as eval_line

            graded = eval_line(basil.settings.data_dir)  # once the local quality gate has run
            if graded:
                subsystems.append(graded)
        except Exception:  # noqa: BLE001
            log.debug("local eval line failed", exc_info=True)
        proof = getattr(basil, "gate_proof", None)
        if proof:
            from .gateproof import summary

            s = summary(proof)
            subsystems.append({"name": "Unlock gate", "ok": s["ok"], "detail": s["value"],
                               **({"error": s["text"]} if not s["ok"] else {})})
        watch = getattr(basil, "loopwatch", None)
        return _json({**snap, "spend_today": spend, "subsystems": subsystems,
                      "holds": watch.summary() if watch else None})

    async def review_get(request: web.Request) -> web.Response:
        return _json(basil.review.latest() or {})

    async def review_run(request: web.Request) -> web.Response:
        return _json(await basil.review.run("hud"))

    async def review_add(request: web.Request) -> web.Response:
        try:
            return _json(await basil.review.add_move(int(request.match_info["i"])))
        except KeyError:
            raise web.HTTPNotFound() from None
        except (RuntimeError, ValueError) as exc:
            return _json({"error": str(exc)}, status=400)

    r.add_get("/api/review", review_get)
    r.add_post("/api/review/run", review_run)
    r.add_post("/api/review/moves/{i}", review_add)
    r.add_get("/api/vitals", vitals)
    r.add_get("/api/habits", habits_get)
    r.add_post("/api/habits", habits_add)
    r.add_post("/api/habits/{key}", habits_set)
    r.add_delete("/api/habits/{key}", habits_archive)
    r.add_get("/api/weather", weather)
    r.add_get("/api/mind", mind_get)
    r.add_get("/api/mind/journal", mind_journal)
    r.add_post("/api/mind/reflect", mind_reflect)
    r.add_post("/api/mind/questions/{qid}", mind_answer)
    r.add_get("/api/today", today)
    r.add_post("/api/today/overwhelm", overwhelm_set)
    r.add_post("/api/braindump/sort", braindump_sort)
    r.add_post("/api/braindump/save", braindump_save)
    r.add_get("/api/launch", launch_get)
    r.add_get("/api/trials", trials_get)
    r.add_post("/api/trials/{tid}/done", trials_done)
    r.add_post("/api/launch", launch_add)
    r.add_post("/api/launch/{pid}", launch_update)
    r.add_get("/api/rewind", rewind_strip)
    r.add_get("/api/bond", bond_get)
    r.add_get("/api/us/questions", us_questions)
    r.add_get("/api/us/aside", us_aside)
    r.add_get("/api/persona", persona_get)
    r.add_post("/api/persona", persona_set)
    r.add_get("/api/settings", settings_get)
    r.add_post("/api/settings", settings_set)
    r.add_post("/api/settings/voice-sample", voice_sample)
    r.add_get("/api/updates", updates_get)
    r.add_post("/api/updates", updates_set)
    r.add_get("/api/feedback", feedback_get)
    r.add_post("/api/feedback", feedback_set)
    r.add_get("/api/ai-key", ai_key_get)
    r.add_post("/api/ai-key", ai_key_set)
    r.add_delete("/api/ai-key", ai_key_set)
    r.add_get("/api/garmin", garmin_get)
    r.add_post("/api/garmin", garmin_set)
    r.add_post("/api/garmin/code", garmin_set)
    r.add_delete("/api/garmin", garmin_set)
    r.add_get("/api/assistant", assistant_get)
    r.add_post("/api/assistant", assistant_set)
    r.add_get("/api/house-setup", house_setup_get)
    r.add_post("/api/house-setup", house_setup_set)
    r.add_post("/api/house-setup/find", house_setup_find)
    r.add_get("/api/sunrise-lamp", sunrise_get)
    r.add_post("/api/sunrise-lamp", sunrise_set)
    r.add_get("/api/wake-light", wake_light_get)
    r.add_post("/api/wake-light", wake_light_set)
    r.add_get("/api/errors", log_errors)
    r.add_get("/api/roadmap", roadmap_get)
    r.add_post("/api/roadmap/star", roadmap_star)
    r.add_get("/api/unblock", unblock_get)
    r.add_post("/api/unblock", unblock_answer)
    r.add_get("/api/overnight", overnight_get)
    r.add_get("/api/keydates", keydates_get)
    r.add_get("/api/horizon", horizon_get)
    r.add_get("/api/since-slept", since_slept_get)
    r.add_post("/api/since-slept/seen", since_slept_seen)
    r.add_get("/api/handled", handled_get)
    r.add_post("/api/handled/{id:\\d+}/done", handled_done)
    r.add_get("/api/mission-hours", mission_hours_get)
    r.add_get("/api/mission-hours/trade", hour_trade_get)
    r.add_post("/api/mission-hours/trade", hour_trade_post)
    r.add_get("/api/mission-threads", mission_threads_get)
    r.add_get("/api/whatif", whatif_sliders_get)
    r.add_get("/api/page-watches", page_watches_get)
    r.add_get("/api/calendar-defense", calendar_defense_get)
    r.add_get("/api/week-went", week_went_get)
    r.add_get("/api/captains-log", captains_log_get)
    r.add_get("/api/letter", letter_get)
    r.add_get("/api/conflicts", conflicts_get)
    r.add_get("/api/trip/landing", trip_landing_get)

    async def weekend_get(request: web.Request) -> web.Response:
        """Friday 3 PM to Saturday 9 PM: the weekend at a glance (or {"active": false})."""
        try:
            got = await basil.weekend.preview()
        except Exception as exc:  # noqa: BLE001
            return _json({"active": False, "error": type(exc).__name__})
        return _json({"active": True, **got} if got else {"active": False})

    r.add_get("/api/weekend", weekend_get)
    r.add_get("/api/headsup/muted", headsup_muted_get)
    r.add_post("/api/headsup/muted", headsup_muted_post)
    r.add_delete("/api/headsup/muted", headsup_muted_delete)
    r.add_get("/api/headsup/snooze", headsup_snooze_get)
    r.add_post("/api/headsup/snooze", headsup_snooze_post)
    r.add_delete("/api/headsup/snooze", headsup_snooze_delete)
    r.add_post("/api/overnight/dismiss", overnight_dismiss)
    r.add_get("/api/rewind/highlights", rewind_highlights)  # before {day}, which would swallow it
    r.add_get("/api/rewind/{day}", rewind_day)
    r.add_get("/api/inbox", inbox_get)
    r.add_post("/api/inbox/scan", inbox_scan)
    r.add_post("/api/inbox/ingest", inbox_ingest)

    async def inbox_cold_get(request: web.Request) -> web.Response:
        try:
            days = max(1, min(30, int(request.query.get("days", 7))))
        except ValueError:
            return _error("days must be a number")
        return _json(basil.inbox.cold_digest(days))

    async def inbox_cold_post(request: web.Request) -> web.Response:
        data = await _body(request)
        if "filter_recruiters" not in data:
            return _error("say filter_recruiters: true or false")
        basil.inbox.set_filter_recruiters(bool(data["filter_recruiters"]))
        return _json(basil.inbox.cold_digest())

    r.add_get("/api/inbox/cold", inbox_cold_get)
    r.add_post("/api/inbox/cold", inbox_cold_post)

    async def inbox_send(request: web.Request) -> web.Response:
        if own_code_running(request):
            return _error("a command or skill Basil started is running on this PC; tap Send again when it's done", 409)
        data = await _body(request)
        try:
            to = str(data.get("to") or "")
            if not to:  # a tap has to name the address it was shown: an old screen can't send blind
                return _json({"error": "Reload this screen so it can show you the address first"}, status=400)
            out = await basil.inbox.send_draft(request.match_info["msg_id"], int(request.match_info["pid"]),
                                               data.get("draft"), to=to)
        except KeyError:
            raise web.HTTPNotFound() from None
        except (PermissionError, ValueError) as exc:
            return _json({"error": str(exc)}, status=400)
        return _json(out)

    r.add_post("/api/inbox/{msg_id}/dismiss", inbox_dismiss)
    r.add_post("/api/inbox/{msg_id}/read-aloud", inbox_read_aloud)
    async def inbox_reply_to(request: web.Request) -> web.Response:
        try:
            return _json({"to": await basil.inbox.reply_to(request.match_info["msg_id"])})
        except KeyError:
            raise web.HTTPNotFound() from None

    r.add_get("/api/inbox/{msg_id}/reply-to", inbox_reply_to)
    r.add_post("/api/inbox/{msg_id}/{pid}/send", inbox_send)
    r.add_post("/api/inbox/{msg_id}/{pid}", inbox_decide)
    async def fresh_start_add(request: web.Request) -> web.Response:
        data = await _body(request)
        try:
            item = await basil.fresh.add_item(str(data.get("title") or ""), str(data.get("first_action") or ""),
                                              str(data.get("why") or ""), str(data.get("due") or ""),
                                              str(data.get("link") or ""), int(data.get("minutes") or 0),
                                              source=str(data.get("source") or "hud"))
        except (ValueError, TypeError) as exc:
            return _json({"error": str(exc)}, status=400)
        return _json(item)

    r.add_get("/api/fresh-start", fresh_start)
    r.add_post("/api/fresh-start", fresh_start_add)
    r.add_post("/api/fresh-start/{key}", fresh_start_mark)
    r.add_get("/api/fresh-start/home-occupation", home_occupation)
    r.add_post("/api/alerts/ack", alerts_ack)
    r.add_post("/api/alerts/snooze", alerts_snooze)
    r.add_get("/api/protocols", protocols_list)
    r.add_post("/api/protocols/{key}", protocol_run)
    r.add_get("/api/lightshow", light_show_get)
    r.add_post("/api/lightshow/{which}", light_show_run)
    r.add_get("/api/push/key", push_key)
    r.add_post("/api/push/subscribe", push_subscribe)
    r.add_post("/api/push/unsubscribe", push_unsubscribe)
    r.add_post("/api/push/test", push_test)
    r.add_post("/api/push/act/{token}", push_act)
    r.add_post("/share-target", share_target)
    r.add_post("/api/notify", notify)
    r.add_get("/api/briefing/episodes", briefing_episodes)
    r.add_get("/api/briefing/episodes/{name}", briefing_episode)
    r.add_get("/api/phone", phone)
    r.add_post("/api/phone/connect", phone_connect)
    r.add_get("/api/usage", usage)
    r.add_get("/api/setup", setup_checklist)
    r.add_post("/api/setup/draft-entity-map", setup_draft_map)
    async def home_photo(request: web.Request) -> web.StreamResponse:
        """Only photos the home layout lists, from data/home_photos; nothing else on disk is reachable."""
        name = request.match_info["name"]
        layout = basil.home_layout or {}
        allowed = {Path(p.get("file", "")).name for p in (layout.get("photos") or {}).values() if isinstance(p, dict)}
        path = basil.settings.data_dir / "home_photos" / name
        if name not in allowed or not path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Cache-Control": "private, max-age=3600"})

    r.add_get("/api/home/photo/{name}", home_photo)
    r.add_get("/api/home/layout", home_layout)
    r.add_get("/api/scout", scout_report)
    r.add_post("/api/scout/run", scout_run)

    # ------------------------------------------------------------------ memory and learning
    async def memories(request: web.Request) -> web.Response:
        return _json(basil.memory.list(request.query.get("kind") or None, int(request.query.get("limit", 200)),
                                       request.query.get("status") or None))

    async def add_memory(request: web.Request) -> web.Response:
        data = await _body(request)
        from .tools.memory_tools import looks_secret

        if looks_secret(str(data.get("content", ""))):
            return _error("that looks like a password, card number or ID number; Basil doesn't store those")
        if data.get("kind") == "rule":
            return _json(basil.memory.get(basil.learning.add_rule(data["content"])), 201)
        memory_id = basil.memory.remember(data["content"], kind=data.get("kind", "fact"), tags=data.get("tags"),
                                          importance=float(data.get("importance", 0.5)), source="hud",
                                          provenance=data.get("provenance", "stated"))
        return _json(basil.memory.get(memory_id), 201)

    async def edit_memory(request: web.Request) -> web.Response:
        data = await _body(request)
        return _json(basil.memory.update(int(request.match_info["id"]), data.get("content"), data.get("tags"),
                                         data.get("importance"), data.get("kind")))

    async def memory_review(request: web.Request) -> web.Response:
        """This week's "is this still true?" facts; answered with POST /api/memories/{id}/answer."""
        return _json(basil.learning.review_queue())

    async def delete_memory(request: web.Request) -> web.Response:
        gone = basil.memory.forget(int(request.match_info["id"]))
        basil.db.scrub()
        return _json({"deleted": gone})

    async def answer_memory(request: web.Request) -> web.Response:
        data = await _body(request)
        return _json(await basil.learning.answer_proposal(int(request.match_info["id"]), data.get("answer", ""),
                                                          data.get("correction")))

    async def forget(request: web.Request) -> web.Response:
        data = await _body(request)
        return _json(await basil.learning.forget(str(data.get("what", ""))))

    async def routines(request: web.Request) -> web.Response:
        return _json(basil.memory.learn_routines())

    async def conversation_search(request: web.Request) -> web.Response:
        """Everything we've said, searched locally: ?q=gym floor&k=5&days=90."""
        try:
            k = max(1, min(20, int(request.query.get("k", 5))))
            days = int(request.query["days"]) if request.query.get("days") else None
        except ValueError:
            return _error("k and days must be numbers")
        q = request.query.get("q", "").strip()
        moments = await asyncio.to_thread(basil.convo_search.search, q, k, days) if q else []
        return _json({"query": q, "moments": moments})

    async def episodes(request: web.Request) -> web.Response:
        return _json(basil.memory.recent_episodes(int(request.query.get("limit", 50))))

    def switched_off(request: web.Request) -> web.Response | None:
        """A feature the user switched off in the morning reveal refuses its routes until he turns it back on."""
        flag = basil.flags.blocks(request.path)
        return _error(f"switched off ({flag}); turn it back on from the morning reveal", 404) if flag else None

    async def thread(request: web.Request) -> web.Response:
        """One conversation everywhere: the last hours of phone voice, HUD chat and the wall tablets, oldest first."""
        if (off := switched_off(request)) is not None:
            return off
        try:
            hours = float(request.query.get("hours", 12))
            limit = int(request.query.get("limit", 30))
        except ValueError:
            return _error("hours and limit must be numbers", 400)
        return _json({"turns": basil.thread.recent(hours=hours, limit=limit)})

    async def keep_list(request: web.Request) -> web.Response:
        """What I keep: every kind of data, how many, from when to when, and where it lives."""
        return switched_off(request) or _json(await asyncio.to_thread(basil.keep.inventory))  # walks folders

    async def keep_export(request: web.Request) -> web.Response:
        if (off := switched_off(request)) is not None:
            return off
        kind = request.match_info["kind"]
        try:
            data = await asyncio.to_thread(basil.keep.export, kind)  # reads every note or row
        except KeyError:
            return _error("no kind of data called that", 404)
        resp = _json(data)
        resp.headers["Content-Disposition"] = f'attachment; filename="basil-{kind}.json"'
        return resp

    async def keep_delete(request: web.Request) -> web.Response:
        """Two taps: without a token it arms the delete and returns one; with that token (within a minute) it deletes."""
        if (off := switched_off(request)) is not None:
            return off
        kind = request.match_info["kind"]
        token = str((await _body(request)).get("token", "") or "")
        try:
            out = basil.keep.delete(kind, token) if token else basil.keep.arm(kind)
        except KeyError:
            return _error("no kind of data called that", 404)
        except PermissionError as exc:
            return _error(str(exc), 409)
        if "deleted" in out:
            await basil.bus.publish("keep.deleted", {"kind": kind, "deleted": out["deleted"]})
        return _json(out)

    # cards of features that are off by default: name -> is it on right now ("cards" in /api/flags; the HUD shows them)
    extra_cards: dict[str, Any] = {}
    if automations_web.install(app, basil, lambda q: own_code_running(q)):  # off unless BASIL_AUTOMATIONS=on
        extra_cards["automations"] = lambda: True

    if senses_web.install(app, basil, lambda q: own_code_running(q)):  # with the rules engine, or in the demo house
        extra_cards["senses"] = lambda: True
    docsin.install(app, basil, lambda q: own_code_running(q))  # every route answers "off" unless BASIL_DOCS_IN=on
    extra_cards["docs_in"] = docsin.enabled  # read each time: the card comes and goes with the switch
    billcheck.install(app, basil)  # every route answers 404 unless BASIL_BILL_CHECK=on (read each request)
    extra_cards["bill_check"] = billcheck.enabled
    beside_host.install(app, basil, lambda q: own_code_running(q), HUD_DIST)  # off until the person turns it on
    voicelog.install(app, basil)  # the Gym page's confirm step; every route answers "off" unless BASIL_TRAINING_LOG=on

    async def flags_get(request: web.Request) -> web.Response:
        """Feature flags: which overnight features are switched off, and what each switch does."""
        cards = [name for name, on in extra_cards.items() if on()]
        return _json({**basil.flags.page(), **({"cards": cards} if cards else {})})

    async def flags_set(request: web.Request) -> web.Response:
        data = await _body(request)
        try:
            out = basil.flags.set(str(data.get("id", "")), bool(data.get("on", False)))
        except ValueError as exc:
            return _error(str(exc))
        await basil.bus.publish("flags.changed", out)
        return _json(out)

    async def projects_get(request: web.Request) -> web.Response:
        """Project files in Basil's workspace, with how many notes, decisions, tasks and timeline lines each has."""
        return switched_off(request) or _json({"projects": basil.projects.list()})

    r.add_get("/api/projects", projects_get)
    r.add_get("/api/flags", flags_get)
    r.add_post("/api/flags", flags_set)
    r.add_get("/api/keep", keep_list)
    r.add_get("/api/keep/{kind}/export", keep_export)
    r.add_post("/api/keep/{kind}/delete", keep_delete)
    r.add_get("/api/memories", memories)
    r.add_post("/api/memories", add_memory)
    r.add_get("/api/memories/review", memory_review)
    r.add_patch("/api/memories/{id}", edit_memory)
    r.add_delete("/api/memories/{id}", delete_memory)
    r.add_post("/api/memories/{id}/answer", answer_memory)
    r.add_post("/api/forget", forget)
    r.add_post("/api/routines/learn", routines)
    r.add_get("/api/episodes", episodes)
    r.add_get("/api/thread", thread)

    async def instant_stats(request: web.Request) -> web.Response:
        """Instant commands: how often each everyday command was answered in code, and the last one's time."""
        return _json(basil.instant.stats())

    r.add_get("/api/instant", instant_stats)

    async def offer_get(request: web.Request) -> web.Response:
        """Acme Coaching's offer page: each part with where it came from, and what's still to fill."""
        return switched_off(request) or _json(basil.offer.page())

    async def offer_post(request: web.Request) -> web.Response:
        """Edit one part ({part, value}), hand it back ({part, reset: true}), redraft, or export to the workspace."""
        if (off := switched_off(request)) is not None:
            return off
        data = await _body(request)
        try:
            if data.get("export"):
                return _json(basil.offer.export())
            if data.get("redraft"):
                basil.offer.draft()
            elif data.get("reset"):
                basil.offer.reset(str(data.get("part", "")))
            else:
                basil.offer.update(str(data.get("part", "")), data.get("value"))
        except (TypeError, ValueError) as exc:
            return _error(str(exc), 400)
        return _json(basil.offer.page())

    async def pipeline_get(request: web.Request) -> web.Response:
        """The lead pipeline: by where conversations came from, stalled leads, touches due."""
        return switched_off(request) or _json(basil.pipeline.view())

    async def pipeline_capture(request: web.Request) -> web.Response:
        if (off := switched_off(request)) is not None:
            return off
        data = await _body(request)
        out = basil.pipeline.capture(str(data.get("sentence", "")))
        if out is None:
            return _error("say it like: talked to Mike at the gym about coaching, follow up Tuesday", 400)
        return _json({**out, "said": basil.pipeline.spoken(out)})

    async def pipeline_channel(request: web.Request) -> web.Response:
        if (off := switched_off(request)) is not None:
            return off
        data = await _body(request)
        try:
            return _json(basil.pipeline.set_channel(int(request.match_info["cid"]), str(data.get("channel", ""))))
        except KeyError:
            raise web.HTTPNotFound() from None
        except ValueError as exc:
            return _error(str(exc), 400)

    async def network_get(request: web.Request) -> web.Response:
        """Who can help each mission, when the user last talked to them, and the next ask (?mission= narrows it)."""
        if (off := switched_off(request)) is not None:
            return off
        from .cos.network import MISSION_NAMES

        mid = request.query.get("mission") or None
        return _json(basil.network.view(mid if mid in MISSION_NAMES else None))

    r.add_get("/api/network", network_get)
    r.add_get("/api/pipeline", pipeline_get)
    r.add_post("/api/pipeline/capture", pipeline_capture)
    r.add_post("/api/pipeline/{cid}/channel", pipeline_channel)
    r.add_get("/api/offer", offer_get)
    r.add_post("/api/offer", offer_post)
    r.add_get("/api/conversations/search", conversation_search)

    # ------------------------------------------------------------------ skills
    async def skills(request: web.Request) -> web.Response:
        basil.skills.check_for_changes()
        return _json(basil.skills.list_dicts())

    def _pin_ok(data: dict[str, Any]) -> bool:
        return not basil.settings.pin_hash or verify_pin(data.get("pin"), basil.settings.pin_hash)

    async def approve_skill(request: web.Request) -> web.Response:
        if own_code_running(request):
            return _error("a command or skill Basil started is running on this PC; approve again when it's done", 409)
        data = await _body(request)
        if not _pin_ok(data):
            return _error("approving a skill needs your PIN", 403)
        return _json(await basil.skills.approve(request.match_info["name"], approver="hud",
                                               reviewed=str(data.get("sha256") or "")))

    async def revoke_skill(request: web.Request) -> web.Response:
        await basil.skills.revoke(request.match_info["name"])
        return _json({"revoked": request.match_info["name"]})

    async def delete_skill(request: web.Request) -> web.Response:
        return _json({"deleted": await basil.skills.delete(request.match_info["name"])})

    r.add_get("/api/skills", skills)
    r.add_post("/api/skills/{name}/approve", approve_skill)
    r.add_post("/api/skills/{name}/revoke", revoke_skill)
    r.add_delete("/api/skills/{name}", delete_skill)

    # ------------------------------------------------------------------ confirmations
    def own_code_running(request: web.Request) -> bool:
        """A call from this PC while a PC command, a skill or a Claude run Basil started is going could be that code
        pressing the user's button: Confirm, approving a skill and answering the builder refuse it."""
        busy = getattr(getattr(basil, "pc", None), "running", 0) or getattr(getattr(basil, "skills", None), "running", 0)
        busy = busy or handoff_running(basil.claude_inbox.root)
        return bool(busy) and request.remote in ("127.0.0.1", "::1")

    @web.middleware
    async def mark_own_code(request: web.Request, handler: Any) -> web.StreamResponse:
        token = OWN_CODE.set(lambda: own_code_running(request))  # a socket's chat tasks inherit it (SR13)
        try:
            return await handler(request)
        finally:
            OWN_CODE.reset(token)

    app.middlewares.append(mark_own_code)

    async def confirmations(request: web.Request) -> web.Response:
        return _json({"pin_required": basil.confirmations.pin_required,
                      "pending": [a.to_dict() for a in basil.confirmations.list_pending()]})

    async def confirm(request: web.Request) -> web.Response:
        if own_code_running(request):
            return _error("a command or skill Basil started is running on this PC; tap Confirm again when it's done",
                          409)
        data = await _body(request)
        action_id = request.match_info["id"]
        pending = {a.id: a for a in basil.confirmations.list_pending()}
        if action_id not in pending:
            return _error("no pending action with that id (it may have expired)", 404)
        result = await basil.confirmations.confirm(action_id, pin=data.get("pin"), source="hud_button",
                                                   words="tapped Confirm in the HUD")
        await basil.bus.publish("confirmation.done", {"id": action_id, "description": pending[action_id].description,
                                                      "source": "hud"})
        return _json({"confirmed": action_id, "result": result})

    async def cancel(request: web.Request) -> web.Response:
        return _json({"cancelled": basil.confirmations.cancel(request.match_info["id"])})

    r.add_get("/api/confirmations", confirmations)
    r.add_post("/api/confirmations/{id}/confirm", confirm)
    r.add_post("/api/confirmations/{id}/cancel", cancel)

    # ------------------------------------------------------------------ tasks, loops, notifications
    async def tasks(request: web.Request) -> web.Response:
        return _json({"tasks": basil.board.list(request.query.get("state") or None,
                                                request.query.get("include_done") == "1"),
                      "counts": basil.board.counts()})

    async def add_task(request: web.Request) -> web.Response:
        data = await _body(request)
        bad = [k for k in ("title", "state", "note", "next_action", "due", "question", "default_answer",
                           "blocked_reason") if k in data and not isinstance(data[k], str)]
        if bad:
            return _error(f"{bad[0]} must be text", 400)
        return _json(await basil.board.add(data.get("title", ""), data.get("state", "working"), data.get("note", ""),
                                           data.get("next_action", ""), data.get("due", ""), data.get("question", ""),
                                           data.get("default_answer", ""), data.get("blocked_reason", "")), 201)

    async def edit_task(request: web.Request) -> web.Response:
        data = await _body(request)
        return _json(await basil.board.update(int(request.match_info["id"]), **data))

    async def delete_task(request: web.Request) -> web.Response:
        return _json({"deleted": await basil.board.delete(int(request.match_info["id"]))})

    async def loops(request: web.Request) -> web.Response:
        return _json(basil.loops.list(request.query.get("status", "open")))

    async def add_loop(request: web.Request) -> web.Response:
        data = await _body(request)
        return _json(await basil.loops.add(data.get("what", ""), data.get("who", ""),
                                           data.get("direction", "i_owe"), data.get("due", "")), 201)

    async def close_loop(request: web.Request) -> web.Response:
        data = await _body(request)
        return _json(await basil.loops.close(int(request.match_info["id"]), data.get("status", "closed")))

    async def notifications(request: web.Request) -> web.Response:
        return _json(basil.notifier.list(int(request.query.get("limit", 50))))

    async def seen(request: web.Request) -> web.Response:
        data = await _body(request)
        marked = basil.notifier.mark_seen(data.get("ids"))
        if marked:
            await basil.bus.publish("notification.seen", {"count": marked})
        return _json({"marked": marked})

    async def notification_drawer(request: web.Request) -> web.Response:
        """The HUD's pull-down drawer: the last week of notices grouped by day and kind, with deep links."""
        from .cos.drawer import build_drawer
        try:
            days = max(1, min(30, int(request.query.get("days", 7))))
        except ValueError:
            return _error("days must be a number")
        now = basil.clock.now()
        rows = basil.db.query("SELECT id, ts, kind, text, spoken, held_for_quiet, seen FROM notifications "
                              "WHERE ts>=? ORDER BY id DESC LIMIT 400", ((now.timestamp() - days * 86400),))
        return _json(build_drawer(rows, now, days))

    async def missed_get(request: web.Request) -> web.Response:
        out = basil.missed.digest()
        out.pop("notice_ids", None)
        return _json(out)

    async def missed_seen(request: web.Request) -> web.Response:
        out = basil.missed.take()
        await basil.bus.publish("notification.seen", {"count": len(out["notice_ids"])})
        return _json({"marked": len(out["notice_ids"]), "count": out["count"]})

    async def since_left_post(request: web.Request) -> web.Response:
        body = await _body(request)
        return _json(basil.since_left.seen(str(body.get("device") or "")))

    async def notice_feedback(request: web.Request) -> web.Response:
        data = await _body(request)
        note = basil.db.one("SELECT id, kind FROM notifications WHERE id=?", (int(request.match_info["id"]),))
        if note is None:
            return _error("no such notification", 404)
        try:
            basil.insights.record_feedback(note["kind"], str(data.get("outcome", "")), note["id"])
        except ValueError as exc:
            return _error(str(exc))
        basil.notifier.mark_seen([note["id"]])
        cooldown = None
        if basil.notifier.cooldowns is not None:
            cooldown = basil.notifier.cooldowns.record(note["kind"], str(data.get("outcome", "")))
            if cooldown.get("changed"):
                await basil.bus.publish("notify.cooldown", cooldown)
        bar = basil.notifier.bars.record(note["kind"], str(data.get("outcome", ""))) if basil.notifier.bars is not None else None
        if bar and (bar.get("raised") or bar.get("lifted")):
            await basil.bus.publish("notify.bar", bar)
        return _json({"ok": True, "kind": note["kind"], "outcome": data.get("outcome"), "cooldown": cooldown, "bar": bar})

    async def station_heartbeat(request: web.Request) -> web.Response:
        body = await _body(request)
        try:
            out = basil.station_health.heartbeat(str(body.get("station") or ""), body.get("battery"),
                                                 body.get("charging"), body.get("device"))
        except ValueError as exc:
            return _error(str(exc))
        basil.stations.seen(out["station"])
        from .hudbuild import build_id

        return _json({**out, "build": build_id(HUD_DIST)})  # an idle tablet reloads when this changes

    async def ws_ticket(request: web.Request) -> web.Response:
        """A 10-minute, read-only ticket for URLs that can't carry a header (media, camera frames), or with
        {"socket": true} a one-time ticket for the WebSocket a screen types on."""
        data = await _body(request) if request.can_read_body else {}
        return _json(_tickets(request.app).issue(socket=data.get("socket") is True,
                                                 device=request.get(DEVICE_KEY, "")))

    async def build_get(request: web.Request) -> web.Response:
        from .hudbuild import build_id

        return _json({"build": build_id(HUD_DIST)})

    async def cooldowns_get(request: web.Request) -> web.Response:
        cd = basil.notifier.cooldowns
        bars = basil.notifier.bars
        return _json({"cooldowns": cd.listing() if cd is not None else [], "bars": bars.listing() if bars is not None else []})

    async def cooldowns_delete(request: web.Request) -> web.Response:
        kind = request.query.get("kind") or str((await _body(request)).get("kind") or "")
        cd = basil.notifier.cooldowns
        lifted = basil.notifier.bars.reset(kind) if basil.notifier.bars is not None else False
        if (cd is None or not cd.reset(kind)) and not lifted:
            return _error("that kind isn't waiting longer", 404)
        await basil.bus.publish("notify.cooldown", {"kind": kind, "level": 0, "changed": True})
        return _json({"ok": True})

    async def insights(request: web.Request) -> web.Response:
        scan = await asyncio.to_thread(basil.insights.scan, force=request.query.get("rescan") == "1")
        return _json({"insights": basil.insights.list(), "scan": scan})

    async def answer_insight(request: web.Request) -> web.Response:
        data = await _body(request)
        try:
            result = await basil.insights.answer(request.match_info["key"], str(data.get("answer", "")))
        except KeyError as exc:
            return _error(str(exc), 404)
        except ValueError as exc:
            return _error(str(exc))
        return _json(result)

    async def checkin(request: web.Request) -> web.Response:
        return _json(await basil.checkins.run(force=request.query.get("force") == "1", manual=True))

    async def mindmap(request: web.Request) -> web.Response:
        graph = basil.mindmap.graph()
        graph["last_refresh"] = basil.mindmap_updater.last_run
        return _json(graph)

    async def mindmap_refresh(request: web.Request) -> web.Response:
        return _json(await basil.mindmap_updater.refresh("hud"))

    async def mindmap_add(request: web.Request) -> web.Response:
        data = await _body(request)
        parent = data.get("parent_id")
        if parent is None:
            root = basil.mindmap.root()
            parent = root["id"] if root else None
        if parent is None:
            raise web.HTTPBadRequest(text="the mind map is empty")
        return _json(await basil.mindmap.add(str(data.get("label", "")), int(parent), source="user",
                                             notes=str(data.get("notes", "")), due=str(data.get("due", ""))), 201)

    async def mindmap_edit(request: web.Request) -> web.Response:
        data = await _body(request)
        fields = {k: data.get(k) for k in ("label", "notes", "status", "due", "parent_id")}
        if data.get("label") or data.get("parent_id") is not None:
            fields.update(source="user", provenance="stated")
        node = await basil.mindmap.edit_by_owner(int(request.match_info["id"]), **fields)
        return _json(await basil.mindmap.verify(node["id"]))

    async def mindmap_archive(request: web.Request) -> web.Response:
        return _json(await basil.mindmap.archive(int(request.match_info["id"])))

    r.add_get("/api/mindmap", mindmap)
    r.add_post("/api/mindmap/refresh", mindmap_refresh)
    r.add_post("/api/mindmap/nodes", mindmap_add)
    r.add_patch("/api/mindmap/nodes/{id}", mindmap_edit)
    r.add_delete("/api/mindmap/nodes/{id}", mindmap_archive)
    r.add_get("/api/tasks", tasks)
    r.add_post("/api/tasks", add_task)
    r.add_patch("/api/tasks/{id}", edit_task)
    r.add_delete("/api/tasks/{id}", delete_task)
    r.add_get("/api/loops", loops)
    r.add_post("/api/loops", add_loop)
    r.add_post("/api/loops/{id}/close", close_loop)

    async def loop_followups(request: web.Request) -> web.Response:
        from .cos.followup import followups

        return _json({"drafts": followups(basil.loops.list(), basil.awaiting.meta(), basil.clock.now(),
                                          basil.settings.display_name)})

    r.add_get("/api/loops/followups", loop_followups)

    async def make_smaller(request: web.Request) -> web.Response:
        data = await _body(request)
        try:
            out = await basil.smaller.split(str(data.get("title") or ""), str(data.get("context") or ""),
                                            str(data.get("key") or ""), bool(data.get("force")))
        except ValueError as e:
            return _error(str(e))
        except RuntimeError as e:
            return _error(str(e), 503)
        if data.get("task_id"):  # save the steps onto the task as its checklist note
            from .cos.smaller import as_note

            task = basil.board.get(int(data["task_id"]))
            if task is None:
                return _error("no such task", 404)
            old = str(task.get("note") or "").strip()
            await basil.board.update(task["id"], note=(f"{old}\n\n" if old else "") + as_note(out),
                                     next_action=task.get("next_action") or out["steps"][0]["text"])
        return _json(out)

    r.add_post("/api/smaller", make_smaller)

    async def steptimes_get(request: web.Request) -> web.Response:
        return _json({"running": basil.steptimes.running()})

    async def steptimes_post(request: web.Request) -> web.Response:
        """Start, finish or cancel timing one plan step."""
        data = await _body(request)
        action = str(data.get("action") or "")
        finished = None
        try:
            if action == "start":
                basil.steptimes.start(str(data.get("step") or ""), int(data.get("minutes") or 0))
            elif action == "done":
                finished = basil.steptimes.done()
            elif action == "cancel":
                basil.steptimes.cancel()
            else:
                return _error("action is start, done or cancel")
        except (TypeError, ValueError) as e:
            return _error(str(e))
        return _json({"running": basil.steptimes.running(), "finished": finished})

    r.add_get("/api/steptimes", steptimes_get)
    r.add_post("/api/steptimes", steptimes_post)

    async def promises_get(request: web.Request) -> web.Response:
        return _json({"pending": basil.promises.pending()})

    async def promise_answer(request: web.Request) -> web.Response:
        data = await _body(request)
        pid = request.match_info["id"]
        if data.get("track") is False:
            if not await basil.promises.decline(pid):
                return _error("no such promise", 404)
            return _json({"declined": pid})
        try:
            loop = await basil.promises.accept(pid, str(data.get("what") or ""),
                                               due=str(data["due"]) if "due" in data else None)
        except KeyError:
            return _error("no such promise", 404)
        except ValueError as e:
            return _error(str(e))
        return _json({"tracked": loop}, 201)

    r.add_get("/api/promises", promises_get)
    r.add_post("/api/promises/{id}", promise_answer)

    async def receipts_get(request: web.Request) -> web.Response:
        """"Hold you to it?" asks waiting for the user, and the commitments he's held to with the real count now."""
        return _json({"pending": basil.receipts.pending(), "held": basil.receipts.board()})

    async def receipt_answer(request: web.Request) -> web.Response:
        data = await _body(request)
        try:
            held = await basil.receipts.answer(request.match_info["id"], data.get("hold") is not False)
        except KeyError:
            return _error("no such commitment", 404)
        return _json({"held": held})

    r.add_get("/api/receipts", receipts_get)
    r.add_post("/api/receipts/{id}", receipt_answer)

    # the welcome-home surprise (basil/cos/welcome.py): this PC only, so only someone at the desk sets it off
    async def welcome_here(request: web.Request) -> web.Response:
        """The HUD on this PC saw a touch or a key: The user's at the desk, so he's home."""
        if request.get(AUTH_KEY) != "local":
            return _error("this PC only", 403)
        return _json({"fired": await basil.welcome.arrived("pc")})

    async def welcome_arm(request: web.Request) -> web.Response:
        if request.get(AUTH_KEY) != "local":
            return _error("this PC only", 403)
        return _json({"armed": basil.welcome.arm(str((await _body(request)).get("left_at") or ""))})

    async def welcome_get(request: web.Request) -> web.Response:
        if request.get(AUTH_KEY) != "local":
            return _error("this PC only", 403)
        return _json({"armed": basil.welcome.armed()})

    async def handled_own(request: web.Request) -> web.Response:
        """The phone's "Handled for you": the last day's finished work, read from records (basil/cos/ownwork.py)."""
        from .cos.ownwork import own_work

        return _json(own_work(basil.db, basil.ladder.done()))

    async def installplan_get(request: web.Request) -> web.Response:
        return _json(basil.installplan.plan())

    async def installplan_mark(request: web.Request) -> web.Response:
        """{"here": true} or {"installed": true} for one item of the install order."""
        data = await _body(request)
        try:
            return _json(basil.installplan.mark(request.match_info["key"],
                                                here=data.get("here") if "here" in data else None,
                                                installed=data.get("installed") if "installed" in data else None))
        except KeyError:
            return _error("no such item", 404)

    r.add_get("/api/installplan", installplan_get)
    r.add_post("/api/installplan/{key}", installplan_mark)
    r.add_post("/api/welcome/here", welcome_here)
    r.add_post("/api/welcome/arm", welcome_arm)
    r.add_get("/api/welcome", welcome_get)
    r.add_get("/api/notifications", notifications)
    r.add_post("/api/stations/heartbeat", station_heartbeat)
    r.add_get("/api/build", build_get)
    r.add_post("/api/ws-ticket", ws_ticket)
    r.add_get("/api/cooldowns", cooldowns_get)
    r.add_delete("/api/cooldowns", cooldowns_delete)
    r.add_post("/api/notifications/seen", seen)
    r.add_get("/api/notifications/drawer", notification_drawer)
    r.add_post("/api/notifications/{id}/feedback", notice_feedback)
    r.add_get("/api/handled/own", handled_own)
    r.add_get("/api/missed", missed_get)
    r.add_post("/api/missed/seen", missed_seen)
    r.add_post("/api/since-left", since_left_post)
    r.add_get("/api/insights", insights)
    r.add_post("/api/insights/{key}/answer", answer_insight)
    r.add_post("/api/checkin", checkin)

    # ------------------------------------------------------------------ packages (from shipping emails)
    async def packages_list(request: web.Request) -> web.Response:
        return _json({"arriving": basil.packages.arriving(),
                      "last_scan": basil.db.get_setting("packages.last_scan"),
                      "connected": basil.packages.google is not None})

    async def packages_scan(request: web.Request) -> web.Response:
        if request.query.get("rebuild") == "1":  # re-read everything with the current rules
            return _json(await basil.packages.rebuild())
        return _json(await basil.packages.scan())

    async def packages_dismiss(request: web.Request) -> web.Response:
        if not basil.packages.dismiss(request.match_info["pid"]):
            return _error("no package with that id", 404)
        return _json({"dismissed": True})

    r.add_get("/api/packages", packages_list)
    r.add_post("/api/packages/scan", packages_scan)
    r.add_post("/api/packages/{pid}/dismiss", packages_dismiss)

    async def attention_get(request: web.Request) -> web.Response:
        """The wall display's attention queue: only what needs the user (see cos/attention.py)."""
        from .cos.attention import build_queue
        try:
            packages = basil.packages.arriving()
        except Exception:  # a bad package row must never blank the wall display
            log.exception("attention: packages failed")
            packages = []
        items = build_queue(pending=[a.to_dict() for a in basil.confirmations.list_pending()],
                            loops=basil.loops.list("open"), keydates=basil.keydates.upcoming(3),
                            packages=packages, today=basil.clock.now().date())
        return _json({"items": items, "count": len(items)})

    r.add_get("/api/attention", attention_get)

    # ------------------------------------------------------------------ focus mode (holds non-urgent notices)
    async def focus_get(request: web.Request) -> web.Response:
        return _json(basil.focus.status())

    async def focus_start(request: web.Request) -> web.Response:
        body = await _body(request)
        try:
            minutes = int(body.get("minutes") or 45)
        except (TypeError, ValueError):
            return _error("minutes must be a number", 400)
        return _json(await basil.focus.start(minutes, str(body.get("label") or "")))

    async def focus_park(request: web.Request) -> web.Response:
        """The focus tunnel's "park a thought": kept out of sight until the block ends, then filed."""
        body = await _body(request)
        try:
            return _json(await basil.focus.park(str(body.get("text") or "")))
        except ValueError as exc:
            return _error(str(exc), 400)

    async def fits_get(request: web.Request) -> web.Response:
        """What fits in N minutes: the one pick, its line, and the focus label for Start."""
        try:
            minutes = int(request.query.get("minutes") or 20)
        except ValueError:
            return _error("minutes must be a number", 400)
        if not 5 <= minutes <= 240:
            return _error("minutes must be between 5 and 240", 400)
        return _json(await basil.fits.suggest(minutes))

    client_errors: list[float] = []

    async def errors_client(request: web.Request) -> web.Response:
        """A HUD card that crashed: logged as one ERROR line, so it shows in Systems → Recent errors.
        At most 20 a minute, so a card failing in a loop can't flood the log."""
        import re

        data = await _body(request)
        now = time.time()
        client_errors[:] = [t for t in client_errors if now - t < 60]
        if len(client_errors) >= 20:
            return _json({"logged": False, "reason": "too many just now"})
        client_errors.append(now)
        card = re.sub(r"[^A-Za-z0-9 _-]", "", str(data.get("card") or ""))[:40] or "card"
        message = " ".join(str(data.get("message") or "unknown error").split())[:300]
        log.error("HUD card %s failed: %s", card, message)
        return _json({"logged": True})

    async def voice_speed_set(request: web.Request) -> web.Response:
        """How fast Basil talks, for every voice: 0.8 to 1.6 (1.2 by default)."""
        from .voice import speed as voice_speed

        data = await _body(request)
        try:
            value = voice_speed.set_speed(basil.db, basil.tts, float(data.get("speed")))
        except (TypeError, ValueError):
            return _error("speed must be a number", 400)
        await basil.bus.publish("voice.speed", {"speed": value})
        return _json({"speed": value})

    async def pc_get(request: web.Request) -> web.Response:
        """Basil's control of this PC: on or off, and what he did lately (the audit trail)."""
        # supported: PC control is Windows-only; the HUD hides the card elsewhere
        return _json({"enabled": basil.pc.enabled, "history": basil.pc.history(12),
                      "supported": sys.platform == "win32"})

    async def pc_set(request: web.Request) -> web.Response:
        data = await _body(request)
        basil.pc.set_enabled(bool(data.get("enabled")))
        return _json({"enabled": basil.pc.enabled})

    async def autostart_get(request: web.Request) -> web.Response:
        """Does the Basil app open by itself when the user signs in to Windows?"""
        from . import autostart

        return _json(autostart.status())

    async def autostart_set(request: web.Request) -> web.Response:
        from . import autostart

        data = await _body(request)
        try:
            out = await asyncio.to_thread(autostart.enable if data.get("enabled") else autostart.disable)
        except (OSError, subprocess.SubprocessError) as exc:
            return _error(f"couldn't change the sign-in shortcut: {exc}", 500)
        return _json(out)

    def _missing(exc: KeyError) -> str:
        return str(exc.args[0]) if exc.args else "not found"

    async def staff_get(request: web.Request) -> web.Response:
        """Basil's staff: who works for him, their recent work, and today's spice from the Chief of Mischief."""
        return _json({"staff": basil.staff.status(), "work": basil.staff.recent(None, 15), "spice": basil.staff.spice()})

    async def brain_get(request: web.Request) -> web.Response:
        """Basil's minds: which goes first, whether the local model is there, and the backup brain."""
        local = basil.local_mind
        b = basil.backup_brain
        ready = local is not None and await local.ready()  # first, so status() names the model that was checked
        return _json({
            "mode": basil.brain.mode(),
            "background": basil.brain.background_mode(),
            "claude_fallback": basil.brain.claude_fallback(),
            "haiku_jobs": basil.db.get_setting(JOB_MODEL_KEY, "") == "haiku",
            "claude": basil.brain.available,
            "local": ({**local.status(), "ready": ready} if local is not None
                      else {"configured": False, "ready": False}),
            "backup": b.status() if b is not None else {"ready": False},
            "jobs": job_costs(basil.db, basil.clock.now().date()),
            "governor": governor.status(basil.db, basil.clock.now().date(), basil.brain.local is not None),
        })

    async def governor_set(request: web.Request) -> web.Response:
        """{"purpose": "rewind", "budget": 2.5} sets the user's monthly budget for a feature; budget null removes it."""
        data = await _body(request)
        try:
            b = data.get("budget")
            governor.set_budget(basil.db, str(data.get("purpose") or ""), None if b in (None, "") else float(b))
        except (TypeError, ValueError) as exc:
            return _error(str(exc), 400)
        return _json(governor.status(basil.db, basil.clock.now().date(), basil.brain.local is not None))

    async def brain_try(request: web.Request) -> web.Response:
        """One turn on a chosen mind in a test conversation (never in the user's history), without changing his
        choice: {"text", "engine": "local"|"claude"} -> which mind answered, the reply, how long, tools used."""
        data = await _body(request)
        text = " ".join(str(data.get("text") or "").split())[:2000]
        engine = str(data.get("engine") or "local")
        if not text or engine not in ("claude", "local"):
            return _error("text is required, and engine is local or claude", 400)
        session = "zz-test-brain-try"
        basil.brain.reset(session)
        started = time.monotonic()
        from .brain.backup import ClaudeUnavailable

        try:
            reply = await basil.brain.ask(text, session=session, source="hud", prefer=engine)
        except ClaudeUnavailable as exc:
            return _error(str(exc), 503)
        out = reply.to_dict()
        return _json({"engine": out.get("engine") or "claude", "asked": engine, "text": out.get("text", ""),
                      "ms": round((time.monotonic() - started) * 1000),
                      "tools": [c.get("name") for c in out.get("tool_calls") or []]})

    async def brain_set(request: web.Request) -> web.Response:
        """{"mode": "claude"|"local"} picks the first mind for the user's own turns; {"background": ...} the first
        mind for background jobs (check-ins, autonomous rounds, staff). Either or both."""
        data = await _body(request)
        if not {"mode", "background", "claude_fallback", "haiku_jobs"} & set(data):
            return _error("mode is claude or local", 400)
        for key in ("mode", "background"):  # check everything before saving anything: a 400 changes nothing
            if key in data and str(data[key]) not in ("claude", "local"):
                return _error(f"{key} is claude or local", 400)
        if "claude_fallback" in data and not isinstance(data["claude_fallback"], bool):
            return _error("claude_fallback is true or false", 400)
        if "haiku_jobs" in data and not isinstance(data["haiku_jobs"], bool):
            return _error("haiku_jobs is true or false", 400)
        if "haiku_jobs" in data:
            basil.db.set_setting(JOB_MODEL_KEY, "haiku" if data["haiku_jobs"] else "")
        if "claude_fallback" in data:  # true lets a turn meant for the local mind fall back to a paid Claude call
            basil.db.set_setting("brain.claude_fallback", "on" if data["claude_fallback"] else "")
        for key, setting in (("mode", "brain.mode"), ("background", "brain.background")):
            if key in data:
                basil.db.set_setting(setting, str(data[key]))
                basil.db.set_setting("brain.until", "")  # the user's own flip cancels a "rest of the night" revert
        out = {"mode": basil.brain.mode(), "background": basil.brain.background_mode()}
        if "claude_fallback" in data:
            out["claude_fallback"] = basil.brain.claude_fallback()
        if "haiku_jobs" in data:
            out["haiku_jobs"] = data["haiku_jobs"]
        await basil.bus.publish("brain.mode", out)
        return _json(out)

    async def local_models_get(request: web.Request) -> web.Response:
        """The local models Ollama has, which one Basil uses, and the last test run of each."""
        local = basil.local_mind
        if local is None:
            return _json({"configured": False, "models": [], "current": "", "bench": {}})
        try:
            benches = json.loads(basil.db.get_setting("brain.local_bench", "{}") or "{}")
        except ValueError:
            benches = {}
        try:
            models = await local.models()
        except Exception as exc:  # noqa: BLE001 - Ollama not running: say so, the page still works
            return _json({"configured": True, "models": [], "current": local.model, "bench": benches,
                          "error": f"Ollama isn't answering ({type(exc).__name__})"})
        from .brain import model_router

        info = getattr(local, "_info", {})
        return _json({"configured": True, "current": local.model, "bench": benches,
                      "tier": (local.hw or {}).get("tier"), "recommend": model_router.recommend(local.hw),
                      "routes": {k: {"model": r.model, "tools": r.tools, "why": r.reason}
                                 for k, r in local.routes.items()},
                      "models": [{**m, "current": local.is_current(m["name"]), "refused": model_router.banned(m["name"]),
                                  "tools": model_router.tool_ok({**m, **info.get(m["name"], {})})} for m in models]})

    async def local_model_pull(request: web.Request) -> web.Response:
        """Download the model recommended for this PC: {"model": tag}. Only on the owner's click in Systems, and
        only the recommended tag (brain/model_router.py). It runs in the background; progress is "brain.local.pull"."""
        local = basil.local_mind
        if local is None:
            return _error("the local brain isn't set up", 409)
        from .brain import model_router

        model = str((await _body(request)).get("model") or "").strip()
        offer = model_router.recommend(local.hw)["model"]
        if model != offer:
            return _error(f"only the model recommended for this PC ({offer}) can be downloaded here", 400)
        from . import localsetup

        if (block := localsetup.pull_block(local)):  # not enough free space: said before anything downloads
            return _error(block, 409)
        if local.pulling and local.pulling.get("status") not in ("success", "failed"):
            return _json({"ok": True, "model": model, "started": False})  # one download at a time
        local.pulling = {"model": model, "status": "starting", "percent": -1, "mbps": 0.0, "done": False, "error": ""}
        basil.bus.spawn(local.pull(model), name="local-pull")
        return _json({"ok": True, "model": model, "started": True})

    async def local_model_set(request: web.Request) -> web.Response:
        """Switch the local model, with a test run first: {"model": "gpt-oss:20b"}. A model that fails the test (or
        isn't installed) isn't switched to; the test's speed is kept to show next to it."""
        local = basil.local_mind
        if local is None:
            return _error("the local brain isn't set up", 409)
        model = str((await _body(request)).get("model") or "").strip()
        try:
            names = [m["name"] for m in await local.models()]
        except Exception as exc:  # noqa: BLE001
            return _error(f"Ollama isn't answering ({type(exc).__name__})", 503)
        if model not in names:
            return _error(f"{model or 'that'} isn't installed in Ollama", 404)
        from .brain import model_router

        if model_router.banned(model):
            return _error(f"{model} is an abliterated or uncensored model; Tactwell never uses one", 403)
        try:
            ctx = await local.context_length(model)
        except Exception as exc:  # noqa: BLE001
            return _error(f"I couldn't read {model}'s settings from Ollama ({type(exc).__name__})", 502)
        tier = await local.tier(model)
        if tier == "chat":
            return _error(f"{model} can't use tools reliably, so I kept {local.model}", 409)
        if ctx < NUM_CTX and tier != "compact":  # a small-context tool model runs the compact turn
            return _error(f"{model} reads only {ctx:,} tokens and a turn needs {NUM_CTX:,}, so I kept {local.model} "
                          "(config/ollama/basil.Modelfile shows the fix)", 409)
        try:
            result = await local.bench(model)
        except Exception as exc:  # noqa: BLE001
            return _error(f"{model} failed its test run: {exc}"[:240], 502)
        try:
            benches = json.loads(basil.db.get_setting("brain.local_bench", "{}") or "{}")
        except ValueError:
            benches = {}
        benches[model] = result
        basil.db.set_setting("brain.local_bench", json.dumps(benches))
        if result.get("write_tps", 0) <= 0 or not result.get("sample"):  # tokens but no words is a failed run too
            return _error(f"{model} answered nothing in its test run, so I kept {local.model}", 502)
        local.use(model)
        basil.db.set_setting("brain.local_model", model)
        await basil.bus.publish("brain.mode", {"local_model": model})
        return _json({"ok": True, "current": model, "bench": result})

    r.add_get("/api/brain/local/models", local_models_get)
    r.add_post("/api/brain/local/model", local_model_set)
    r.add_post("/api/brain/local/pull", local_model_pull)

    from . import localfirst, localsetup, packs

    async def packs_get(request: web.Request) -> web.Response:
        """The first-run packs: which are on, which pages a skipped pack hides, and whether the picker shows."""
        return _json(packs.status(basil.db))

    async def packs_set(request: web.Request) -> web.Response:
        """{"packs": ["home_voice", "fitness"]} saves the pick: any of the three, or none. It applies at once:
        each chosen pack's tools, pages and features are on; a pack left out adds nothing."""
        try:
            picked = packs.choose(basil.db, (await _body(request)).get("packs"))
        except ValueError as exc:
            return _error(str(exc), 400)
        packs.apply(basil, picked)
        out = packs.status(basil.db)
        await basil.bus.publish("packs.changed", {"packs": picked, "hidden_tabs": out["hidden_tabs"]})
        return _json(out)

    async def packs_sample(request: web.Request) -> web.Response:
        """{"pack": "fitness"} runs that pack's try-it card on made-up data (basil/pack_samples.py). Nothing of the
        owner's is read or written, no device moves and nothing goes online."""
        from . import pack_samples

        pack = (await _body(request)).get("pack")
        if not isinstance(pack, str) or pack not in pack_samples.SAMPLES:
            return _error(f"pack is one of: {', '.join(pack_samples.SAMPLES)}", 400)
        return _json(await pack_samples.run(pack, basil.clock))

    local_first_lock = asyncio.Lock()  # one test run at a time: a second click waits for the first

    async def local_first_get(request: web.Request) -> web.Response:
        """How the last local setup went, and the plain list of what still goes online."""
        return _json(localfirst.last_result(basil))

    async def local_first_run(request: web.Request) -> web.Response:
        """Find or start Ollama, pick a model that answers, and turn the local text jobs on once one does
        (basil/localfirst.py). Only on the owner's click; nothing is downloaded."""
        async with local_first_lock:
            return _json(await localfirst.setup(basil))

    r.add_get("/api/packs", packs_get)
    r.add_post("/api/packs", packs_set)
    r.add_post("/api/packs/sample", packs_sample)
    async def local_first_install(request: web.Request) -> web.Response:
        """Put Ollama on this PC: download its own installer from ollama.com, check the signature is Ollama's, run
        it for this user (basil/localsetup.py). Only on the owner's click, and only with {"agree": true}; it runs
        in the background and GET /api/local-first shows how far it is."""
        local = basil.local_mind
        if (await _body(request)).get("agree") is not True:
            return _error("nothing is downloaded without your yes", 400)
        if not localsetup.can_install(local):
            return _error(f"Ollama can only be installed from here on a Windows PC. Get it from "
                          f"{localfirst.OLLAMA_DOWNLOAD}.", 409)
        if localfirst.ollama_exe():
            return _error("Ollama is already on this PC. Press Check again.", 409)
        if localsetup.INSTALL.get("status") not in localsetup.WORKING:  # one install at a time
            localsetup.INSTALL.update(busy=False, status="downloading", percent=-1, mbps=0.0, ok=False,
                                      say="Downloading Ollama from ollama.com.")
            basil.bus.spawn(localsetup.install_ollama(local), name="ollama-install")
        return _json(localfirst.last_result(basil))

    r.add_get("/api/local-first", local_first_get)
    r.add_post("/api/local-first", local_first_run)
    r.add_post("/api/local-first/install", local_first_install)

    async def backup_brain_get(request: web.Request) -> web.Response:
        """The backup brain: is it ready (model on disk, engine installed), loaded, and how often it stood in."""
        b = basil.backup_brain
        return _json(b.status() if b is not None else {"ready": False, "loaded": False, "model": "", "answers": 0})

    async def backup_brain_try(request: web.Request) -> web.Response:
        """Ask the backup brain directly (Claude isn't involved), to check it works."""
        b = basil.backup_brain
        if b is None or not b.ready:
            return _error("the backup brain isn't set up on this PC", 409)
        data = await _body(request)
        text = str(data.get("text", "")).strip()[:500] or "In one sentence: are you working?"
        try:
            answer = await b.answer(text, session="zz-backup-try", source=str(data.get("source") or "chat"),
                                    context=str(data.get("context") or ""))
        except Exception as exc:  # noqa: BLE001
            return _error(f"the backup brain failed: {type(exc).__name__}: {exc}", 500)
        return _json({"answer": answer, **b.status()})

    async def kpis_get(request: web.Request) -> web.Response:
        """The scorecard: The user's KPIs, Basil's own and his staff's, each with a target and a status."""
        return _json(await basil.kpis.scorecard())

    async def kpis_target(request: web.Request) -> web.Response:
        data = await _body(request)
        try:
            out = basil.kpis.set_target(str(data.get("key", "")), data.get("target"))
        except (TypeError, ValueError) as exc:
            return _error(str(exc), 400)
        return _json(out)

    async def staff_spice(request: web.Request) -> web.Response:
        """Just today's dare (the Today chip reads this instead of the whole staff payload)."""
        return _json({"spice": basil.staff.spice()})

    async def staff_assign(request: web.Request) -> web.Response:
        data = await _body(request)
        try:
            work = await basil.staff.assign(request.match_info["name"], str(data.get("task", "")), by="owner")
        except KeyError as exc:
            return _error(_missing(exc), 404)
        except (ValueError, RuntimeError) as exc:
            return _error(str(exc), 400)
        return _json(work)

    async def staff_let_go(request: web.Request) -> web.Response:
        try:
            return _json(await basil.staff.let_go(request.match_info["name"], by="owner"))
        except KeyError as exc:
            return _error(_missing(exc), 404)

    async def staff_respond(request: web.Request) -> web.Response:
        """The user's answer to a spice: 'in' or 'pass' (Cayenne goes gentler after a run of passes)."""
        data = await _body(request)
        try:
            return _json(await basil.staff.respond(int(request.match_info["id"]), str(data.get("response", ""))))
        except KeyError as exc:
            return _error(_missing(exc), 404)
        except ValueError as exc:
            return _error(str(exc), 400)

    async def staff_to_task(request: web.Request) -> web.Response:
        """A HUD tap is the user: one of a staff report's next actions becomes a task."""
        from .staff.followthrough import to_task

        data = await _body(request)
        work = basil.staff.work(int(request.match_info["id"]))
        if work is None:
            return _error("no such report", 404)
        try:
            return _json({"task": await to_task(basil.board, work, int(data.get("index", -1)))})
        except (TypeError, ValueError) as exc:
            return _error(str(exc), 400)

    async def staff_to_hold(request: web.Request) -> web.Response:
        """A HUD tap is the user: hold calendar time for a next action (the calendar tool's confirmation still applies)."""
        from .skills.registry import ToolContext
        from .staff.followthrough import to_hold

        data = await _body(request)
        work = basil.staff.work(int(request.match_info["id"]))
        if work is None:
            return _error("no such report", 404)
        try:
            out = await to_hold(basil.registry, work, int(data.get("index", -1)), str(data.get("start") or ""),
                                int(data.get("minutes") or 30), ToolContext(session="hud", source="hud"))
        except (TypeError, ValueError) as exc:
            return _error(str(exc), 400)
        return _json(out, status=400) if "error" in out else _json(out)

    async def roadmap_nights(request: web.Request) -> web.Response:
        """Each past night's debrief from the changelog: shipped, starred picks, what waited on the user."""
        return _json({"nights": await asyncio.to_thread(basil.roadmap.nights)})

    async def roadmap_evolution(request: web.Request) -> web.Response:
        """How Basil changed night by night, before and after: tests, things to ask for, upgrades shipped."""
        evo = getattr(basil, "evolution", None)
        # off the event loop: it parses the whole changelog
        return _json(await asyncio.to_thread(evo.view) if evo is not None else {"nights": [], "line": "", "first": ""})

    async def leading_get(request: web.Request) -> web.Response:
        """Each mission's leading inputs, last 7 days against the 7 before (read-only), plus what "+1" can log."""
        lead = getattr(basil, "leading", None)
        if lead is None:
            return _json({"since": "", "missions": [], "line": ""})
        await lead.refresh_meetings()
        return _json(lead.view())

    async def leading_log(request: web.Request) -> web.Response:
        """A "+1" tap on a mission card (the user's own tap, never an automation). {mission, name, n?, undo?}; undo takes
        back today's latest tap of that input."""
        lead = getattr(basil, "leading", None)
        if lead is None:
            return _error("leading indicators are off", 404)
        body = await _body(request)
        try:
            if body.get("undo"):
                out = lead.undo(str(body.get("mission") or ""), str(body.get("name") or ""))
            else:
                out = lead.log(str(body.get("mission") or ""), str(body.get("name") or ""), int(body.get("n", 1)))
        except (ValueError, TypeError) as exc:
            return _error(str(exc))
        return _json(out)

    async def capabilities_get(request: web.Request) -> web.Response:
        """The capability map: everything Basil can do, grouped by mission, with the words to ask for each
        (read-only; the command palette lists it). ?mission= narrows it like the voice answer does."""
        cmap = getattr(basil, "capmap", None)
        return _json(cmap.view(request.query.get("mission", "")) if cmap is not None
                     else {"groups": [], "total": 0, "line": ""})

    async def feature_day(request: web.Request) -> web.Response:
        """This morning's "Try: …" chip: something Basil can do that the user hasn't used yet (5 AM to noon)."""
        return _json(basil.featureday.today())

    async def feature_day_dismiss(request: web.Request) -> web.Response:
        return _json({"dismissed": basil.featureday.dismiss()})

    async def my_protocols_get(request: web.Request) -> web.Response:
        from .cos.myprotocols import describe

        return _json({"protocols": [{"name": p["name"], "steps": [describe(s) for s in p["steps"]]}
                                    for p in basil.myprotocols.all().values()]})

    async def my_protocols_remove(request: web.Request) -> web.Response:
        if not basil.myprotocols.delete(request.match_info["name"]):
            return _error("no protocol by that name", 404)
        return _json({"removed": True})

    async def my_protocols_run(request: web.Request) -> web.Response:
        proto = basil.myprotocols.all().get(request.match_info["name"].lower())
        if proto is None:
            return _error("no protocol by that name", 404)
        return _json({"text": await basil.myprotocols.run(proto, source="hud")})

    async def watches_get(request: web.Request) -> web.Response:
        """Emails the user asked Basil to watch for, each one-shot, lapsing after 14 days."""
        return _json({"watches": basil.mailwatch.list()})

    async def watches_remove(request: web.Request) -> web.Response:
        if not basil.mailwatch.remove(request.match_info["wid"]):
            return _error("no such watch (it may have fired or lapsed)", 404)
        return _json({"removed": True})

    async def leave_by(request: web.Request) -> web.Response:
        """Events in the next four hours at a place the user gave a drive time for, with when to leave, plus the early
        start counted back to wake-up (null outside its hours or with no taught step)."""
        return _json({"next": await basil.leaveby.upcoming(), "places": list(basil.leaveby.places().values()),
                      "plan": await basil.morningplan.card()})

    async def focus_window(request: web.Request) -> web.Response:
        """Today's best focus window, from the user's own history and today's free gaps (null when there's no gap)."""
        return _json(await basil.focuswindow.today())

    async def focus_window_schedule(request: web.Request) -> web.Response:
        from datetime import datetime as _dt

        data = await _body(request)
        if data.get("cancel"):
            return _json({"scheduled": False, "cancelled": basil.focus.unschedule()})
        try:
            start, until = _dt.fromisoformat(str(data.get("start"))), _dt.fromisoformat(str(data.get("end")))
            plan = basil.focus.schedule(start, until, "Focus window")
        except (TypeError, ValueError) as exc:
            return _error(str(exc) or "start and end must be times", 400)
        return _json({"scheduled": True, **plan})

    async def dossier_get(request: web.Request) -> web.Response:
        """'What do you know about Dana?': Basil's records plus the latest mail and calendar, each with its source."""
        try:
            return _json(await basil.dossier.full(request.query.get("q", "")))
        except ValueError as exc:
            return _error(str(exc), 400)

    async def lifegraph_get(request: web.Request) -> web.Response:
        """'How is Dana connected?': the life graph around one node, or with no q its size and where to start."""
        q = request.query.get("q", "").strip()
        if not q:
            return _json(basil.lifegraph.overview())
        from .cos.lifegraph import spoken as graph_spoken

        out = basil.lifegraph.around(q)
        return _json({**out, "spoken": graph_spoken(out)})

    async def glossary_get(request: web.Request) -> web.Response:
        return _json(basil.glossary_view())

    async def glossary_set(request: web.Request) -> web.Response:
        data = await _body(request)
        try:
            row = basil.glossary.set(str(data.get("term") or ""), data.get("meaning"), data.get("say"))
        except ValueError as exc:
            return _error(str(exc), 400)
        await basil.bus.publish("glossary.changed", {"terms": [row["term"]]})
        return _json(row)

    async def glossary_delete(request: web.Request) -> web.Response:
        term = request.match_info["term"]
        if request.query.get("skip"):  # a question the user doesn't want: never asked again
            done = basil.glossary.skip(term)
        else:
            done = basil.glossary.remove(term)
        if not done:
            return _error("no such term", 404)
        await basil.bus.publish("glossary.changed", {"terms": [term.upper()]})
        return _json({"ok": True})

    async def meeting_prep(request: web.Request) -> web.Response:
        """Within an hour of a meeting with someone: who, the last threads with them, loops, decisions, notes."""
        return _json({"events": await basil.meetingprep.upcoming()})

    async def client_prep(request: web.Request) -> web.Response:
        """Half an hour before a real session with a CRM client: who, their goal, the last session, what's next."""
        card = await basil.session_prep.now()
        return _json({"active": card is not None, **(card or {})})

    async def badge_get(request: web.Request) -> web.Response:
        """The number for the app icon: real emails waiting on the user, questions waiting on him, confirmations."""
        from .cos.badge import current

        return _json(current(basil))

    async def pins_get(request: web.Request) -> web.Response:
        return _json({"pins": basil.pins.list()})

    async def pins_add(request: web.Request) -> web.Response:
        data = await _body(request)
        try:
            pin = await basil.pins.add(str(data.get("text") or ""), str(data.get("sub") or ""),
                                       str(data.get("tab") or ""), str(data.get("kind") or "card"))
        except ValueError as exc:
            return _error(str(exc), 400)
        return _json(pin)

    async def pins_remove(request: web.Request) -> web.Response:
        if not await basil.pins.remove(request.match_info["pid"]):
            return _error("no such pin (it may have lapsed)", 404)
        return _json({"removed": True})

    async def week_capacity(request: web.Request) -> web.Response:
        """This week as booked against free waking hours per day, with deadlines and free blocks."""
        return _json(await basil.capacity.week())

    async def focus_stop(request: web.Request) -> web.Response:
        out = await basil.focus.stop()
        if out.get("summary"):
            out["summary"] = out["summary"]["text"]
        return _json(out)

    async def missions_get(request: web.Request) -> web.Response:
        """The user's missions, each with its metric against target and a status computed from real data."""
        await basil.missions.refresh_calendar()  # cached 10 min; gives a training move today's free time
        board = basil.missions.board(include_inactive=request.query.get("all") == "1")
        mt = getattr(basil, "missionteams", None)
        if mt is not None and basil.flags.is_on("23-mission-teams") and isinstance(board, dict):
            mt.annotate(board.get("missions") or [])  # "Lead: Cayenne · $1.20 of $5.00 this month"
        return _json(board)

    async def missions_add(request: web.Request) -> web.Response:
        body = await _body(request)
        try:
            target = body.get("target")
            out = basil.missions.add(str(body.get("name") or ""), str(body.get("outcome") or ""),
                                     target=float(target) if target not in (None, "") else None,
                                     deadline=body.get("deadline") or None, why=str(body.get("why") or ""),
                                     unit=str(body.get("unit") or ""))
        except (ValueError, TypeError) as exc:
            return _error(str(exc))
        await basil.bus.publish("missions.changed", {"id": out["id"]})
        return _json(out)

    async def missions_edit(request: web.Request) -> web.Response:
        body = dict(await _body(request))
        mid = request.match_info["mid"]
        try:
            value = body.pop("value", None)
            out = basil.missions.log_value(mid, float(value)) if value is not None else None
            if body or out is None:
                out = basil.missions.update(mid, body)
        except KeyError:
            return _error("no such mission", 404)
        except (ValueError, TypeError) as exc:
            return _error(str(exc))
        await basil.bus.publish("missions.changed", {"id": mid})
        return _json(out)

    async def mission_journal_get(request: web.Request) -> web.Response:
        from .cos.network import MISSION_NAMES

        mid = request.match_info["mid"]
        if mid not in MISSION_NAMES:  # exact ids only: a custom mission never borrows another's journal by its words
            return _json({"entries": [], "note": "Basil keeps journals for his three built-in missions only."})
        return _json(basil.journal.entries(mid, 12))

    async def quarterly_get(request: web.Request) -> web.Response:
        """The quarter's retrospective and next quarter's proposals; reading it changes nothing."""
        return _json(basil.quarterly.draft())

    async def warcouncil_get(request: web.Request) -> web.Response:
        """This week's war council, held now if it's Sunday evening and not held yet; otherwise null until asked."""
        wc = basil.warcouncil
        council = await wc.hold() if wc.due() else wc.cached()
        return _json({"council": council, "due": wc.due()})

    async def mission_replay_get(request: web.Request) -> web.Response:
        """A mission card's scrubber: real readings day by day, the pace line, and the journal's turning points."""
        from .cos.network import MISSION_NAMES

        mid = request.match_info["mid"]
        events = basil.journal.entries(mid, 60)["entries"] if mid in MISSION_NAMES else []
        try:
            return _json(basil.missions.replay(mid, events))
        except KeyError:
            return _error(f"no mission {mid!r}", 404)

    async def warcouncil_hold(request: web.Request) -> web.Response:
        body = await _body(request)
        council = await basil.warcouncil.hold(refresh=bool(body.get("refresh")))
        await basil.bus.publish("missions.council", {"sunday": council["sunday"]})
        return _json({"council": council, "due": False})

    async def warcouncil_block(request: web.Request) -> web.Response:
        body = await _body(request)
        try:
            council = basil.warcouncil.answer_block(request.match_info["bid"], bool(body.get("yes")))
        except KeyError as exc:
            return _error(str(exc).strip("'"), 404)
        await basil.bus.publish("missions.council", {"sunday": council["sunday"]})
        return _json({"council": council, "due": False})

    async def onething_get(request: web.Request) -> web.Response:
        return _json(basil.onething.card())

    async def moonshot_get(request: web.Request) -> web.Response:
        return _json({"drafts": basil.moonshot.drafts()})

    async def moonshot_post(request: web.Request) -> web.Response:
        data = await _body(request)
        try:
            return _json(await basil.moonshot.draft(str(data.get("goal") or "")))
        except ValueError as exc:
            return _error(str(exc))

    async def moonshot_accept(request: web.Request) -> web.Response:
        try:
            return _json(basil.moonshot.accept(request.match_info["did"], person=True))  # a HUD tap is the user
        except KeyError:
            return _error("no such draft", 404)
        except ValueError as exc:
            return _error(str(exc))

    async def moonshot_discard(request: web.Request) -> web.Response:
        return _json({"discarded": basil.moonshot.discard(request.match_info["did"])})

    async def ladder_get(request: web.Request) -> web.Response:
        return _json(basil.ladder.status())

    async def ladder_review(request: web.Request) -> web.Response:
        """The trust ledger's weekly review; each category's "Ask me first" posts to /api/autonomy/ladder."""
        return _json(basil.ladder.week_review())

    async def ladder_post(request: web.Request) -> web.Response:
        """A HUD tap is the user: set one category's level. The fixed gates (unlock, open, disarm, money, send) refuse."""
        data = await _body(request)
        try:
            basil.ladder.set_level(str(data.get("category") or ""), str(data.get("level") or ""), "hud")
        except (PermissionError, ValueError) as exc:
            return _error(str(exc))
        return _json(basil.ladder.status())

    async def programradar_get(request: web.Request) -> web.Response:
        return _json(basil.programradar.status())

    async def doingnow_get(request: web.Request) -> web.Response:
        """Everything working for the user right now, each with why and its cost (plain code, no model call)."""
        return _json(await basil.doingnow.collect())

    async def onething_start(request: web.Request) -> web.Response:
        try:
            out = await basil.onething.start(person=True)  # a HUD tap is the user
        except LookupError as exc:
            return _error(str(exc), 409)
        return _json(out)

    async def reveal_demo(request: web.Request) -> web.Response:
        """The morning reveal's live demo: the item's logged "Try:" phrase, run through Basil's instant path (no
        model call). Only phrases from the changelog run, never text from the request, and never one that could
        unlock, open, send or spend."""
        import asyncio as _asyncio

        from .cos.hold import REQUEST_SOURCE

        item_id = request.match_info["item"]
        phrase = basil.roadmap.demo_for(item_id)
        if not phrase:
            return _error("no live demo for that item", 404)
        runner = getattr(basil, "run_protocol_text", None)
        answer = None
        if runner is not None:
            token = REQUEST_SOURCE.set("hud")  # The user tapped it
            try:
                answer = await _asyncio.wait_for(runner(phrase), 30)
            except Exception:  # noqa: BLE001 - the demo says it couldn't run; the reveal goes on
                log.warning("reveal demo %s failed", item_id, exc_info=True)
            finally:
                REQUEST_SOURCE.reset(token)
        if not answer:
            return _json({"phrase": phrase, "answer": None,
                          "reason": "This one needs the full brain: say it to Basil in chat."})
        return _json({"phrase": phrase, "answer": answer})

    async def localeval_get(request: web.Request) -> web.Response:
        ev = basil.localeval
        return _json({"running": ev.running, "last": ev.last()})

    async def localeval_run(request: web.Request) -> web.Response:
        ev = basil.localeval
        started = ev.start()
        return _json({"running": True, "started": started, "last": ev.last()})

    async def weekplan_get(request: web.Request) -> web.Response:
        """This week's plan if the user has asked for one; null until then."""
        return _json({"plan": basil.weekplan.shown()})

    async def weekplan_make(request: web.Request) -> web.Response:
        body = await _body(request)
        if body.get("training_target") is not None:
            try:
                basil.weekplan.set_training_target(int(body["training_target"]))
            except (TypeError, ValueError):
                return _error("training_target must be a number from 0 to 7")
        plan = await basil.weekplan.plan(refresh=True, ahead=basil.weekplan.upcoming() is not None)
        await basil.bus.publish("weekplan.changed", {"monday": plan.get("monday")})
        return _json({"plan": plan})

    async def weekplan_hold(request: web.Request) -> web.Response:
        body = await _body(request)
        try:
            plan = await basil.weekplan.answer_hold(request.match_info["hid"], bool(body.get("yes")), source="hud")
        except KeyError as exc:
            return _error(str(exc).strip("'"), 404)
        except PermissionError as exc:
            return _error(str(exc), 403)
        await basil.bus.publish("weekplan.changed", {"monday": plan.get("monday")})
        return _json({"plan": plan})

    def crm_board() -> web.Response:
        return _json(basil.clientcheckins.decorate(basil.crm.board()))

    async def crm_get(request: web.Request) -> web.Response:
        return crm_board()

    async def crm_add(request: web.Request) -> web.Response:
        body = await _body(request)
        try:
            basil.crm.add(str(body.get("name") or ""), str(body.get("stage") or "lead"), str(body.get("goal") or ""),
                          str(body.get("note") or ""))
        except ValueError as exc:
            return _error(str(exc))
        await basil.bus.publish("freshstart.crm", {})
        return crm_board()

    async def crm_update(request: web.Request) -> web.Response:
        body = await _body(request)
        note = body.get("note")
        if note and basil.clientcheckins.keep_form(int(request.match_info["cid"]), str(note)):
            note = None  # kept as their form link, not as a note or a touch
        try:
            basil.crm.update(int(request.match_info["cid"]), stage=body.get("stage"), goal=body.get("goal"),
                             note=note, next_touch=body.get("next_touch"),
                             next_what=body.get("next_what"), touched=bool(body.get("touched")),
                             start_date=body.get("start_date"))
        except KeyError:
            return _error("no such client", 404)
        except ValueError as exc:
            return _error(str(exc))
        await basil.bus.publish("freshstart.crm", {})
        return crm_board()

    async def crm_remove(request: web.Request) -> web.Response:
        if not basil.crm.remove(int(request.match_info["cid"])):
            return _error("no such client", 404)
        await basil.bus.publish("freshstart.crm", {})
        return crm_board()

    async def client_report_get(request: web.Request) -> web.Response:
        """A coaching client's month from the gym log, for the preview the user saves as a PDF."""
        if (off := switched_off(request)) is not None:
            return off
        try:
            return _json(basil.clientreports.month(int(request.match_info["cid"]), request.query.get("month", "")))
        except KeyError:
            return _error("no such client", 404)
        except ValueError as exc:
            return _error(str(exc))

    async def client_report_words(request: web.Request) -> web.Response:
        if (off := switched_off(request)) is not None:
            return off
        body = await _body(request)
        try:
            return _json(basil.clientreports.set_words(
                int(request.match_info["cid"]), str(body.get("month") or ""), str(body.get("words") or "")))
        except KeyError:
            return _error("no such client", 404)
        except ValueError as exc:
            return _error(str(exc))

    async def vahub_get(request: web.Request) -> web.Response:
        return _json(await basil.vahub.hub())

    async def vahub_add(request: web.Request) -> web.Response:
        body = await _body(request)
        try:
            basil.vahub.add(str(body.get("kind") or ""), str(body.get("title") or ""), str(body.get("date") or ""),
                            str(body.get("note") or ""), file=str(body.get("file") or "").strip())
        except ValueError as exc:
            return _error(str(exc))
        await basil.bus.publish("freshstart.vahub", {})
        return _json(await basil.vahub.hub())

    async def vahub_update(request: web.Request) -> web.Response:
        body = await _body(request)
        try:
            basil.vahub.update(int(request.match_info["vid"]), status=body.get("status"), note=body.get("note"),
                               on_date=body.get("date"))
        except KeyError:
            return _error("no such VA entry", 404)
        except ValueError as exc:
            return _error(str(exc))
        await basil.bus.publish("freshstart.vahub", {})
        return _json(await basil.vahub.hub())

    async def vahub_remove(request: web.Request) -> web.Response:
        if not basil.vahub.remove(int(request.match_info["vid"])):
            return _error("no such VA entry", 404)
        await basil.bus.publish("freshstart.vahub", {})
        return _json(await basil.vahub.hub())

    async def coursework_get(request: web.Request) -> web.Response:
        plan = await basil.coursework.plan()
        if basil.coursework.quiet:  # The user asked for a break from school talk: the Today card stays hidden
            plan = {**plan, "quiet": True}
        return _json(plan)

    async def coursework_mark(request: web.Request) -> web.Response:
        body = await _body(request)
        uid = str(body.get("uid") or "")
        if not uid:
            return _error("which assignment?")
        basil.coursework.mark(uid, bool(body.get("done", True)))
        return _json(await basil.coursework.plan())

    async def utilities_get(request: web.Request) -> web.Response:
        return _json(basil.utilities.runway())

    async def utilities_scan(request: web.Request) -> web.Response:
        out = await basil.utilities.scan()
        return _json({**out, **basil.utilities.runway()})

    async def maintenance_get(request: web.Request) -> web.Response:
        return _json({"jobs": basil.maintenance.jobs()})

    async def maintenance_set(request: web.Request) -> web.Response:
        body = await _body(request)
        key = request.match_info["key"]
        try:
            if body.get("every_days") and not body.get("done"):
                return _json(basil.maintenance.set_interval(key, int(body["every_days"])))
            return _json(basil.maintenance.log_done(key, str(body.get("date") or "")))
        except KeyError:
            raise web.HTTPNotFound() from None
        except (ValueError, TypeError) as exc:
            return _error(str(exc), 400)

    async def house_facts_get(request: web.Request) -> web.Response:
        return _json(basil.house_facts.list())

    async def house_manual_get(request: web.Request) -> web.Response:
        return _json(basil.house_manual.by_room())

    async def house_manual_add(request: web.Request) -> web.Response:
        body = await _body(request)
        try:
            if body.get("sentence"):
                out = basil.house_manual.save_sentence(str(body["sentence"]))
                if out is None:
                    return _error("say it like \"the furnace filter is 16x25x1\" or \"the shutoff is in the basement\"")
                return _json({**basil.house_manual.by_room(), "said": out["text"]})
            basil.house_manual.save(str(body.get("thing") or ""), room=str(body.get("room") or ""),
                                    place=str(body.get("place") or ""), size=str(body.get("size") or ""),
                                    part=str(body.get("part") or ""), note=str(body.get("note") or ""),
                                    changed=str(body.get("changed") or ""))
        except ValueError as exc:
            return _error(str(exc))
        return _json(basil.house_manual.by_room())

    async def house_manual_delete(request: web.Request) -> web.Response:
        if not basil.house_manual.delete(request.match_info["id"]):
            return _error("not in the manual", 404)
        return _json(basil.house_manual.by_room())

    async def opmanual_get(request: web.Request) -> web.Response:
        return _json(basil.opmanual.page())

    async def opmanual_add(request: web.Request) -> web.Response:
        body = await _body(request)
        try:
            basil.opmanual.add(str(body.get("section") or ""), str(body.get("text") or ""))
        except ValueError as exc:
            return _error(str(exc))
        return _json(basil.opmanual.page())

    async def opmanual_delete(request: web.Request) -> web.Response:
        if basil.opmanual.remove(request.match_info["id"]) is None:
            return _error("not in the manual", 404)
        return _json(basil.opmanual.page())

    async def house_fact_set(request: web.Request) -> web.Response:
        body = await _body(request)
        try:
            out = basil.house_facts.set(request.match_info["key"], str(body.get("value") or ""))
        except KeyError:
            return _error("no such fact", 404)
        except ValueError as exc:
            return _error(str(exc))
        return _json(out)

    async def thermostat_photo(request: web.Request) -> web.Response:
        data = await request.read()
        if not data:
            return _error("send the photo as the request body")
        save = request.query.get("save", "1") not in ("0", "false", "no")
        try:
            return _json(await basil.thermostat.check(data, save=save))
        except ValueError as exc:
            return _error(str(exc))

    r.add_post("/api/house/thermostat-photo", thermostat_photo)

    # routes of features that only the private build has (nothing is added in the public export)
    extra("server.routes", lambda router, app_, off: None)(r, basil, switched_off)


    async def walkthrough_get(request: web.Request) -> web.Response:
        """Home → Move-in walkthrough (cos/walkthrough.py)."""
        return _json(basil.walkthrough.view())

    async def walkthrough_photo(request: web.Request) -> web.Response:
        """The user's photo of a label or meter → what was read. Nothing is filed until he saves it."""
        data = await request.read()
        if not data:
            return _error("send the photo as the request body")
        try:
            return _json(await basil.walkthrough.read(data))
        except ValueError as exc:
            return _error(str(exc))

    async def walkthrough_save(request: web.Request) -> web.Response:
        body = await _body(request)
        walk = basil.walkthrough
        try:
            if body.get("kind") == "meter":
                out = walk.save_reading(str(body.get("meter") or ""), body.get("reading"), str(body.get("unit") or ""))
            elif body.get("kind") == "bill":
                return _json(walk.check_bill(str(body.get("meter") or ""), body.get("start")))
            else:
                out = walk.save_label(body)
        except ValueError as exc:
            return _error(str(exc))
        return _json(out)

    async def walkthrough_delete(request: web.Request) -> web.Response:
        if not basil.walkthrough.remove_reading(request.match_info["id"]):
            return _error("no such reading", 404)
        return _json(basil.walkthrough.view())

    r.add_get("/api/house/walkthrough", walkthrough_get)
    r.add_post("/api/house/walkthrough/photo", walkthrough_photo)
    r.add_post("/api/house/walkthrough/save", walkthrough_save)
    r.add_delete("/api/house/walkthrough/meter/{id}", walkthrough_delete)

    async def waiting_get(request: web.Request) -> web.Response:
        """Tasks → Waiting on others (cos/waiting.py)."""
        return _json(basil.waiting.view())

    async def waiting_add(request: web.Request) -> web.Response:
        body = await _body(request)
        fields = {k: body.get(k) or "" for k in ("what", "who", "unblocks", "by", "match")}
        if not all(isinstance(v, str) for v in fields.values()):
            return _error("send text")
        try:
            basil.waiting.add(**fields)
        except ValueError as exc:
            return _error(str(exc))
        return _json(basil.waiting.view())

    async def waiting_mark(request: web.Request) -> web.Response:
        body = await _body(request)
        try:
            basil.waiting.mark(request.match_info["wid"], str(body.get("status") or ""))
        except ValueError as exc:
            return _error(str(exc))
        return _json(basil.waiting.view())

    r.add_get("/api/waiting", waiting_get)
    r.add_post("/api/waiting", waiting_add)
    r.add_post("/api/waiting/{wid}", waiting_mark)

    async def scans_post(request: web.Request) -> web.Response:
        """Scan with the tablet: a photo or PDF as the body → read once, filed, its due date and total pulled out."""
        data = await request.read()
        if not data:
            return _error("send the photo as the request body")
        try:
            return _json(await basil.scans.scan(data))
        except ValueError as exc:
            return _error(str(exc))

    async def scans_get(request: web.Request) -> web.Response:
        return _json({"scans": basil.scans.store.list()[:50]})

    async def scans_keydate(request: web.Request) -> web.Response:
        """The user tapped "Add to key dates" on a scan: its labeled due date joins the countdown."""
        try:
            name, day = request.match_info["name"], str((await _body(request)).get("date") or "")
            return _json({"saved": basil.scans.add_date(name, day) if day else basil.scans.add_due(name)})
        except KeyError:
            return _error("no such scan", 404)
        except ValueError as exc:
            return _error(str(exc))

    r.add_post("/api/scans", scans_post)
    r.add_get("/api/scans", scans_get)
    r.add_post("/api/scans/{name}/keydate", scans_keydate)

    async def documents_get(request: web.Request) -> web.Response:
        """Home → Documents: the vault's files, and with ``q`` the passages that answer it (word matching, free)."""
        from .tools.documents import listing, search

        out = await asyncio.to_thread(listing, basil.workspace, basil.db)
        q = request.query.get("q", "").strip()[:200]
        if q:
            out["matches"] = (await asyncio.to_thread(search, basil.workspace, q, db=basil.db))["matches"]
        return _json(out)

    async def documents_read(request: web.Request) -> web.Response:
        """The user tapped Read, with the page count and cost on the button: Claude reads those scanned pages."""
        try:
            name = str((await request.json())["file"])
        except (ValueError, KeyError, TypeError):
            return _error('send {"file": name}')
        try:
            return _json(await basil.vault_reader.read(name))
        except KeyError:
            return _error("no such file in the vault", 404)
        except ValueError as exc:
            return _error(str(exc))

    r.add_get("/api/documents", documents_get)
    r.add_post("/api/documents/read", documents_read)

    async def gate_proof(request: web.Request) -> web.Response:
        """Re-run the dry-run proof that every mapped lock and the garage waits for the user's yes."""
        from .gateproof import summary

        results = await basil.run_gate_proof()
        return _json({"results": results, **summary(results)})

    r.add_get("/api/house/gate-proof", gate_proof)

    async def changed_get(request: web.Request) -> web.Response:
        """What changed since yesterday: one line for Today from the last 24 h of real data."""
        from .cos.changed import since_yesterday

        return _json(since_yesterday(basil.db, time.time(), basil.clock.now().date()))

    r.add_get("/api/today/changed", changed_get)
    r.add_get("/api/house/facts", house_facts_get)
    r.add_get("/api/house/manual", house_manual_get)
    r.add_post("/api/house/manual", house_manual_add)
    r.add_delete("/api/house/manual/{id}", house_manual_delete)
    r.add_get("/api/opmanual", opmanual_get)
    r.add_post("/api/opmanual", opmanual_add)
    r.add_delete("/api/opmanual/{id}", opmanual_delete)
    r.add_get("/api/house/maintenance", maintenance_get)
    r.add_post("/api/house/maintenance/{key}", maintenance_set)
    r.add_post("/api/house/facts/{key}", house_fact_set)
    r.add_get("/api/movein/utilities", utilities_get)
    r.add_post("/api/movein/utilities/scan", utilities_scan)
    r.add_get("/api/missions", missions_get)
    r.add_post("/api/missions", missions_add)
    r.add_post("/api/missions/{mid}", missions_edit)
    r.add_get("/api/missions/{mid}/journal", mission_journal_get)
    r.add_get("/api/missions/{mid}/replay", mission_replay_get)
    r.add_get("/api/quarterly", quarterly_get)
    r.add_post("/api/governor", governor_set)
    r.add_get("/api/warcouncil", warcouncil_get)
    r.add_post("/api/warcouncil", warcouncil_hold)
    r.add_post("/api/warcouncil/blocks/{bid}", warcouncil_block)
    r.add_post("/api/reveal/demo/{item}", reveal_demo)
    r.add_get("/api/onething", onething_get)
    r.add_get("/api/doingnow", doingnow_get)
    r.add_get("/api/moonshot", moonshot_get)
    r.add_post("/api/moonshot", moonshot_post)
    r.add_post("/api/moonshot/{did}/accept", moonshot_accept)
    r.add_post("/api/moonshot/{did}/discard", moonshot_discard)
    r.add_get("/api/autonomy/ladder", ladder_get)
    r.add_get("/api/autonomy/review", ladder_review)
    r.add_post("/api/autonomy/ladder", ladder_post)
    r.add_get("/api/programradar", programradar_get)
    r.add_post("/api/onething/start", onething_start)
    r.add_get("/api/localeval", localeval_get)
    r.add_post("/api/localeval", localeval_run)
    r.add_get("/api/weekplan", weekplan_get)
    r.add_post("/api/weekplan", weekplan_make)
    r.add_post("/api/weekplan/holds/{hid}", weekplan_hold)
    r.add_get("/api/crm", crm_get)
    r.add_post("/api/crm", crm_add)
    r.add_post("/api/crm/{cid:\\d+}", crm_update)
    r.add_post("/api/crm/{cid:\\d+}/remove", crm_remove)
    r.add_get("/api/client-report/{cid:\\d+}", client_report_get)
    r.add_post("/api/client-report/{cid:\\d+}", client_report_words)
    r.add_get("/api/va", vahub_get)
    r.add_post("/api/va", vahub_add)
    r.add_post("/api/va/{vid:\\d+}", vahub_update)
    r.add_post("/api/va/{vid:\\d+}/remove", vahub_remove)
    r.add_get("/api/coursework", coursework_get)
    r.add_post("/api/coursework/mark", coursework_mark)
    r.add_get("/api/focus", focus_get)
    r.add_post("/api/focus", focus_start)
    r.add_post("/api/focus/stop", focus_stop)
    r.add_post("/api/focus/park", focus_park)
    r.add_get("/api/fits", fits_get)
    r.add_get("/api/week/capacity", week_capacity)
    r.add_get("/api/pins", pins_get)
    r.add_get("/api/badge", badge_get)
    r.add_get("/api/client/prep", client_prep)
    r.add_get("/api/meeting/prep", meeting_prep)
    r.add_get("/api/dossier", dossier_get)
    r.add_get("/api/lifegraph", lifegraph_get)
    r.add_get("/api/glossary", glossary_get)
    r.add_post("/api/glossary", glossary_set)
    r.add_delete("/api/glossary/{term}", glossary_delete)
    r.add_get("/api/focus/window", focus_window)
    r.add_get("/api/leaveby", leave_by)
    r.add_get("/api/watches", watches_get)
    r.add_get("/api/protocols/mine", my_protocols_get)
    r.add_post("/api/protocols/mine/{name}/remove", my_protocols_remove)
    r.add_post("/api/protocols/mine/{name}/run", my_protocols_run)
    r.add_post("/api/watches/{wid}/remove", watches_remove)
    r.add_post("/api/focus/window", focus_window_schedule)
    r.add_get("/api/feature-of-the-day", feature_day)
    r.add_get("/api/roadmap/nights", roadmap_nights)
    r.add_get("/api/roadmap/evolution", roadmap_evolution)
    r.add_get("/api/leading", leading_get)
    r.add_post("/api/leading/log", leading_log)
    r.add_get("/api/capabilities", capabilities_get)
    r.add_post("/api/errors/client", errors_client)
    r.add_get("/api/pc", pc_get)
    r.add_post("/api/voice/speed", voice_speed_set)

    async def voice_latency_get(request: web.Request) -> web.Response:
        """Where voice turns spend their time: median hearing, thinking and talking, and the slowest step."""
        return _json(basil.voice_latency.summary())

    r.add_get("/api/voice/latency", voice_latency_get)
    r.add_post("/api/pc", pc_set)
    r.add_get("/api/autostart", autostart_get)
    r.add_post("/api/autostart", autostart_set)
    r.add_get("/api/staff", staff_get)
    r.add_get("/api/staff/spice", staff_spice)
    r.add_get("/api/kpis", kpis_get)
    r.add_get("/api/backup-brain", backup_brain_get)
    r.add_get("/api/brain", brain_get)
    r.add_post("/api/brain", brain_set)
    r.add_post("/api/brain/try", brain_try)
    r.add_post("/api/backup-brain/try", backup_brain_try)
    r.add_post("/api/kpis/target", kpis_target)
    r.add_post("/api/staff/{name}/assign", staff_assign)
    r.add_post("/api/staff/{name}/let-go", staff_let_go)
    r.add_post("/api/staff/work/{id}/respond", staff_respond)
    r.add_post("/api/staff/work/{id}/task", staff_to_task)
    r.add_post("/api/staff/work/{id}/hold", staff_to_hold)
    r.add_post("/api/feature-of-the-day/dismiss", feature_day_dismiss)
    r.add_post("/api/pins", pins_add)
    r.add_post("/api/pins/{pid}/remove", pins_remove)

    async def trip_legs_get(request: web.Request) -> web.Response:
        """Flight legs from 12 h ago to 36 h ahead, placed on the map, for the travel card's flight arc."""
        from datetime import timedelta

        from .integrations.airports import trip_legs
        from .integrations.google import dedupe_events

        provider = getattr(basil.google, "name", None)
        if basil.google is None:
            return _json({"provider": None, "demo": False, "legs": []})
        now = basil.clock.now()
        try:
            events = dedupe_events(await basil.google.events(now - timedelta(hours=12), now + timedelta(hours=36)))
        except Exception as exc:  # noqa: BLE001
            return _json({"provider": provider, "demo": provider == "fixture", "legs": [],
                          "error": f"{type(exc).__name__}: {exc}"[:200]})
        return _json({"provider": provider, "demo": provider == "fixture", "legs": trip_legs(events)})

    r.add_get("/api/trip/legs", trip_legs_get)

    async def systems_get(request: web.Request) -> web.Response:
        """The boot splash's real systems check (local state only, no network)."""
        from .systems import systems_check

        items = systems_check(basil)
        return _json({"items": items, "ok": sum(1 for i in items if i["ok"]), "total": len(items)})

    r.add_get("/api/systems", systems_get)

    async def soundmap_get(request: web.Request) -> web.Response:
        """Every speaker and mic with its room, link, delay and job (reads only)."""
        from .soundmap import sound_map

        return _json({"devices": sound_map(basil.surround, basil.stations.status(), basil.voice.music_near)})

    r.add_get("/api/soundmap", soundmap_get)

    async def bluetooth_get(request: web.Request) -> web.Response:
        """The PC's Bluetooth: the radio, paired devices, what's connected, batteries ("?fresh=1" scans now)."""
        bt = getattr(basil, "bluetooth", None)
        if bt is None:
            return _json({"available": False, "devices": [], "radio": "none"})
        if request.query.get("fresh") == "1" or bt.scanned_at is None:
            await bt.scan()
        return _json(bt.status())

    async def bluetooth_radio(request: web.Request) -> web.Response:
        """Switch the PC's Bluetooth radio: The user's own tap on the HUD (a person source)."""
        bt = getattr(basil, "bluetooth", None)
        if bt is None:
            return _json({"ok": False, "reason": "Bluetooth isn't set up"}, status=404)
        body = await _body(request)
        return _json(await bt.set_radio(bool(body.get("on")), "hud"))

    r.add_get("/api/bluetooth", bluetooth_get)
    r.add_post("/api/bluetooth/radio", bluetooth_radio)

    # ---- Spotify (basil/integrations/spotify.py): The user's music, signed in once with PKCE
    from .integrations.spotify import CALLBACK_PATH
    from .music import MusicError

    async def _spotify_redirects(request: web.Request) -> list[str]:
        """The redirect URIs the user registers on his Spotify app: this PC's, and the Tailscale one his phone uses (from
        the request when it came over Tailscale, else from `tailscale status`). The one for this request comes last."""
        port = getattr(basil.settings, "port", 8765)
        local = f"http://127.0.0.1:{port}{CALLBACK_PATH}"
        host = _host_name(request.headers.get("Host", ""))
        if host.endswith(".ts.net"):
            return [local, f"https://{host}{CALLBACK_PATH}"]
        try:
            from .phone import tailscale_status

            ts = await tailscale_status(port)
            if ts.get("https_url") and ts.get("serving"):
                return [f"{ts['https_url']}{CALLBACK_PATH}", local]
        except Exception:  # noqa: BLE001 - no Tailscale: this PC's address is enough
            log.debug("tailscale status for the Spotify redirect failed", exc_info=True)
        return [local]

    async def spotify_get(request: web.Request) -> web.Response:
        sp = getattr(basil, "spotify", None)
        if sp is None:
            return _json({"configured": False, "connected": False})
        redirects = await _spotify_redirects(request) if not sp.connected else []
        return _json({**(await sp.status()), "redirects": redirects})

    async def spotify_now(request: web.Request) -> web.Response:
        """Today's now-playing tile and the wall: what's playing and where, one cached look (no device list)."""
        sp = getattr(basil, "spotify", None)
        return _json(await sp.now() if sp is not None else {"connected": False, "now": None})

    async def spotify_setup(request: web.Request) -> web.Response:
        try:
            body = await _body(request)
            cid = basil.spotify.set_client_id(str(body.get("client_id") or ""))
        except (ValueError, json.JSONDecodeError):
            return _error("send {client_id}", 400)
        except MusicError as exc:
            return _error(str(exc), 400)
        return _json({"ok": True, "client_id_end": cid[-4:]})

    async def spotify_login(request: web.Request) -> web.Response:
        """The Spotify sign-in link for the user's own tap; the callback comes back to whichever address he's on."""
        redirects = await _spotify_redirects(request)
        try:
            return _json({"url": basil.spotify.login_url(redirects[-1])})
        except MusicError as exc:
            return _error(str(exc), 400)

    async def spotify_callback(request: web.Request) -> web.Response:
        """Door D9 (SECURITY.md): Spotify's sign-in page sends the user's browser back here. Only a state Basil made for
        his own Connect tap counts (single use, 10 minutes); the code is exchanged with the PKCE verifier only Basil
        holds. Nothing else is reachable through it."""
        if request.query.get("error"):
            msg = "Spotify sign-in was cancelled." if request.query.get("error") == "access_denied" else "Spotify sign-in failed."
            ok = False
        else:
            try:
                account = await basil.spotify.finish_login(request.query.get("code", ""), request.query.get("state", ""))
                msg = f"Spotify is connected{(' as ' + account['name']) if account.get('name') else ''}. You can close this tab."
                ok = True
            except MusicError as exc:
                msg, ok = str(exc), False
            except Exception:  # noqa: BLE001
                log.exception("spotify sign-in failed")
                msg, ok = "Spotify sign-in failed; try Connect again.", False
        import html

        page = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
                f"<title>{NAME} · Spotify</title><body style='margin:0;display:grid;place-items:center;height:100vh;"
                "background:#060607;color:#eceef0;font:16px system-ui,sans-serif;text-align:center'><div>"
                f"<p style='font-size:22px;font-weight:600;color:{'#86d6b0' if ok else '#e8bd6a'}'>{html.escape(msg)}</p>"
                "<p><a href='/?tab=Connections' style='color:#9ba1a8'>Back to Basil</a></p></div></body>")
        return web.Response(text=said(page), content_type="text/html", status=200 if ok else 400)

    async def spotify_control(request: web.Request) -> web.Response:
        """The Music card's buttons: the user's own taps."""
        body = await _body(request)
        action = str(body.get("action") or "")
        sp = basil.spotify
        try:
            if action == "play":
                said = await sp.play(str(body.get("query") or ""), str(body.get("device") or ""))
            elif action == "transfer":
                said = await sp.transfer(str(body.get("device") or ""))
            else:
                said = await sp.control(action, body.get("volume"))
        except MusicError as exc:
            msg = str(exc)
            return _json({"ok": False, "said": "Spotify isn't open on any device. Open it on your phone once."
                          if msg == "NO_ACTIVE_DEVICE" else msg})
        return _json({"ok": True, "said": said})

    async def spotify_disconnect(request: web.Request) -> web.Response:
        basil.spotify.disconnect()
        return _json({"ok": True})

    r.add_get("/api/spotify", spotify_get)
    r.add_get("/api/spotify/now", spotify_now)
    r.add_post("/api/spotify/setup", spotify_setup)
    r.add_post("/api/spotify/login", spotify_login)
    r.add_post("/api/spotify/control", spotify_control)
    r.add_post("/api/spotify/disconnect", spotify_disconnect)
    r.add_get(CALLBACK_PATH, spotify_callback)

    async def driving_get(request: web.Request) -> web.Response:
        d = getattr(basil, "driving", None)
        return _json(d.status() if d is not None else {"active": False, "since": None})

    async def driving_set(request: web.Request) -> web.Response:
        """The HUD's driving chip: the user's own tap."""
        body = await _body(request)
        return _json(await basil.driving.set(bool(body.get("on")), "hud"))

    async def discreet_get(request: web.Request) -> web.Response:
        return _json({"active": basil.discreet.active})

    async def discreet_set(request: web.Request) -> web.Response:
        """The HUD's discreet chip: the user's own tap."""
        on = (await _body(request)).get("on")
        if not isinstance(on, bool):
            return _error("on must be true or false")
        return _json(await basil.discreet.set(on, "hud"))

    r.add_get("/api/discreet", discreet_get)
    r.add_post("/api/discreet", discreet_set)
    r.add_get("/api/driving", driving_get)
    r.add_post("/api/driving", driving_set)

    async def servicemap_get(request: web.Request) -> web.Response:
        """Systems' live service map: each service green/amber/red with its last success (local state only)."""
        from .servicemap import service_map

        from .unchecked import not_checked

        now = time.time()
        nodes = service_map(basil, basil.beats, now)
        return _json({"now": now, "nodes": nodes, "not_checked": not_checked(nodes, now),
                      "counts": {s: sum(1 for n in nodes if n["status"] == s) for s in ("green", "amber", "red")}})

    r.add_get("/api/servicemap", servicemap_get)

    async def trends_get(request: web.Request) -> web.Response:
        """Seven days of sleep, steps, spend and actionable mail, for the HUD's sparklines."""
        from .trends import suggest_cap, trends

        out = trends(basil.db, basil.usage, basil.clock.now().date())
        out["spend_cap"] = suggest_cap(out["spend"], basil.settings.daily_budget_usd)
        return _json(out)

    r.add_get("/api/trends", trends_get)

    async def decisions_get(request: web.Request) -> web.Response:
        q = request.query.get("q", "").strip()
        return _json({"decisions": basil.decisions.search(q) if q else basil.decisions.recent(5)})

    async def decisions_delete(request: web.Request) -> web.Response:
        if not basil.decisions.delete(int(request.match_info["id"])):
            return _error("no decision with that id", 404)
        return _json({"deleted": True})

    r.add_get("/api/decisions", decisions_get)
    r.add_delete("/api/decisions/{id}", decisions_delete)

    # gate audit trail: read-only view of every unlock/open request and what happened to it
    async def gate_log_get(request: web.Request) -> web.Response:
        try:
            days = int(request.query.get("days", "30"))
        except ValueError:
            days = 30
        return _json({"events": basil.gatelog.recent(days), "summary": basil.gatelog.summary(days), "days": days})

    r.add_get("/api/security/gate-log", gate_log_get)

    # gym glance: the lift log behind "current exercise and last session's numbers"
    async def lifts_get(request: web.Request) -> web.Response:
        return _json(basil.lifts.glance())

    async def lifts_add(request: web.Request) -> web.Response:
        data = await _body(request)
        try:
            if data.get("text"):  # shorthand typed in one field: "bench 3x8 at 185"
                from .cos.lifts import parse_sets

                parsed = parse_sets(str(data["text"]))
                if parsed is None:
                    return _error("try it like 'bench 3x8 at 185' or 'squat 225 for 5'", 400)
                saved = basil.lifts.add_many(parsed["exercise"], parsed["sets"], parsed["reps"], parsed["weight"])[-1]
            else:
                saved = basil.lifts.add(str(data.get("exercise", "")), int(data.get("reps", 0) or 0),
                                        float(data.get("weight", 0) or 0))
        except (ValueError, TypeError) as e:
            return _error(str(e) or "bad set", 400)
        await basil.bus.publish("gym.set", {"exercise": saved["exercise"]})
        return _json({"saved": saved, "glance": basil.lifts.glance()}, 201)

    async def lifts_undo(request: web.Request) -> web.Response:
        gone = basil.lifts.undo_last()
        if not gone:
            return _error("no set logged today", 404)
        await basil.bus.publish("gym.set", {"undone": gone["id"]})
        return _json({"undone": gone, "glance": basil.lifts.glance()})

    r.add_get("/api/gym/lifts", lifts_get)
    r.add_post("/api/gym/lifts", lifts_add)
    r.add_delete("/api/gym/lifts/last", lifts_undo)

    async def learned_get(request: web.Request) -> web.Response:
        from .memory.learned_today import learned_today

        return _json(learned_today(basil.db, basil.clock.now()))

    async def learned_undo(request: web.Request) -> web.Response:
        from .memory.learned_today import undo

        try:
            memory_id = int(request.match_info["id"])
        except ValueError:
            return _error("bad id")
        if not undo(basil.db, basil.memory, memory_id, basil.clock.now()):
            return _error("only today's memories can be undone here", 404)
        await basil.bus.publish("memory.forgotten", {"id": memory_id, "via": "learned_today"})
        return _json({"undone": True})

    async def two_minute_get(request: web.Request) -> web.Response:
        return _json({"active": basil.two_minute.active(), "suggestion": basil.two_minute.suggestion(),
                      "stats": basil.two_minute.stats()})

    async def two_minute_start(request: web.Request) -> web.Response:
        body = await _body(request)
        try:
            return _json(await basil.two_minute.start(str(body.get("key") or "")))
        except KeyError as exc:
            return _error(str(exc).strip("'\""), 404)
        except LookupError as exc:
            return _error(str(exc), 409)

    async def two_minute_finish(request: web.Request) -> web.Response:
        body = await _body(request)
        try:
            return _json(await basil.two_minute.finish(str(body.get("outcome") or "")))
        except ValueError as exc:
            return _error(str(exc))
        except LookupError as exc:
            return _error(str(exc), 409)

    r.add_get("/api/two-minute", two_minute_get)
    r.add_post("/api/two-minute", two_minute_start)
    r.add_post("/api/two-minute/finish", two_minute_finish)
    r.add_get("/api/learned-today", learned_get)
    r.add_delete("/api/learned-today/{id}", learned_undo)

    async def lessons_get(request: web.Request) -> web.Response:
        """What corrections taught, newest first."""
        return _json({"items": [{k: i[k] for k in ("id", "text", "uses", "at", "heard", "correction")}
                                for i in basil.corrections.lessons()]})

    async def lessons_forget(request: web.Request) -> web.Response:
        try:
            gone = basil.corrections.forget(int(request.match_info["id"]))
        except ValueError:
            return _error("bad id")
        if gone is None:
            return _error("no such lesson", 404)
        await basil.bus.publish("lessons.changed", {})
        return _json({"forgotten": True})

    r.add_get("/api/lessons-learned", lessons_get)
    r.add_delete("/api/lessons-learned/{id}", lessons_forget)

    # ------------------------------------------------------------------ room modes (NFC tags)
    async def rooms_list(request: web.Request) -> web.Response:
        from .rooms import room_list

        rooms = room_list(basil.settings.public_base_url or "")
        return _json({"rooms": [r for r in rooms if not (basil.generic and r["key"] == "gym")]})

    async def room_get(request: web.Request) -> web.Response:
        from .rooms import room_state

        room = request.match_info["room"]
        if basil.generic and request.match_info["room"] == "gym":
            raise web.HTTPNotFound()
        state = room_state(room, basil.reminders, basil.clock, getattr(basil, "gym", None),
                           basil.settings.public_base_url or "")
        if room == "kitchen":
            state["shopping"] = basil.shopping.items()
        return _json(state)

    async def shopping_list(request: web.Request) -> web.Response:
        return _json({"shopping": basil.shopping.items(), "lists": basil.named_lists.all()})

    async def shopping_remove(request: web.Request) -> web.Response:
        body = await _body(request)
        item, name = str(body.get("item", "")).strip(), str(body.get("list") or "")
        if item and not name:
            await basil.shopping.change(basil.shopping.remove, [item])
        elif item and name in basil.named_lists.all():
            await basil.named_lists.remove(name, [item])
        return _json({"shopping": basil.shopping.items(), "lists": basil.named_lists.all()})


    async def room_timer(request: web.Request) -> web.Response:
        from .rooms import start_tile_timer

        data = await _body(request)
        timer = start_tile_timer(request.match_info["room"], str(data.get("tile", "")), basil.reminders, basil.clock)
        await basil.bus.publish("room.timer", {"room": request.match_info["room"], "timer": timer})
        return _json(timer, 201)

    r.add_get("/api/rooms", rooms_list)
    r.add_get("/api/rooms/{room}", room_get)
    r.add_post("/api/rooms/{room}/timer", room_timer)
    r.add_get("/api/shopping", shopping_list)
    r.add_post("/api/shopping/remove", shopping_remove)

    # ------------------------------------------------------------------ chains (license)
    async def chains_get(request: web.Request) -> web.Response:
        return _json({"chains": basil.chains.view()})

    async def chain_mark(request: web.Request) -> web.Response:
        data = await _body(request)
        return _json(await basil.chains.mark(request.match_info["chain"], request.match_info["step"],
                                             bool(data.get("done", True))))

    r.add_get("/api/chains", chains_get)
    r.add_post("/api/chains/{chain}/{step}", chain_mark)

    # ------------------------------------------------------------------ self-maintenance
    async def selfcheck_get(request: web.Request) -> web.Response:
        from .startupcheck import last_startup_check

        return _json({"report": basil.selfcheck.last(), "startup": last_startup_check(basil.db)})

    async def startupcheck_run(request: web.Request) -> web.Response:
        """Re-try Google, Garmin, the voice, Whisper, push and the weather now (what boot does on its own)."""
        from .startupcheck import run_startup_check

        return _json({"startup": await run_startup_check(basil)})

    async def selfcheck_run(request: web.Request) -> web.Response:
        return _json({"report": await asyncio.to_thread(basil.selfcheck.run)})

    async def local_brain_get(request: web.Request) -> web.Response:
        return _json(basil.local_brain.status())

    async def security_get(request: web.Request) -> web.Response:
        """Garlic's last security sweep: every check, the findings, what's new and what got fixed."""
        return _json(basil.securitywatch.status())

    async def security_sweep(request: web.Request) -> web.Response:
        body = await _body(request)
        return _json(await basil.securitywatch.sweep(deps=True if body.get("deps") else None, force=True))

    async def outbound_get(request: web.Request) -> web.Response:
        """The outbound map: every host Basil's code has contacted, outside ones first (hosts only)."""
        omap = getattr(basil, "outbound", None)
        return _json(omap.snapshot() if omap is not None else {"hosts": [], "summary": "The outbound map isn't running."})

    async def privacy_get(request: web.Request) -> web.Response:
        return _json(await basil.privacy.report())

    async def privacy_forget(request: web.Request) -> web.Response:
        data = await _body(request)
        what = str(data.get("what", ""))
        if data.get("confirm") != what:
            return _error("confirm by sending the same name twice")
        try:
            return _json({"forgot": basil.privacy.forget(what), "what": what})
        except ValueError as exc:
            return _error(str(exc))

    r.add_get("/api/privacy", privacy_get)
    r.add_post("/api/privacy/forget", privacy_forget)
    r.add_get("/api/security", security_get)
    r.add_post("/api/security/sweep", security_sweep)
    r.add_get("/api/outbound", outbound_get)
    r.add_get("/api/brain/local", local_brain_get)
    r.add_get("/api/selfcheck", selfcheck_get)
    r.add_post("/api/selfcheck/run", selfcheck_run)
    r.add_post("/api/startupcheck/run", startupcheck_run)

    # ------------------------------------------------------------------ your people
    async def people_get(request: web.Request) -> web.Response:
        people = basil.people.list()
        radar = getattr(basil, "giftradar", None)
        if radar is not None:
            try:  # each upcoming birthday's order-by date, for the chip on Us
                timing = radar.by_person()
                people = [{**p, "gift_timing": timing.get(p["id"])} for p in people]
            except Exception:  # noqa: BLE001
                log.debug("gift timing unavailable", exc_info=True)
        return _json({"people": people, "attention": basil.people.attention()})

    async def people_upsert(request: web.Request) -> web.Response:
        data = await _body(request)
        touch = data.get("touch_days")
        return _json(basil.people.upsert(str(data.get("name", "")), data.get("relation"), data.get("birthday"),
                                         data.get("notes"), int(touch) if touch not in (None, "") else None))

    async def people_note(request: web.Request) -> web.Response:
        data = await _body(request)
        return _json(basil.people.add_note(int(request.match_info["id"]), str(data.get("kind", "note")),
                                           str(data.get("text", "")), str(data.get("day", ""))), 201)

    async def people_note_change(request: web.Request) -> web.Response:
        nid = int(request.match_info["nid"])
        ok = basil.people.delete_note(nid) if request.method == "DELETE" else basil.people.gift_given(nid)
        return _json({"ok": ok}) if ok else _error("no such note", 404)

    async def people_remove(request: web.Request) -> web.Response:
        return _json({"deleted": basil.people.remove(int(request.match_info["id"]))})

    r.add_get("/api/people", people_get)
    r.add_post("/api/people", people_upsert)
    r.add_post("/api/people/{id}/notes", people_note)
    r.add_post("/api/people/notes/{nid}/given", people_note_change)
    r.add_delete("/api/people/notes/{nid}", people_note_change)
    r.add_delete("/api/people/{id}", people_remove)

    # ------------------------------------------------------------------ gym, health, briefing, mcp, reminders
    async def gym_sessions(request: web.Request) -> web.Response:
        return _json({"active": basil.gym.active(), "sessions": basil.gym.list(int(request.query.get("days", 30))),
                      "stats": basil.gym.stats(int(request.query.get("days", 30)))})

    async def gym_end(request: web.Request) -> web.Response:
        return _json(await basil.gym.end(int(request.match_info["id"]), reason="manual"))

    async def health_summary(request: web.Request) -> web.Response:
        out = basil.health.summary(basil.clock.now().date())
        try:  # when Garmin last synced, or why it didn't (shown on the Health page)
            out["garmin"] = json.loads(basil.db.get_setting("garmin.last_sync", "") or "null")
        except json.JSONDecodeError:
            out["garmin"] = None
        out["injury_watch"] = basil.pain.watch()
        out["energy_map"] = basil.energymap.map()
        out["recovery"] = basil.pain.recovery_log()
        return _json(out)

    async def health_recovery(request: web.Request) -> web.Response:
        body = await _body(request)
        tag = str(body.get("tag") or "")
        if tag not in ("sauna", "cold"):
            return web.json_response({"error": "tag must be sauna or cold"}, status=400)
        (basil.pain.tag if body.get("on", True) else basil.pain.untag)(tag)
        return _json(basil.pain.recovery_log())

    async def health_csv_import(request: web.Request) -> web.Response:
        text = (await request.read()).decode("utf-8-sig", errors="replace")
        if not text.strip():
            return _error("send a CSV export as the request body")
        return _json(await asyncio.to_thread(basil.health.import_csv_text, text, source="upload"))

    async def judgment(request: web.Request) -> web.Response:
        """Today's morning judgment for the HUD card. The first ask after quiet hours makes it (never spoken here)."""
        return _json({"card": await basil.judgment.fire(speak=False)})

    # Apple Health / WHOOP: read the chosen file, show what's in it, write only when the user confirms
    waiting: dict[str, Any] = {}  # the one previewed import: {"id", "result"}
    this_pc_only = "importing an export works only in a browser on the PC that runs this"

    async def health_export_preview(request: web.Request) -> web.Response:
        if not is_local_request(request):
            return _error(this_pc_only, 403)
        name = Path(request.query.get("name", "")).name
        ext = Path(name).suffix.lower()
        if ext not in (".zip", ".xml", ".csv", ".fit"):
            return _error("choose a .csv, a .fit, an export .zip or export.xml")
        too_big = f"that file is over {MAX_HEALTH_UPLOAD // 1024 ** 2} MB"
        if (request.content_length or 0) > MAX_HEALTH_UPLOAD:
            return _error(too_big, 413)
        waiting.clear()
        handle, tmp = tempfile.mkstemp(prefix="health-import-", suffix=ext)
        try:
            size = 0
            with os.fdopen(handle, "wb") as out:
                async for chunk in request.content.iter_chunked(1 << 20):  # streamed: not held in memory
                    size += len(chunk)
                    if size > MAX_HEALTH_UPLOAD:
                        return _error(too_big, 413)
                    out.write(chunk)
            result = await asyncio.to_thread(basil.health.read_file_for_preview, tmp, name)
        except health_import.ImportRefused as exc:
            return _error(str(exc))
        except Exception as exc:  # noqa: BLE001 - a damaged file is an answer, not a crash
            log.warning("health export not read: %s", type(exc).__name__)
            return _error("that file couldn't be read; nothing was imported")
        finally:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
        days, workouts = result["days"], result["workouts"]
        meals = result.get("meals", 0)
        if not days and not workouts and not meals:
            return _error("there's nothing to import in that file")
        notes = list(result["notes"])
        unread = [f["name"] for f in result.get("files", []) if f["kind"] == "not recognised"]
        if unread:
            notes.append("not recognised, so left out: " + ", ".join(unread))
        if result.get("counts", {}).get("skipped_bad_date"):
            notes.append(f"{result['counts']['skipped_bad_date']} entries with an unreadable date were left out")
        if any(k in rec for rec in days.values() for k in health_import.STAGE_FIELDS):
            notes.append("sleep stages are in the file but aren't stored yet")
        waiting.update(id=secrets.token_urlsafe(12), result=result)
        return _json({"id": waiting["id"], "source": result["source"], "days": len(days), "workouts": len(workouts),
                      "meals": meals,
                      "first": min(days) if days else None, "last": max(days) if days else None, "notes": notes})

    async def health_export_apply(request: web.Request) -> web.Response:
        if not is_local_request(request):
            return _error(this_pc_only, 403)
        asked = str((await _body(request)).get("id") or "")
        if not asked or asked != waiting.get("id"):
            return _error("choose the file again: that preview is no longer waiting", 409)
        result = waiting.pop("result")
        waiting.clear()
        try:
            done = await asyncio.to_thread(basil.health.import_export, result)
        except Exception as exc:  # noqa: BLE001 - one transaction, so nothing was written
            log.warning("health export not saved: %s", type(exc).__name__)
            return _error("that import couldn't be saved; nothing was changed")
        return _json(done)


    async def briefing(request: web.Request) -> web.Response:
        from .hal.simulator import ASKED_AT_PC

        data = await _body(request)
        token = ASKED_AT_PC.set(is_local_request(request))  # asked for at this PC: out of its speakerphone, not the main speaker
        try:
            return _json(await basil.briefing.run(speak=bool(data.get("speak", True)), room=data.get("room")))
        finally:
            ASKED_AT_PC.reset(token)

    async def mcp_status(request: web.Request) -> web.Response:
        return _json(basil.mcp.servers())

    async def reminders(request: web.Request) -> web.Response:
        return _json(basil.reminders.list())

    async def tools(request: web.Request) -> web.Response:
        return _json([{"name": t.name, "category": t.category, "origin": t.origin, "description": t.description}
                      for t in basil.registry.list()])

    r.add_get("/api/gym/sessions", gym_sessions)
    r.add_post("/api/gym/sessions/{id}/end", gym_end)
    r.add_get("/api/health/summary", health_summary)
    r.add_post("/api/health/import", health_csv_import)
    r.add_post("/api/health/export/preview", health_export_preview)
    r.add_post("/api/health/export/apply", health_export_apply)
    r.add_post("/api/health/recovery", health_recovery)
    r.add_post("/api/briefing", briefing)
    r.add_get("/api/judgment", judgment)
    r.add_get("/api/mcp", mcp_status)
    r.add_get("/api/reminders", reminders)
    r.add_get("/api/tools", tools)

    # ------------------------------------------------------------------ media (Cast fetches TTS from here) and HUD
    from .medialinks import valid as signed_ok

    media_dir = (basil.settings.data_dir / "media").resolve()
    # a plain clip name only, checked before any file system call: this route needs no token, and a name Windows
    # reads as a network share or a drive would make resolve() reach out to it (security review, SR3)
    media_name = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")

    async def media(request: web.Request) -> web.StreamResponse:
        name = request.match_info["name"]
        if not media_name.fullmatch(name) \
                or not signed_ok(name, request.query.get("e", ""), request.query.get("s", "")):
            raise web.HTTPNotFound()
        path = (media_dir / name).resolve()
        if path.parent != media_dir or not path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(path)

    r.add_get("/media/{name}", media)

    # surround on the tablet station's desk mic downstairs: its stream and its clock (both behind the token, under /api)
    from .surround_tablet import add_routes as surround_tablet_routes

    surround_tablet_routes(r, basil)

    async def index(request: web.Request) -> web.StreamResponse:
        page = HUD_DIST / "index.html"
        if page.is_file():
            # always re-checked (a cheap 304 when unchanged), so a phone never runs a start page whose bundle is gone
            return _hud_file(request, page, "text/html; charset=utf-8")
        return web.Response(text=f"<h1>{NAME} is running</h1><p>The HUD isn't built yet. Run <code>npm install</code> "
                                 "and <code>npm run build</code> in the <code>hud</code> folder, or use "
                                 "<code>python -m basil chat</code>.</p>", content_type="text/html")

    r.add_get("/", index)

    root_files = {"favicon.svg": "image/svg+xml", "manifest.webmanifest": "application/manifest+json",
                  "icon-192.png": "image/png", "icon-512.png": "image/png", "icon-maskable-512.png": "image/png",
                  "apple-touch-icon.png": "image/png", "sw.js": "text/javascript"}

    async def hud_root_file(request: web.Request) -> web.StreamResponse:
        name = request.match_info["name"]
        path = HUD_DIST / name
        if name not in root_files or not path.is_file():
            raise web.HTTPNotFound()
        return _hud_file(request, path, root_files[name])

    r.add_get("/{name:favicon\\.svg|manifest\\.webmanifest|icon-192\\.png|icon-512\\.png|icon-maskable-512\\.png|apple-touch-icon\\.png|sw\\.js}",
              hud_root_file)
    for folder in ("assets", "fonts"):  # the fonts are self-hosted: without this the page falls back to system ones
        if (HUD_DIST / folder).is_dir():
            r.add_static(f"/{folder}", HUD_DIST / folder)
    watch = getattr(basil, "securitywatch", None)
    if watch is not None:  # Garlic's door drift check walks this live router every night (SECURITY.md T10)
        from .doors import route_paths

        watch.routes_fn = lambda: route_paths(app)
    return app


def _watch_listener(loop: asyncio.AbstractEventLoop) -> asyncio.Event:
    """Set when Windows closes the listening socket (one failed accept, WinError 64): the process would live on
    unreachable, so ``serve`` ends and the supervisor starts a fresh one."""
    deaf = asyncio.Event()
    before = loop.get_exception_handler()  # the app's own (quiet_dropped_sockets) stays in charge of logging

    def on_error(running: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
        if before is not None:
            before(running, context)
        else:
            running.default_exception_handler(context)
        if context.get("message") == "Accept failed on a socket":
            deaf.set()

    loop.set_exception_handler(on_error)
    return deaf


async def _record_stalls(path: Path, stall_s: float = 60.0) -> None:
    """If the event loop stops for ``stall_s`` (Dec 10: Basil hung and nothing said why), every thread's stack goes
    to ``path``; once it moves again, basil.log dates the freeze. The PC sleeping reads the same way."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as out:
        try:
            while True:
                beat = time.monotonic()
                faulthandler.dump_traceback_later(stall_s, file=out)
                await asyncio.sleep(stall_s / 4)
                if time.monotonic() - beat >= stall_s:
                    log.warning("Basil stood still for %.0f s; thread stacks are in %s", time.monotonic() - beat, path)
        finally:
            faulthandler.cancel_dump_traceback_later()


class PortTaken(OSError):
    """The address couldn't be claimed: nearly always a copy that is already running."""


def claim_port(host: str, port: int) -> socket.socket:
    """The listening address, bound before anything starts, so a second copy never opens the mic or fires reminders.

    On Linux and macOS the port of a copy that has just stopped stays in TIME_WAIT for about a minute once it has
    served a page, and a plain bind was refused all that time: a restart said "probably already running" and
    started nothing. SO_REUSEADDR lets the restart bind, and a copy that is still listening still refuses it. Not
    on Windows, where it would let a second copy take a port that is in use."""
    sock = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET)
    try:
        if os.name != "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
    except OSError as exc:
        sock.close()
        raise PortTaken(exc.errno, exc.strerror) from exc
    return sock


async def serve(basil: BasilApp, host: str, port: int) -> bool:
    """Runs until stopped; True when it stopped so an update can be installed (the caller exits with code 3)."""
    sock = claim_port(host, port)
    runner = None
    stalls = None
    try:
        stalls = asyncio.create_task(_record_stalls(Path(basil.settings.data_dir) / "logs" / "stalls.log"))
        await basil.start()
        web_app = create_app(basil)
        web_app[STOP_KEY] = stop = asyncio.Event()
        runner = web.AppRunner(web_app)
        await runner.setup()
        deaf = _watch_listener(asyncio.get_running_loop())
        await web.SockSite(runner, sock).start()
        log.info("Basil is up: http://%s:%d (hardware: %s, Claude: %s)", host, port, basil.hardware.mode,
                 "on" if basil.brain.available else "off, the model on this PC answers"
                 if getattr(basil.brain, "mode", lambda: "claude")() == "local" else "off, no model yet")
        updates.started()  # an update launch.ps1 just installed is kept only once this is written
        stopped, lost = asyncio.create_task(stop.wait()), asyncio.create_task(deaf.wait())
        await asyncio.wait((stopped, lost), return_when=asyncio.FIRST_COMPLETED)
        stopped.cancel()
        lost.cancel()
        if not stop.is_set():
            raise RuntimeError("Windows closed the listening socket; restarting")
        return True
    finally:
        if runner is not None:
            await runner.cleanup()
        sock.close()
        await basil.stop()
        if stalls:
            stalls.cancel()
