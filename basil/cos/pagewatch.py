"""Watch any page (BACKLOG §23): "Basil, watch this page and tell me when X", for any public page, with a stop date.

What a watch can wait for, all plain code with no model call:

* ``appears``: a phrase shows up on the page ("Registration open", "2027 schedule")
* ``disappears``: a phrase goes away ("Sold out", "Coming soon")
* ``below`` / ``above``: the page's price crosses a number (the page's own schema.org offer when it has one,
  otherwise the first dollar amount in its text)
* ``changes``: anything in the page's text changes from the first look

Each watch is checked every three hours until it fires or its stop date passes (30 days unless the user says, at most
180). It fires once: one line to the user's phone (quiet hours and flights apply), then it ends. A watch that's already
true when the user asks isn't saved: Basil just says so.

Only GETs public pages: https or http to a public host, never localhost, a private address or a .local name, so a
pasted link can't reach Basil's own API or the house. Nothing is bought, sent or filled in.
"""
from __future__ import annotations

import asyncio
import hashlib
import html as _html
import ipaddress
import json
import logging
import re
import time
import uuid
from datetime import date, timedelta
from typing import Any, Awaitable, Callable
from urllib.parse import urljoin, urlparse

from .pricewatch import ld_offer

log = logging.getLogger(__name__)

KEY = "pagewatch.watches"
KINDS = ("appears", "disappears", "below", "above", "changes")
INTERVAL_S = 3 * 3600
FIRST_CHECK_S = 180.0
DEFAULT_DAYS = 30
MAX_DAYS = 180
MAX_ACTIVE = 20
MAX_BYTES = 3_000_000
MAX_REDIRECTS = 5
UA = "Mozilla/5.0 (compatible; BasilPageWatch/1.0; personal page check)"

Fetch = Callable[[str], Awaitable[str]]

_SCRIPT = re.compile(r"<(script|style|noscript|svg)\b.*?</\1\s*>", re.S | re.I)
_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"\s+")
_DOLLARS = re.compile(r"\$\s?(\d{1,3}(?:,\d{3})+|\d+)(\.\d{2})?")
_LIST_ASK = re.compile(r"^(?:basil[, ]+)?(?:what (?:pages )?are you watching|(?:my |list (?:my )?)?page watch(?:es)?|"
                       r"what pages? (?:are|am) (?:you|i) watching)\??$")


def page_text(html: str) -> str:
    """The words a person sees: scripts, styles and tags gone, entities decoded, spaces collapsed."""
    return _SPACE.sub(" ", _html.unescape(_TAG.sub(" ", _SCRIPT.sub(" ", html)))).strip()


def page_price(html: str) -> float | None:
    offer = ld_offer(html)
    if offer is not None:
        return float(offer["price"])
    for m in _DOLLARS.finditer(page_text(html)):
        price = float(m.group(1).replace(",", "") + (m.group(2) or ""))
        if price:  # "Cart $0.00" is not the price
            return price
    return None


_BLOCKED = re.compile(r"captcha|verify (?:that )?you(?:'re| are) (?:a )?human|are you a robot|just a moment|"
                      r"checking your browser|enable javascript|access denied", re.I)


def unreadable(text: str) -> bool:
    """A page with no words, or a short robot check or script-only shell: not the page the user asked about."""
    return not text.strip() or (len(text) < 600 and _BLOCKED.search(text) is not None)


def public_url(url: str) -> str:
    """The URL if it's a public web page, else ValueError (no localhost, private addresses or local names)."""
    u = str(url or "").strip()
    p = urlparse(u)
    if p.scheme not in ("https", "http") or not p.hostname:
        raise ValueError("a watch needs a web address starting with https://")
    host = p.hostname.lower()
    if host == "localhost" or host.endswith((".local", ".lan", ".internal", ".home", ".localhost", ".ts.net")) \
            or "." not in host:
        raise ValueError("only public pages can be watched")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return u
    if not ip.is_global:
        raise ValueError("only public pages can be watched")
    return u


