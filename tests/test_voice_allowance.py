"""Systems says how much of the cloud voice's month is used and when it would run out."""
from datetime import date, datetime

from aiohttp import web
from aiohttp.test_utils import TestServer

from basil.voice.allowance import CreditSaver, describe, forecast, systems_line
from basil.voice.tts import BrowserTTS, ElevenLabsTTS, SpeechEngine

RESET = datetime(2026, 12, 29, 12).timestamp()
TODAY = date(2026, 12, 11)


def test_recent_rate_beats_the_cycle_average() -> None:
    busy = forecast(107_780, 131_000, RESET, {"2026-12-11": 107_780}, TODAY)
    assert busy["per_day"] == 8982 and busy["runs_out"] == date(2026, 12, 13)
    calm = forecast(107_780, 131_000, RESET, {"2026-12-09": 106_780}, TODAY)
    assert calm["per_day"] == 500 and calm["runs_out"] is None


def test_the_line_warns_only_when_it_would_run_out_first() -> None:
    bad = describe(forecast(107_780, 131_000, RESET, {}, TODAY), 0.5)
    assert not bad["ok"] and bad["error"] == "runs out about Dec 13, renews Dec 29" and "0.50 a character" in bad["detail"]
    assert describe(forecast(0, 131_000, RESET, {}, TODAY), None)["ok"]


async def test_asked_once_an_hour_and_nothing_when_refused(db) -> None:  # type: ignore[no-untyped-def]
    class Tts(ElevenLabsTTS):
        calls = 0

        async def subscription(self):  # type: ignore[no-untyped-def]
            self.calls += 1
            return {"character_count": 10, "character_limit": 100, "next_character_count_reset_unix": RESET}

    engine = SpeechEngine(Tts("k", "v"))
    assert (await systems_line(engine, db))["detail"].startswith("10 of 100 credits")
    await systems_line(engine, db)
    assert engine.backend.calls == 1

    class Refused(ElevenLabsTTS):
        async def subscription(self):  # type: ignore[no-untyped-def]
            raise RuntimeError("401")

    assert await systems_line(SpeechEngine(Refused("k", "v")), db) is None
    assert await systems_line(SpeechEngine(object()), db) is None


async def test_cost_header_is_counted() -> None:
    async def say(request):  # type: ignore[no-untyped-def]
        return web.Response(body=b"RIFFx", headers={"character-cost": "3"})

    app = web.Application()
    app.router.add_post("/{voice}", say)
    async with TestServer(app) as server:
        tts = ElevenLabsTTS("k", "v", url=f"http://{server.host}:{server.port}/{{voice}}")
        await tts.synthesize("Hello.")
        assert (tts.chars, tts.credits) == (6, 3)
        await tts._own.close()


async def test_short_confirmations_go_local_when_credits_are_short(db) -> None:  # type: ignore[no-untyped-def]
    said: dict[str, list[str]] = {"cloud": [], "local": []}

    class Voice:
        def __init__(self, name: str, cloud: bool = False) -> None:
            self.name, self.cloud = name, cloud

        async def synthesize(self, text):  # type: ignore[no-untyped-def]
            said["cloud" if self.cloud else "local"].append(text)
            return b"RIFF", "audio/wav"

    class Cloud(Voice):
        backend_used = 100

        async def subscription(self):  # type: ignore[no-untyped-def]
            return {"character_count": self.backend_used, "character_limit": 101,
                    "next_character_count_reset_unix": datetime.now().timestamp() + 20 * 86400}

    engine = SpeechEngine(Cloud("elevenlabs", cloud=True), Voice("kokoro"))
    engine.saver = CreditSaver(engine, db)
    await engine.render("Done.")  # nothing known yet: cloud, and the check starts behind it
    await engine.saver.task
    for line in ("Done.", "Timer set for five minutes.", "Done. Shall I lock it too?", "Rain after three, so run now."):
        await engine.render(line)
    assert said["local"] == ["Done.", "Timer set for five minutes."] and len(said["cloud"]) == 3
    engine.fallback = BrowserTTS()  # no local voice: stay with the cloud one rather than the screen's
    await engine.render("Done.")
    assert said["cloud"][-1] == "Done."
    calm = SpeechEngine(Cloud("elevenlabs", cloud=True), Voice("kokoro"))
    calm.backend.backend_used = 0
    calm.saver = CreditSaver(calm, db)
    await calm.render("Done.")
    await calm.saver.task
    assert calm.saver.on is False
