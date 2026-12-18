"""The two things the app itself sends to Tactwell's site: feedback the user writes, and the active-install count.

Both go to the site's backend (the same one the public page's feedback form posts to), named in ``basil/site.json``:
``{"url": "https://...", "key": "<publishable key>"}``. That file exists only in the one-click zip
(``scripts/build_release.py --site``). A source checkout has none, so it sends neither, unless ``TACTWELL_SITE_URL``
and ``TACTWELL_SITE_KEY`` are set (a Docker or Linux install that wants to be counted). The key is the site's public,
insert-only key, the same one the web page carries: it can add a row and read nothing.

Feedback: sent only when the user presses Send. The message, an email if they give one, and a last line naming this
version ("Sent from Tactwell 0.1.5 in the app") go to the site's feedback table, like the web form.

Install count: once a day, one row with a random id made for this install (``data/install-id``, nothing derived
from the PC, the user or their data) and this version number. Nothing else is in it. The site stores the day, not
the time, and never the address the request came from. It starts only once the user has seen the note about it:
the first-run screen (which says so), or, on an install that updated itself from a version whose first-run screen
didn't say so, a one-time note (``privacy.install_count_told``). It is off when any of these says so:

- Settings: **Count this install** (``privacy.install_count`` off). Turning it off also deletes the id, so turning it
  back on later counts as a new install.
- ``TACTWELL_NO_INSTALL_COUNT=1`` or the common ``DO_NOT_TRACK=1`` in the environment.
- Offline mode, while the line is down (``offline_fn``).
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from .brand import NAME
from .release import VERSION

log = logging.getLogger(__name__)

SITE_FILE = Path(__file__).resolve().parent / "site.json"
URL_ENV, KEY_ENV = "TACTWELL_SITE_URL", "TACTWELL_SITE_KEY"
OFF_ENVS = ("TACTWELL_NO_INSTALL_COUNT", "DO_NOT_TRACK")
COUNT_KEY = "privacy.install_count"
TOLD_KEY = "privacy.install_count_told"  # the user has seen the note about the count (first run, or after an update)
MESSAGE_MAX = 2000  # the site's feedback table refuses longer
EMAIL_MAX = 254
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
ISSUES_URL = "https://github.com/benkilcoyne10-dev/tactwell/issues/new"
HEADERS = {"User-Agent": NAME, "Content-Type": "application/json", "Prefer": "return=minimal"}
TIMEOUT_S = 20


class FeedbackError(Exception):
    pass


def site(path: Path | None = None) -> dict[str, str] | None:
    """{"url", "key"} of the site's backend, or None when this install has none (nothing is ever sent then)."""
    url, key = os.environ.get(URL_ENV, "").strip(), os.environ.get(KEY_ENV, "").strip()
    if not (url and key):
        try:
            got = json.loads((path or SITE_FILE).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return None
        if not isinstance(got, dict):
            return None
        url, key = str(got.get("url") or "").strip(), str(got.get("key") or "").strip()
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.query or parts.fragment or not key:
        return None
    return {"url": url.rstrip("/"), "key": key}


def _today(now: float) -> str:
    return datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")


def feedback_row(message: Any, email: Any = None) -> dict[str, Any]:
    """The row the site's feedback table gets, checked here so the user hears what's wrong in words."""
    from .redact import redact

    # a key or token pasted while asking for help ("my key sk-ant-... doesn't work") never leaves the PC
    text = redact(str(message or "").strip())
    mail = str(email or "").strip() or None
    if not text:
        raise FeedbackError("Write something first.")
    if mail is not None and (len(mail) > EMAIL_MAX or not _EMAIL.match(mail)):
        raise FeedbackError("That email doesn't look right.")
    footer = f"\n\nSent from {NAME} {VERSION} in the app"
    if len(text) + len(footer) > MESSAGE_MAX:
        raise FeedbackError(f"That's too long: keep it under {MESSAGE_MAX - len(footer)} characters.")
    return {"kind": "feedback", "message": text + footer, "email": mail}


async def _post(session: Any, conf: dict[str, str], table: str, row: dict[str, Any]) -> int:
    async with session.post(f"{conf['url']}/rest/{table}", json=row, allow_redirects=False,
                            headers={**HEADERS, "apikey": conf["key"]}) as resp:
        return resp.status


def _session() -> Any:
    import aiohttp

    # skip_auto_headers: aiohttp would otherwise name itself and this Python's version
    return aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=TIMEOUT_S), skip_auto_headers=("User-Agent",))


async def send_feedback(message: Any, email: Any = None, conf: dict[str, str] | None = None,
                        session: Any = None) -> None:
    """Send one piece of feedback, or raise FeedbackError with a line the user can read."""
    row = feedback_row(message, email)
    conf = conf or site()
    if conf is None:
        raise FeedbackError(f"This install can't send feedback from the app. Open an issue instead: {ISSUES_URL}")
    try:
        if session is not None:
            status = await _post(session, conf, "feedback", row)
        else:
            async with _session() as own:
                status = await _post(own, conf, "feedback", row)
    except (OSError, asyncio.TimeoutError) as exc:
        raise FeedbackError("Couldn't reach the site. Check the connection and try again.") from exc
    except Exception as exc:  # noqa: BLE001 - aiohttp's own errors: same answer
        raise FeedbackError("Couldn't reach the site. Check the connection and try again.") from exc
    if status not in (200, 201, 204):
        raise FeedbackError(f"The site didn't take it (HTTP {status}). Try again later, or open an issue.")
    log.info("feedback sent (%d characters)", len(row["message"]))