async def http_get(url: str) -> str:
    import aiohttp

    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25), headers={"User-Agent": UA}) as s:
        for _ in range(MAX_REDIRECTS + 1):  # redirects by hand: every hop is checked before it's requested
            public_url(url)
            # shortcut: aiohttp resolves the name again to connect; pin the checked address if rebinding matters
            for info in await asyncio.get_running_loop().getaddrinfo(urlparse(url).hostname, None):
                if not ipaddress.ip_address(info[4][0]).is_global:  # a public name pointing inward
                    raise ValueError("that address points inside the network")
            async with s.get(url, allow_redirects=False) as r:
                if r.status in (301, 302, 303, 307, 308) and r.headers.get("Location"):
                    url = urljoin(url, r.headers["Location"])
                    continue
                if r.status != 200:
                    raise RuntimeError(f"HTTP {r.status}")
                body = bytearray()  # the whole page, up to the cap (read(n) alone stops at the first chunk)
                async for chunk in r.content.iter_chunked(65536):
                    body += chunk
                    if len(body) >= MAX_BYTES:
                        break
                return bytes(body[:MAX_BYTES]).decode(r.charset or "utf-8", errors="replace")
    raise RuntimeError("too many redirects")


def _money(x: float) -> str:
    return f"${x:,.2f}".replace(".00", "")


def describe(w: dict[str, Any]) -> str:
    v, kind = w.get("value"), w["kind"]
    if kind in ("below", "above"):
        return f"the price is {_money(float(v or 0))} or {'less' if kind == 'below' else 'more'}"
    return {"appears": f'"{v}" shows up', "disappears": f'"{v}" is gone'}.get(kind, "anything on it changes")


def has_phrase(text: str, phrase: str) -> bool:
    """The phrase as whole words, any case: "registration open" isn't in "registration opens soon"."""
    words = [re.escape(x) for x in str(phrase).split()]
    return bool(words) and re.search(r"(?<!\w)" + r"\s+".join(words) + r"(?!\w)", text, re.I) is not None


def _site(url: str) -> str:
    return (urlparse(url).hostname or url).removeprefix("www.")


