"""Signed updates (updates.py): edges the other tests left open.

The once-a-day rule at its boundary, size limits on what is read, which update.json fields are refused, the
verify answers, redirects, early returns from check(), clearing stale state, the status line, and the daily loop.
Everything runs against an in-memory stand-in for the web; nothing is contacted.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("cryptography")  # the Intel Mac package leaves it out on purpose

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from basil import updates
from basil.release import VERSION

KEY = Ed25519PrivateKey.generate()
KEY_HEX = KEY.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
ZIP = b"PK\x05\x06" + bytes(18)
BASE = "https://github.com/placeholder-owner/placeholder-repo/releases/download"


def signed(version: str = "0.9.0", **over: Any) -> tuple[bytes, bytes]:
    info = {"version": version, "zip": "app.zip", "size": len(ZIP), "sha256": hashlib.sha256(ZIP).hexdigest(),
            **over}
    data = json.dumps(info).encode()
    return data, KEY.sign(data)


class Content:
    def __init__(self, body: bytes) -> None:
        self.body = body

    async def iter_chunked(self, n: int) -> Any:
        for i in range(0, len(self.body), n):
            yield self.body[i:i + n]


class Resp:
    def __init__(self, status: int, body: bytes = b"", location: str = "") -> None:
        self.status = status
        self.headers = {"Location": location} if location else {}
        self.content = Content(body)
        self.released = False

    def release(self) -> None:
        self.released = True


class Session:
    def __init__(self, routes: dict[str, Resp]) -> None:
        self.routes = routes
        self.asked: list[str] = []

    async def get(self, url: str, allow_redirects: bool = True, headers: Any = None) -> Resp:
        self.asked.append(url)
        return self.routes.get(url) or Resp(404)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "runtime").mkdir()
    (tmp_path / "MANIFEST.sha256").write_text("", encoding="ascii")
    (tmp_path / "data" / "updates").mkdir(parents=True)
    return tmp_path


class Switches:
    def __init__(self, **values: str) -> None:
        self.values = dict(values)

    def get_setting(self, key: str, default: str = "") -> str:
        return self.values.get(key, default)

    def set_setting(self, key: str, value: str) -> None:
        self.values[key] = value


def _listing(tag: str = "v0.9.0") -> list[dict[str, Any]]:
    return [{"tag_name": tag, "draft": False, "html_url": "https://example.invalid/",
             "assets": [{"name": n, "browser_download_url": f"{BASE}/{tag}/{n}"}
                        for n in ("update.json", "update.json.sig", "app.zip")]}]


# ------------------------------------------------------------------ the once-a-day rule
def test_a_check_is_due_after_exactly_a_day_and_when_never_checked(root: Path) -> None:
    t = [100_000.0]
    u = updates.Updater(root=root, now=lambda: t[0])
    u._save_state(checked=100_000.0)
    t[0] += 86_399
    assert not u.due()
    t[0] += 1
    assert u.due()
    fresh = updates.Updater(root=root / "elsewhere", now=lambda: 86_400.0)
    assert fresh.due()


# ------------------------------------------------------------------ what is read, and how much
async def test_read_accepts_exactly_the_limit_and_releases_the_answer(root: Path) -> None:
    u = updates.Updater(root=root)
    resp = Resp(200, b"x" * 10)
    got = await u._read(Session({f"{BASE}/a": resp}), f"{BASE}/a", 10)
    assert got == b"x" * 10 and resp.released
    big = Resp(200, b"x" * 11)
    with pytest.raises(updates.UpdateError, match="too large"):
        await u._read(Session({f"{BASE}/a": big}), f"{BASE}/a", 10)
    assert big.released


async def test_update_json_over_64_kib_is_refused(root: Path) -> None:
    u = updates.Updater(root=root, key_hex=KEY_HEX)
    data = b" " * (64 * 1024 + 100)
    routes = {updates.FEED: Resp(200, json.dumps(_listing()).encode()),
              f"{BASE}/v0.9.0/update.json": Resp(200, data),
              f"{BASE}/v0.9.0/update.json.sig": Resp(200, KEY.sign(data))}
    with pytest.raises(updates.UpdateError, match="too large"):
        await u._check(Session(routes))


async def test_a_release_list_over_4_mib_is_refused(root: Path) -> None:
    u = updates.Updater(root=root, key_hex=KEY_HEX)
    listing = b"[" + b" " * (4 * 1024 * 1024) + b"]"
    with pytest.raises(updates.UpdateError, match="too large"):
        await u._check(Session({updates.FEED: Resp(200, listing)}))


async def test_redirects_are_followed_for_each_moved_code(root: Path) -> None:
    u = updates.Updater(root=root)
    for code in (301, 302, 303, 307, 308):
        routes = {f"{BASE}/from": Resp(code, location=f"{BASE}/to"), f"{BASE}/to": Resp(200, b"ok")}
        assert await u._read(Session(routes), f"{BASE}/from", 10) == b"ok", code


# ------------------------------------------------------------------ update.json fields
def test_update_json_fields_that_are_refused_and_the_smallest_size_allowed() -> None:
    for over in ({"zip": "../evil.zip"}, {"zip": "evil.exe"}, {"size": "10"}, {"size": True}, {"size": 0}):
        data, sig = signed(**over)
        with pytest.raises(updates.UpdateError):
            updates.read_signed(data, sig, KEY_HEX)
    data, sig = signed(size=1)
    assert updates.read_signed(data, sig, KEY_HEX)["size"] == 1


def test_one_click_needs_both_marks(tmp_path: Path) -> None:
    (tmp_path / "runtime").mkdir()
    assert not updates.one_click(tmp_path)
    (tmp_path / "MANIFEST.sha256").write_text("", encoding="ascii")
    assert updates.one_click(tmp_path)


def test_verify_staged_answers(root: Path) -> None:
    folder = root / "data" / "updates"
    data, sig = signed()
    (folder / "update.json").write_bytes(data)
    (folder / "update.json.sig").write_bytes(b"\0" * 64)
    assert updates.verify_staged(folder, "0.9.0", KEY_HEX) == (False, "update signature is not valid")
    (folder / "update.json.sig").write_bytes(sig)
    assert updates.verify_staged(folder, "0.9.0", KEY_HEX) == (False, "the update zip is missing or the wrong size")
    (folder / "0.9.0.zip").write_bytes(ZIP)
    assert updates.verify_staged(folder, "0.9.0", KEY_HEX) == (True, "update 0.9.0 verified")


def test_spawn_restart_starts_the_restart_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[list[str]] = []

    def popen(cmd: list[str], **_k: Any) -> None:
        started.append(cmd)

    monkeypatch.setattr(updates.subprocess, "Popen", popen)
    updates.spawn_restart(tmp_path)
    assert len(started) == 1 and started[0][-2] == "-Command" and "launch.ps1" in started[0][-1]


@pytest.mark.real_powershell  # its launch.ps1 is this test's own one line, in tmp_path
@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
def test_restart_really_runs_launch_ps1(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "it's here"
    (root / "installer").mkdir(parents=True)
    (root / "installer" / "launch.ps1").write_text("Set-Content (Join-Path $PSScriptRoot 'ran.txt') ran", encoding="ascii")
    with monkeypatch.context() as m:  # processes that are gone already
        m.setattr(updates.os, "getpid", lambda: 999_999_996)
        m.setattr(updates.os, "getppid", lambda: 999_999_992)
        updates.spawn_restart(root)
    ran, end = root / "installer" / "ran.txt", time.monotonic() + 60
    while not ran.exists() and time.monotonic() < end:
        time.sleep(0.2)
    assert ran.exists()


# ------------------------------------------------------------------ check() and its state
async def test_check_returns_the_status_when_it_does_not_run(root: Path, tmp_path: Path) -> None:
    plain = updates.Updater(root=tmp_path / "source-install")
    assert (await plain.check())["current"] == VERSION
    off = updates.Updater(Switches(**{updates.CHECK_KEY: "off"}), root=root)
    assert (await off.check())["settings"]["check"] is False
    busy = updates.Updater(root=root)
    async with busy._lock:
        assert (await busy.check(force=True))["current"] == VERSION


async def test_an_unexpected_error_is_kept_short(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def boom(self: Any, session: Any) -> None:
        raise RuntimeError("boom " * 100)

    monkeypatch.setattr(updates.Updater, "_check", boom)
    u = updates.Updater(root=root)
    await u.check(force=True)
    error = u.state()["error"]
    assert error.startswith("RuntimeError: boom") and len(error) == 200


async def test_nothing_new_clears_what_an_earlier_check_said(root: Path) -> None:
    u = updates.Updater(root=root, key_hex=KEY_HEX)
    u._save_state(available="0.8.0", needs_manual="0.8.0", error="old")
    await u._check(Session({updates.FEED: Resp(200, b"[]")}))
    st = u.state()
    assert (st["available"], st["needs_manual"], st["error"]) == (None, None, None)


async def test_a_signed_version_the_user_skipped_clears_the_state(root: Path) -> None:
    u = updates.Updater(root=root, key_hex=KEY_HEX)
    (root / "data" / "updates" / "skipped.json").write_text('["0.9.0"]', encoding="utf-8")
    u._save_state(available="0.8.0", error="old")
    data, sig = signed("0.9.0")
    routes = {updates.FEED: Resp(200, json.dumps(_listing("v0.9.1")).encode()),
              f"{BASE}/v0.9.1/update.json": Resp(200, data), f"{BASE}/v0.9.1/update.json.sig": Resp(200, sig)}
    await u._check(Session(routes))
    st = u.state()
    assert (st["available"], st["error"]) == (None, None)
    assert not (root / "data" / "updates" / "0.9.0.zip").exists()


def test_the_status_line_for_each_state(root: Path, tmp_path: Path) -> None:
    assert updates.Updater(root=tmp_path / "src").line() == "Updates: only the one-click install updates itself."
    u = updates.Updater(root=root)
    assert u.line().endswith("not checked yet.")
    u._save_state(checked=1.0)
    assert u.line().endswith(f"{VERSION} is up to date.")
    u._save_state(error="HTTP 500 from api.github.com")
    assert u.line() == "The last update check failed: HTTP 500 from api.github.com"
    u._save_state(needs_manual="0.9.0")
    assert "0.9.0 is out; this version needs a manual update first." in u.line()
    (root / "data" / "updates" / "ready.json").write_text('{"version": "0.9.0", "zip": "0.9.0.zip"}',
                                                           encoding="utf-8")
    assert u.line().startswith("Update 0.9.0 is ready")


# ------------------------------------------------------------------ the daily loop
async def test_start_only_for_the_one_click_install_and_stop_cancels(root: Path, tmp_path: Path,
                                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    plain = updates.Updater(root=tmp_path / "src")
    plain.start()
    assert plain._task is None
    gate = asyncio.Event()

    async def forever(self: Any) -> None:
        await gate.wait()

    monkeypatch.setattr(updates.Updater, "_loop", forever)
    u = updates.Updater(root=root)
    u.start()
    task = u._task
    assert task is not None
    stopper = asyncio.ensure_future(u.stop())
    done, _ = await asyncio.wait({stopper}, timeout=5)
    if not done:  # stop() never cancelled the loop: clean up, then fail
        stopper.cancel()
        await asyncio.gather(stopper, task, return_exceptions=True)
        pytest.fail("stop() did not end the daily loop")
    assert task.cancelled() and u._task is None


async def test_the_loop_waits_two_minutes_before_its_first_check(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []
    checks: list[int] = []

    class Stop(Exception):
        pass

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) > 1:
            raise Stop

    async def fake_check(self: Any, force: bool = False) -> dict[str, Any]:
        checks.append(len(waits))
        return {}

    monkeypatch.setattr(updates.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(updates.Updater, "check", fake_check)
    with pytest.raises(Stop):
        await updates.Updater(root=root)._loop()
    assert waits == [120, 3600] and checks == [1]
