"""Startup self-check: each outside piece tried once at boot, OK / FAIL (with why) / off, logged and kept."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from types import SimpleNamespace

from basil.startupcheck import last_startup_check, run_startup_check


class Google:
    name = "google"

    def __init__(self, fail=False):
        self.fail = fail

    async def events(self, start, end):
        if self.fail:
            raise RuntimeError("invalid_grant: token expired")
        return [{"title": "Clerk call"}, {"title": "Lift"}]


class TTS:
    name = "kokoro"

    async def render(self, text):
        return SimpleNamespace(audio=b"x" * 4096, text=text)


class STT:
    async def transcribe(self, audio):
        assert audio[:4] == b"RIFF"  # a real WAV clip, no network
        return ""


class Push:
    last_ok, last_error, last_error_at = 0.0, "", 0.0

    def public_key(self):
        return "BPkey"

    def subscriptions(self):
        return [{"endpoint": "phone"}]


class Weather:
    enabled = True

    async def get(self):
        return {"available": True, "now": {"temp_f": 27.6, "label": "Light snow"}}


def basil(db, bus, clock, **over):  # type: ignore[no-untyped-def]
    db.set_setting("garmin.last_sync", json.dumps({"at": time.time() - 1800, "ok": True}))
    parts = {"db": db, "bus": bus, "clock": clock, "google": Google(), "tts": TTS(), "stt": STT(), "push": Push(),
             "weather": Weather(), "garmin_configured": lambda: True}
    parts.update(over)
    return SimpleNamespace(**parts)


async def test_all_ok_is_logged_and_kept(db, bus, clock, caplog) -> None:  # type: ignore[no-untyped-def]
    caplog.set_level(logging.INFO, "basil.startupcheck")
    report = await run_startup_check(basil(db, bus, clock))
    assert {c["key"]: c["status"] for c in report["checks"]} == {
        "google": "ok", "garmin": "ok", "voice": "ok", "whisper": "ok", "push": "ok", "weather": "ok"}
    assert report["summary"] == "6 of 6 OK at startup." and report["status"] == "ok"
    details = {c["key"]: c["detail"] for c in report["checks"]}
    assert details["google"] == "calendar read, 2 events in the next day"
    assert details["weather"] == "28°F, light snow" and details["voice"] == "kokoro rendered 4 KB"
    assert details["garmin"] == "synced 30 min ago"
    assert last_startup_check(db) == report
    assert sum("startup check:" in r.getMessage() for r in caplog.records) == 6


async def test_failures_say_why_and_demo_or_missing_pieces_are_off(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    class Hung:
        name = "kokoro"

        async def render(self, text):
            await asyncio.sleep(5)

    class NullSTT:
        pass

    db.set_setting("garmin.last_sync", "")
    b = basil(db, bus, clock, google=Google(fail=True), tts=Hung(), stt=NullSTT(),
              weather=SimpleNamespace(enabled=False))
    db.set_setting("garmin.last_sync", json.dumps({"at": time.time() - 600, "ok": False,
                                                    "error": "GarminConnectAuthenticationError: 401"}))
    report = await run_startup_check(b, timeout_s=0.2)
    got = {c["key"]: (c["status"], c["detail"]) for c in report["checks"]}
    assert got["google"] == ("fail", "RuntimeError: invalid_grant: token expired")
    assert got["voice"] == ("fail", "no answer in 0 s")
    assert got["whisper"][0] == "off" and got["weather"] == ("off", "no home coordinates set")
    assert got["garmin"] == ("fail", "last sync failed: GarminConnectAuthenticationError: 401")
    assert report["status"] == "bad" and report["summary"] == "Google, Garmin, Voice failed at startup."


async def test_never_a_fake_ok_for_demo_data(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    b = basil(db, bus, clock, google=SimpleNamespace(name="fixture"), tts=SimpleNamespace(name="browser"),
              garmin_configured=lambda: False)
    got = {c["key"]: (c["status"], c["detail"]) for c in (await run_startup_check(b))["checks"]}
    assert got["google"] == ("off", "demo calendar")
    assert got["voice"][0] == "off" and got["garmin"] == ("off", "not signed in")


async def test_push_without_phones_or_with_a_failing_send(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    class NoPhones(Push):
        def subscriptions(self):
            return []

    class Broken(Push):
        last_ok, last_error, last_error_at = 10.0, "push service answered 410", 20.0

    got = {c["key"]: c for c in (await run_startup_check(basil(db, bus, clock, push=NoPhones())))["checks"]}
    assert got["push"]["status"] == "off"
    got = {c["key"]: c for c in (await run_startup_check(basil(db, bus, clock, push=Broken())))["checks"]}
    assert got["push"]["status"] == "fail" and "410" in got["push"]["detail"]


async def test_a_cloud_voice_that_the_backup_covers_is_never_ok(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    class Cloud(TTS):
        name = "elevenlabs"

        def __init__(self, used=10, down=False, render_fails=False):
            async def subscription():
                if down:
                    raise TimeoutError()
                return {"character_count": used, "character_limit": 100}

            self.backend = SimpleNamespace(cloud=True, subscription=subscription)
            self.render_fails, self.last_error = render_fails, "an older hiccup"

        async def render(self, text):
            if self.render_fails:
                self.last_error = "RuntimeError: 500"
            return await super().render(text)

    async def voice(tts):  # type: ignore[no-untyped-def]
        report = await run_startup_check(basil(db, bus, clock, tts=tts))
        return next((c["status"], c["detail"]) for c in report["checks"] if c["key"] == "voice")

    assert (await voice(Cloud()))[0] == "ok"
    assert "didn't answer (TimeoutError)" in (await voice(Cloud(down=True)))[1]
    assert "out of credits" in (await voice(Cloud(used=100)))[1]
    status, detail = await voice(Cloud(render_fails=True))
    assert status == "fail" and "RuntimeError: 500" in detail