class InstallCount:
    """One anonymous ping a day. ``db`` holds the switch; the id and the last day sent live in ``data_dir``."""

    def __init__(self, db: Any, data_dir: Path, conf: Callable[[], dict[str, str] | None] | None = None,
                 now: Callable[[], float] = time.time, offline_fn: Callable[[], bool] | None = None) -> None:
        self.db, self.data_dir, self.now = db, Path(data_dir), now
        self.conf = conf or (lambda: site())  # looked up each time: tests stand in a local site
        self.offline_fn = offline_fn
        self.id_file, self.state_file = self.data_dir / "install-id", self.data_dir / "install-count.json"
        self._lock = asyncio.Lock()
        self._task: asyncio.Task[Any] | None = None

    # ------------------------------------------------------------------ switch and state
    def on(self) -> bool:
        return (self.db.get_setting(COUNT_KEY, "on") or "on") != "off"

    def env_off(self) -> str | None:
        for name in OFF_ENVS:
            if os.environ.get(name, "").strip().lower() not in ("", "0", "false", "no", "off"):
                return name
        return None

    def set_on(self, on: bool) -> None:
        self.db.set_setting(COUNT_KEY, "on" if on else "off")
        if not on:  # forget this install: a later "on" starts again with a new id
            self.id_file.unlink(missing_ok=True)
            self.state_file.unlink(missing_ok=True)

    def told(self) -> bool:
        return bool(self.db.get_setting(TOLD_KEY))

    def mark_told(self) -> None:
        """The user has seen the note about the count: the first-run screen, or the one-time note after an update."""
        self.db.set_setting(TOLD_KEY, "1")

    def last_day(self) -> str | None:
        try:
            got = json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return got.get("day") if isinstance(got, dict) and isinstance(got.get("day"), str) else None

    def install_id(self) -> str:
        """This install's random id, made the first time it is needed. Not derived from anything."""
        try:
            got = self.id_file.read_text(encoding="ascii").strip()
            return str(uuid.UUID(got))
        except (OSError, ValueError):
            pass
        new = str(uuid.uuid4())
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.id_file.write_text(new + "\n", encoding="ascii")
        return new

    def why_not(self) -> str | None:
        """None when today's ping may go out, else the reason it won't (shown in Settings)."""
        if self.conf() is None:
            return "This install has no site to count it at, so nothing is sent."
        if not self.on():
            return "Off: nothing is sent."
        env = self.env_off()
        if env:
            return f"Off because {env} is set: nothing is sent."
        if not self.told():
            # an install whose first run came before the note (0.1.4 updates itself) isn't counted until it has seen it
            return "Starts once you've seen the note about it."
        return None

    def status(self) -> dict[str, Any]:
        return {"available": self.conf() is not None, "on": self.on(), "told": self.told(), "blocked": self.why_not(),
                "last_day": self.last_day(), "sends": {"install_id": "a random id made for this install",
                                                       "version": VERSION}}

    # ------------------------------------------------------------------ the ping
    async def ping(self, session: Any = None) -> bool:
        """Count today, once. True when the site has today's row (sent now or before)."""
        today = _today(self.now())
        if self.why_not() is not None or self._lock.locked():
            return False
        if self.last_day() == today:
            return True
        if self.offline_fn is not None and self.offline_fn():
            return False
        conf = self.conf()
        assert conf is not None  # why_not checked it
        row = {"install_id": self.install_id(), "version": VERSION}
        async with self._lock:
            try:
                if session is not None:
                    status = await _post(session, conf, "install_pings", row)
                else:
                    async with _session() as own:
                        status = await _post(own, conf, "install_pings", row)
            except Exception as exc:  # noqa: BLE001 - never worth more than a debug line; tried again in an hour
                log.debug("install count not sent: %s", type(exc).__name__)
                return False
            if status not in (200, 201, 204, 409):  # 409: today's row is already there
                log.debug("install count not taken: HTTP %s", status)
                return False
            self.data_dir.mkdir(parents=True, exist_ok=True)
            self.state_file.write_text(json.dumps({"day": today}) + "\n", encoding="utf-8")
            return True

    # ------------------------------------------------------------------ the daily loop
    def start(self) -> None:
        if self._task is None and self.conf() is not None:
            self._task = asyncio.get_running_loop().create_task(self._loop(), name="install-count")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
            self._task = None

    async def _loop(self) -> None:
        await asyncio.sleep(300)  # not while the app is starting
        while True:
            try:
                await self.ping()
            except Exception:  # noqa: BLE001 - one bad day (a full disk, a broken file) never ends the count
                log.debug("install count skipped", exc_info=True)
            await asyncio.sleep(3600)  # ping() itself sends at most once a UTC day