class PageWatch:
    def __init__(self, db: Any, clock: Any, notify: Callable[[str], Awaitable[Any]] | None = None,
                 fetch: Fetch | None = None, enabled: Callable[[], bool] | None = None) -> None:
        self.db, self.clock, self.notify = db, clock, notify
        self.enabled = enabled or (lambda: True)  # the 23-watch-any-page switch: off pauses checks, keeps watches
        self.fetch: Fetch = fetch or http_get
        self._task: asyncio.Task[Any] | None = None

    # ------------------------------------------------------------------ storage
    def all(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(KEY, "[]") or "[]")
        except (ValueError, TypeError):
            return []
        return [w for w in data if isinstance(w, dict)] if isinstance(data, list) else []

    def _save(self, watches: list[dict[str, Any]]) -> None:
        self.db.set_setting(KEY, json.dumps(watches[-60:]))  # ended ones age out

    def active(self) -> list[dict[str, Any]]:
        return [w for w in self.all() if w.get("state") == "watching"]

    # ------------------------------------------------------------------ reading a page
    def _reading(self, w: dict[str, Any], html: str) -> tuple[bool, str, dict[str, Any]]:
        """(condition met?, what the page shows now, fields to store)."""
        kind, value = w["kind"], w.get("value")
        if kind in ("below", "above"):
            price = page_price(html)
            if price is None:
                raise ValueError("no price on the page")
            hit = price <= float(value) if kind == "below" else price >= float(value)
            return hit, f"now {_money(price)}", {"last_price": price}
        text = page_text(html)
        if unreadable(text) and not (kind == "appears" and has_phrase(text, str(value))):
            raise ValueError("the page came back blank or as a robot check")
        if kind == "changes":
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
            base = w.get("baseline")
            return bool(base) and digest != base, "changed" if base and digest != base else "unchanged", \
                {"baseline": base or digest}
        found = has_phrase(text, str(value))
        hit = found if kind == "appears" else not found
        return hit, ("it's there" if found else "not there"), {}

    # ------------------------------------------------------------------ adding, listing, stopping
    async def add(self, url: str, kind: str, value: Any = None, days: int | None = None, label: str = "") -> dict[str, Any]:
        url = public_url(url)
        kind = str(kind or "").strip().lower()
        if kind not in KINDS:
            raise ValueError(f"what to wait for is one of: {', '.join(KINDS)}")
        if kind in ("below", "above"):
            try:
                value = float(str(value).replace("$", "").replace(",", ""))
            except (TypeError, ValueError):
                raise ValueError("a price watch needs a number, like 120") from None
            if value <= 0:
                raise ValueError("a price watch needs a number above zero")
        elif kind in ("appears", "disappears"):
            value = " ".join(str(value or "").split())[:120]
            if len(value) < 2:
                raise ValueError("say the words to look for on the page")
        else:
            value = None
        if len(self.active()) >= MAX_ACTIVE:
            raise ValueError(f"{MAX_ACTIVE} pages are already being watched; stop one first")
        days = max(1, min(MAX_DAYS, int(days or DEFAULT_DAYS)))
        w = {"id": uuid.uuid4().hex[:8], "url": url, "kind": kind, "value": value,
             "label": " ".join(str(label or "").split())[:80] or _site(url),
             "until": (self.clock.now().date() + timedelta(days=days)).isoformat(),
             "created": self.clock.now().isoformat(timespec="minutes"), "state": "watching"}
        hit, now, extra = self._reading(w, await self.fetch(url))  # a page that can't be read isn't saved
        w.update(extra, last_check=w["created"], last_seen=now)
        if hit:
            return {"saved": False, "already": True, "watch": w,
                    "say": f"No need to watch: {w['label']} already meets it ({describe(w)}; {now})."}
        self._save(self.all() + [w])
        return {"saved": True, "watch": w, "say": f"Watching {w['label']} until {self._date(w['until'])}: I'll tell you "
                                                  f"when {describe(w)} ({now})."}

    def end(self, which: str) -> dict[str, Any]:
        words = str(which or "").strip().lower()
        ws = self.all()
        hit = next((w for w in ws if w.get("state") == "watching" and words
                    and (words == w["id"] or words in w["label"].lower() or words in w["url"].lower())), None)
        if hit is None:
            raise ValueError("no watch matches that")
        hit["state"] = "stopped"
        self._save(ws)
        return {"stopped": hit["id"], "say": f"Stopped watching {hit['label']}."}

    @staticmethod
    def _date(iso: str) -> str:
        d = date.fromisoformat(iso)
        return f"{d.strftime('%a %b')} {d.day}"

    def status(self) -> dict[str, Any]:
        ws = self.all()
        act = [w for w in ws if w.get("state") == "watching"]
        recent = [w for w in reversed(ws) if w.get("state") == "fired"][:5]
        return {"watching": act, "fired": recent, "every_hours": INTERVAL_S // 3600, "say": self.line(act)}

    def line(self, act: list[dict[str, Any]] | None = None) -> str:
        act = self.active() if act is None else act
        if not act:
            return "I'm not watching any pages. Give me a link and what to wait for."
        bits = [f"{w['label']} for when {describe(w)} ({self._seen(w)})" for w in act[:4]]
        more = f", and {len(act) - 4} more" if len(act) > 4 else ""
        return f"Watching {len(act)} page{'s' if len(act) != 1 else ''}: " + "; ".join(bits) + more + "."

    def _seen(self, w: dict[str, Any]) -> str:
        if w.get("failing_since"):
            return f"could not read it since {self._date(w['failing_since'][:10])}"
        return w.get("last_seen") or "not read yet"

    def answer(self, text: str) -> str | None:
        t = re.sub(r"\s+", " ", str(text or "").strip().lower().rstrip("!.?"))
        return self.line() if _LIST_ASK.match(t) else None

    # ------------------------------------------------------------------ checking
    async def check(self, force: bool = False) -> dict[str, Any]:
        """One pass over every active watch that's due. Fires (once) on a hit; ends watches past their date."""
        ws = self.all()
        now = self.clock.now()
        today, stamp = now.date().isoformat(), now.isoformat(timespec="minutes")
        fired = 0
        for w in ws:
            if w.get("state") != "watching":
                continue
            if w["until"] < today:
                w["state"] = "ended"
                continue
            try:
                hit, seen, extra = self._reading(w, await self.fetch(w["url"]))
            except Exception as exc:  # noqa: BLE001 - one page down waits for the next check
                w["error"] = f"{type(exc).__name__}: {str(exc)[:100]}"
                w.setdefault("failing_since", stamp)
                w["last_check"] = stamp
                continue
            w.update(extra, last_check=stamp, last_seen=seen)
            w.pop("error", None)
            w.pop("failing_since", None)
            if not hit:
                w.pop("gone_since", None)
                continue
            if w["kind"] == "disappears" and "gone_since" not in w:
                w["gone_since"] = stamp  # one odd page isn't proof: it has to be gone on the next check too
                continue
            text = f"Page watch: {w['label']}: {describe(w)} ({seen}). {w['url']}"
            if not any(a.get("id") == w["id"] for a in self.active()):
                continue  # stopped while the page was loading
            if self.notify is not None:
                try:
                    await self.notify(text)
                except Exception:  # noqa: BLE001 - tried again next check
                    log.exception("telling the user about a page watch failed")
                    continue
            w.update(state="fired", fired_at=stamp)
            fired += 1
        # Pages load for minutes: re-read, so a watch the user stopped or added meanwhile stays that way.
        checked = {w.get("id"): w for w in ws}
        self._save([checked.get(c.get("id"), c) if c.get("state") == "watching" else c for c in self.all()])
        return {**self.status(), "fired_now": fired}

    async def _loop(self, first: float, interval: float) -> None:
        await asyncio.sleep(first)
        while True:
            started = time.monotonic()
            try:
                if self.enabled():
                    await self.check()
            except Exception:  # noqa: BLE001
                log.exception("page watch check failed")
            await asyncio.sleep(max(60.0, interval - (time.monotonic() - started)))

    def start(self, first: float = FIRST_CHECK_S, interval: float = INTERVAL_S) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._loop(first, interval), name="pagewatch")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None


