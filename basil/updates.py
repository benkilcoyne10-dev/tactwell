"""Signed updates for the one-click install.

Once a day (Settings: "Check for updates") this asks GitHub's release list for a version newer than this one. A
release qualifies only with two assets: update.json ({"version", "zip", "size", "sha256", "min_from"}) and
update.json.sig, an ed25519 signature over update.json's exact bytes made with the release key (PUBLIC_KEY is its
public half). The zip it names is downloaded to data/updates/, its size and SHA-256 checked against the signed
values, and only then is data/updates/ready.json written. installer/launch.ps1 installs it the next time the app
starts: it runs ``python -m basil updates verify`` with the version that is installed now, swaps the app files, and
puts the old ones back if the new version never says it started (data/updates/ok-<version>).

Only https to GitHub's own hosts is contacted, redirects included, and nothing about the user is sent. A version that
needs a newer starting point than this one (min_from) is not downloaded: the user is told to update by hand.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

from .brand import NAME
from .release import REPO, VERSION

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
FEED = f"https://api.github.com/repos/{REPO}/releases"
PUBLIC_KEY = "494c1faf8ba09d4fd474e8125a001d8060d9a3d2a85c18ce281b2b0b2abe6cbf"  # ed25519, raw 32 bytes
HOSTS = frozenset({"api.github.com", "github.com", "objects.githubusercontent.com",
                   "release-assets.githubusercontent.com"})
CHECK_KEY, AUTO_KEY = "updates.check", "updates.auto_install"
DAY_S = 24 * 3600
RETRY_S = 3600  # after a check the network cut short: a laptop still joining its Wi-Fi must not wait a whole day
DOWNLOAD_S = 6 * 3600  # the zip is about 145 MB: half an hour was too short below 650 kbit/s, every day again
SMALL = 64 * 1024  # the release list's page, update.json and its signature are far smaller
LIST_MAX = 4 * 1024 * 1024
TEST_FEED_ENV = "TACTWELL_UPDATE_FEED"
_VERSION = re.compile(r"^v?(\d+(?:\.\d+){0,3})(?:[-+].*)?$")
_ZIP_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.zip$")


class UpdateError(Exception):
    pass


def parse_version(text: Any) -> tuple[int, ...] | None:
    """'0.1.3' or a tag 'v0.1.4-beta.1' -> (0, 1, 4); anything else None."""
    m = _VERSION.match(str(text or "").strip())
    if not m:
        return None
    parts = tuple(int(p) for p in m.group(1).split("."))
    return parts + (0,) * (3 - len(parts)) if len(parts) < 3 else parts


def newer(a: Any, b: Any) -> bool:
    """True when version a is newer than version b (both must parse)."""
    pa, pb = parse_version(a), parse_version(b)
    return pa is not None and pb is not None and pa > pb


def _norm(v: Any) -> str:
    parsed = parse_version(v)
    return ".".join(map(str, parsed)) if parsed else str(v)


def verify_signature(data: bytes, sig: bytes, key_hex: str | None = None) -> bool:
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError:  # the Intel Mac package leaves it out: an update that can't be checked is never applied
        raise UpdateError("can't verify the update: the cryptography package is missing") from None

    if len(sig) != 64:
        return False
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(key_hex or PUBLIC_KEY)).verify(sig, data)
    except (InvalidSignature, ValueError):
        return False
    return True


def read_signed(data: bytes, sig: bytes, key_hex: str | None = None) -> dict[str, Any]:
    """update.json's fields once its signature checks out, or UpdateError."""
    if not verify_signature(data, sig, key_hex):
        raise UpdateError("update signature is not valid")
    try:
        info = json.loads(data)
    except ValueError as exc:
        raise UpdateError("update.json is not JSON") from exc
    if not isinstance(info, dict) or not re.fullmatch(r"\d+(?:\.\d+){1,3}", str(info.get("version"))):
        raise UpdateError("update.json has no version")  # plain digits: it names files on disk
    if not isinstance(info.get("zip"), str) or not _ZIP_NAME.match(info["zip"]):
        raise UpdateError("update.json names no zip")
    if not isinstance(info.get("size"), int) or isinstance(info["size"], bool) or info["size"] <= 0:
        raise UpdateError("update.json has no size")
    if not isinstance(info.get("sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", info["sha256"]):
        raise UpdateError("update.json has no sha256")
    if info.get("min_from") is not None and parse_version(info["min_from"]) is None:
        raise UpdateError("update.json has a bad min_from")
    return info


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _write_json(path: Path, value: Any) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def one_click(root: Path | None = None) -> bool:
    """Only the one-click install updates itself: a source install updates with git."""
    root = root or ROOT
    return (root / "runtime").is_dir() and (root / "MANIFEST.sha256").is_file()


def verify_staged(folder: Path, version: str, key_hex: str | None = None) -> tuple[bool, str]:
    """A downloaded update checked from disk: signature over update.json, then the zip's size and SHA-256."""
    try:
        info = read_signed((folder / "update.json").read_bytes(), (folder / "update.json.sig").read_bytes(), key_hex)
    except OSError:
        return False, "update.json or its signature is missing"
    except UpdateError as exc:
        return False, str(exc)
    if info["version"] != version or not newer(version, VERSION):
        return False, "the ready update doesn't match its signed version"
    zpath = folder / f"{version}.zip"
    if not zpath.is_file() or zpath.stat().st_size != info["size"]:
        return False, "the update zip is missing or the wrong size"
    if sha256_file(zpath) != info["sha256"]:
        return False, "the update zip doesn't match its signed SHA-256"
    return True, f"update {version} verified"


def verify_ready(root: Path | None = None, key_hex: str | None = None) -> tuple[bool, str]:
    """What launch.ps1 runs (with the version installed now) before it installs the staged update."""
    root = root or ROOT
    ready = _read_json(root / "data" / "updates" / "ready.json")
    if not isinstance(ready, dict) or not isinstance(ready.get("version"), str):
        return False, "no update is ready"
    if ready.get("zip") != f"{ready['version']}.zip":
        return False, "ready.json names a different zip"
    return verify_staged(root / "data" / "updates", ready["version"], key_hex)


def started(root: Path | None = None) -> None:
    """Tell launch.ps1 this version started (it waits for this file after installing an update)."""
    folder = (root or ROOT) / "data" / "updates"
    if folder.is_dir():
        with contextlib.suppress(OSError):
            (folder / f"ok-{VERSION}").write_text("ok\n", encoding="ascii")


def restart_command(root: Path, pids: list[int]) -> list[str]:
    """A PowerShell line that waits for these processes to end, then starts the app again with launch.ps1."""
    exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0",
                       "powershell.exe")
    launch = str(root / "installer" / "launch.ps1").replace("'", "''")
    script = (f"Wait-Process -Id {','.join(str(int(p)) for p in pids)} -Timeout 120 -ErrorAction SilentlyContinue; "
              f"& '{launch}'")
    return [exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-Command", script]


def spawn_restart(root: Path) -> None:
    # not DETACHED_PROCESS: Windows PowerShell with no console at all ends at once and runs nothing
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(restart_command(root, [os.getpid(), os.getppid()]), cwd=str(root), close_fds=True,  # noqa: S603
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=flags)


class Updater:
    """The daily check and download. ``db`` holds the two switches; everything else lives in data/updates/."""

    def __init__(self, db: Any = None, root: Path | None = None, key_hex: str | None = None,
                 now: Any = time.time) -> None:
        self.db, self.root, self.key_hex, self.now = db, Path(root or ROOT), key_hex, now
        self.folder = self.root / "data" / "updates"
        self._lock = asyncio.Lock()
        self._task: asyncio.Task[Any] | None = None

    # ------------------------------------------------------------------ switches and state
    def switch(self, key: str) -> bool:
        return self.db is None or (self.db.get_setting(key, "on") or "on") != "off"

    def set_switch(self, key: str, on: bool) -> None:
        if self.db is not None:
            self.db.set_setting(key, "on" if on else "off")
        if key == AUTO_KEY:
            self._mirror_auto()

    def _mirror_auto(self) -> None:
        """launch.ps1 can't read the database, so "install automatically: off" is also a file it can see."""
        if self.db is None or not self.folder.is_dir():  # the command line has no database: leave it as it is
            return
        marker = self.folder / "auto-off"
        if self.switch(AUTO_KEY):
            marker.unlink(missing_ok=True)
        else:
            marker.write_text("off\n", encoding="ascii")

    def test_feed(self) -> str | None:
        """A stand-in release list for testing, only while data/updates/TEST-FEED exists."""
        url = os.environ.get(TEST_FEED_ENV, "")
        return url if url and (self.folder / "TEST-FEED").is_file() else None

    def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        if parts.scheme == "https" and (parts.hostname or "") in HOSTS and parts.port in (None, 443):
            return True
        return self.test_feed() is not None and parts.scheme == "http" and parts.hostname == "127.0.0.1"

    def skipped(self) -> set[str]:
        got = _read_json(self.folder / "skipped.json", [])
        return {_norm(v) for v in (got if isinstance(got, list) else [got])}

    def state(self) -> dict[str, Any]:
        got = _read_json(self.folder / "state.json", {})
        return got if isinstance(got, dict) else {}

    def _save_state(self, **fields: Any) -> dict[str, Any]:
        self.folder.mkdir(parents=True, exist_ok=True)
        st = {**self.state(), **fields}
        _write_json(self.folder / "state.json", st)
        return st

    def status(self) -> dict[str, Any]:
        st = self.state()
        ready = _read_json(self.folder / "ready.json")
        ready_v = ready.get("version") if isinstance(ready, dict) and newer(ready.get("version"), VERSION) else None
        return {"current": VERSION, "one_click": one_click(self.root),
                "available": st.get("available") if newer(st.get("available"), VERSION) else None,
                "ready": ready_v,
                "needs_manual": st.get("needs_manual") if newer(st.get("needs_manual"), VERSION) else None,
                "page": st.get("page"), "error": st.get("error"), "checked": st.get("checked"),
                "settings": {"check": self.switch(CHECK_KEY), "auto_install": self.switch(AUTO_KEY)}}

    # ------------------------------------------------------------------ network
    async def _get(self, session: Any, url: str, accept: str = "application/octet-stream") -> Any:
        """The response for url after following redirects, each hop checked against the allowed hosts."""
        for _ in range(6):
            if not self.allowed(url):
                raise UpdateError(f"refused to contact {urlsplit(url).hostname or url}")
            resp = await session.get(url, allow_redirects=False, headers={"Accept": accept})
            if resp.status in (301, 302, 303, 307, 308):
                loc = resp.headers.get("Location", "")
                resp.release()
                url = urljoin(url, loc)
                continue
            if resp.status != 200:
                resp.release()
                raise UpdateError(f"HTTP {resp.status} from {urlsplit(url).hostname}")
            return resp
        raise UpdateError("too many redirects")

    async def _read(self, session: Any, url: str, limit: int, accept: str = "application/octet-stream") -> bytes:
        resp = await self._get(session, url, accept)
        data = bytearray()
        try:
            async for chunk in resp.content.iter_chunked(1 << 16):  # read() alone returns only what has arrived so far
                data += chunk
                if len(data) > limit:
                    raise UpdateError("answer too large")
        finally:
            resp.release()
        return bytes(data)

    async def _download(self, session: Any, url: str, dest: Path, size: int, sha: str) -> None:
        part = dest.with_name(dest.name + ".part")
        h, got = hashlib.sha256(), 0
        resp = await self._get(session, url)
        try:
            with open(part, "wb") as f:
                async for chunk in resp.content.iter_chunked(1 << 16):
                    got += len(chunk)
                    if got > size:
                        raise UpdateError("the update zip is larger than its signed size")
                    h.update(chunk)
                    f.write(chunk)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        finally:
            resp.release()
        if got != size or h.hexdigest() != sha:
            part.unlink(missing_ok=True)
            raise UpdateError("the update zip doesn't match its signed size" if got != size
                              else "the update zip doesn't match its signed SHA-256")
        os.replace(part, dest)

    # ------------------------------------------------------------------ check
    def due(self) -> bool:
        st = self.state()
        since = self.now() - float(st.get("checked") or 0)
        # below 0: the clock was ahead then, and waiting for that day could take years
        return not 0 <= since < (RETRY_S if st.get("cut_short") else DAY_S)

    async def check(self, force: bool = False) -> dict[str, Any]:
        """Look for a newer signed release and download it. At most once a day unless forced."""
        if not one_click(self.root):
            return self.status()
        if not force and (not self.switch(CHECK_KEY) or not self.due()):
            return self.status()
        if self._lock.locked():
            return self.status()
        async with self._lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            self._mirror_auto()
            cut_short = False
            import aiohttp

            try:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=DOWNLOAD_S, sock_read=120),
                                                 headers={"User-Agent": f"{NAME}-updater"}) as session:
                    await self._check(session)
            except (UpdateError, OSError, asyncio.TimeoutError, ValueError) as exc:
                cut_short = isinstance(exc, (aiohttp.ClientConnectionError, asyncio.TimeoutError))
                with contextlib.suppress(OSError):
                    self._save_state(error=str(exc) or type(exc).__name__)
            except Exception as exc:  # noqa: BLE001 - aiohttp's own errors: one line, tried again later
                cut_short = isinstance(exc, (aiohttp.ClientConnectionError, aiohttp.ClientPayloadError))
                with contextlib.suppress(OSError):
                    self._save_state(error=f"{type(exc).__name__}: {exc}"[:200])
            finally:
                try:
                    self._save_state(checked=self.now(), cut_short=cut_short)
                except OSError as exc:  # a full disk: say so, and the daily loop tries again tomorrow
                    log.warning("couldn't save the update check's state: %s", exc)
        return self.status()

    async def _check(self, session: Any) -> None:
        feed = self.test_feed() or FEED
        listing = json.loads(await self._read(session, feed, LIST_MAX, "application/vnd.github+json"))
        skipped, best = self.skipped(), None
        for rel in listing if isinstance(listing, list) else []:
            if not isinstance(rel, dict) or rel.get("draft"):
                continue
            assets = {a.get("name"): a.get("browser_download_url") for a in rel.get("assets") or []
                      if isinstance(a, dict) and isinstance(a.get("browser_download_url"), str)}
            tag = parse_version(rel.get("tag_name"))
            if (tag is None or "update.json" not in assets or "update.json.sig" not in assets
                    or not newer(rel.get("tag_name"), VERSION) or _norm(rel.get("tag_name")) in skipped):
                continue
            if best is None or tag > best[0]:
                best = (tag, rel, assets)
        if best is None:
            self._save_state(available=None, needs_manual=None, error=None)
            return
        _, rel, assets = best
        page = rel.get("html_url") if str(rel.get("html_url") or "").startswith(f"https://github.com/{REPO}/") else None
        data = await self._read(session, assets["update.json"], SMALL)
        sig = await self._read(session, assets["update.json.sig"], SMALL)
        info = read_signed(data, sig, self.key_hex)
        version = info["version"]
        if not newer(version, VERSION) or _norm(version) in skipped:
            self._save_state(available=None, needs_manual=None, error=None)
            return
        if info.get("min_from") and newer(info["min_from"], VERSION):
            self._save_state(available=None, needs_manual=version, page=page, error=None)
            return
        self._save_state(available=version, needs_manual=None, page=page, error=None)
        if self.status()["ready"] == version:
            return
        url = assets.get(info["zip"])
        if not url:
            raise UpdateError(f"the release has no {info['zip']}")
        free = shutil.disk_usage(self.folder).free
        if free < info["size"] * 4:
            raise UpdateError(f"not enough disk space for the update ({info['size'] * 4 // 1_000_000} MB needed)")
        for stale in ("ready.json", "approved"):  # a yes given to the version before is not a yes to this one
            (self.folder / stale).unlink(missing_ok=True)
        for old in self.folder.glob("*.zip"):
            old.unlink(missing_ok=True)
        await self._download(session, url, self.folder / f"{version}.zip", info["size"], info["sha256"])
        (self.folder / "update.json").write_bytes(data)
        (self.folder / "update.json.sig").write_bytes(sig)
        ok, why = verify_staged(self.folder, version, self.key_hex)
        if not ok:
            raise UpdateError(why)
        _write_json(self.folder / "ready.json", {"version": version, "zip": f"{version}.zip"})
        log.info("update %s downloaded; it installs the next time the app starts", version)

    def line(self) -> str:
        """The status in one line, for the command line."""
        st = self.status()
        if not st["one_click"]:
            return "Updates: only the one-click install updates itself."
        if st["ready"]:
            return f"Update {st['ready']} is ready; it installs the next time {NAME} starts."
        if st["needs_manual"]:
            return f"{NAME} {st['needs_manual']} is out; this version needs a manual update first."
        if st["error"]:
            return f"The last update check failed: {st['error']}"
        return f"{NAME} {VERSION} is up to date." if st["checked"] else f"{NAME} {VERSION}; not checked yet."

    # ------------------------------------------------------------------ the daily loop
    def start(self) -> None:
        if self._task is None and one_click(self.root):
            self._task = asyncio.get_running_loop().create_task(self._loop(), name="update-check")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
            self._task = None

    async def _loop(self) -> None:
        await asyncio.sleep(120)  # not while the app is starting
        while True:
            try:
                await self.check()
            except Exception:  # noqa: BLE001 - one bad check never ends the daily loop
                log.exception("the update check failed")
            await asyncio.sleep(3600)  # check() itself waits a day between real checks