OWNER = ("chat", "voice", "hud", "hud_button", "user", "cli", "console")


def register_pagewatch_tools(registry: Any, watch: PageWatch) -> None:
    from ..skills.registry import Tool, obj_schema

    async def watch_page(a: dict[str, Any], c: Any) -> Any:
        if a.get("stop"):
            try:
                return watch.end(str(a["stop"]))
            except ValueError as exc:
                return {"error": str(exc)}
        if not a.get("url"):
            return watch.status()
        if getattr(c, "source", "") not in OWNER:
            return {"error": "only the user starts a page watch"}
        try:
            return await watch.add(str(a["url"]), str(a.get("when") or ""), a.get("value"), a.get("days"),
                                   str(a.get("label") or ""))
        except Exception as exc:  # noqa: BLE001 - a bad link or an unreadable page, said plainly
            return {"error": str(exc)[:200] or type(exc).__name__}

    registry.register(Tool(
        "watch_page", "the user's page watches: 'watch this page and tell me when X' for any public page, checked every "
                      "3 hours with plain code until it fires once or its stop date passes. Give url + when "
                      "(appears|disappears|below|above|changes) + value (the words, or the price) + optional days "
                      "(default 30, max 180) and a short label to start one; stop (an id or words) to stop one; "
                      "nothing to list them. Read-only on the page: never buys, signs up or fills anything in.",
        obj_schema({"url": {"type": "string"}, "when": {"type": "string", "enum": list(KINDS)},
                    "value": {"type": "string", "description": "the words, or a price like 120"}, "days": {"type": "integer", "minimum": 1, "maximum": MAX_DAYS},
                    "label": {"type": "string"}, "stop": {"type": "string"}}),
        watch_page, category="info", timeout_s=40))
