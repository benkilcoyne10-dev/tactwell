"""The Basil phone app's side of Basil: a WAV in, the words heard, the reply and its audio out; and the APK."""
from __future__ import annotations

import base64
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil.app import BasilApp
from basil.server import create_app
from tests.conftest import FakeAnthropic, text_message


class STT:
    def __init__(self, text: str) -> None:
        self.text = text

    async def transcribe(self, audio: bytes) -> str:
        return self.text


async def make(settings, clock, heard: str, reply: str):  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(script=[text_message(reply), text_message(reply)]), clock=clock,
                     background=False, mcp_config={})
    await basil.start()
    basil.voice.stt = STT(heard)

    async def render(text: str) -> Any:
        return SimpleNamespace(text=text, spoken_text=text, audio=b"RIFF....WAVEfmt fake", mime="audio/wav")

    basil.tts.render = render  # type: ignore[method-assign]
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    return basil, client


async def test_a_question_comes_back_as_words_and_audio(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil, client = await make(settings, clock, "Hey Basil, how's my day looking?", "Quiet until the 5:33.")
    played: list[Any] = []
    basil.bus.subscribe("speaker.play", lambda e: played.append(e))
    try:
        resp = await client.post("/api/voice/phone?client=android-test", data=b"RIFFfakewav",
                                 headers={"Content-Type": "audio/wav"})
        out = await resp.json()
        assert resp.status == 200 and out["handled_by"] == "brain"
        assert out["heard"].startswith("Hey Tactwell") and out["reply"] == "Quiet until the 5:33."
        assert base64.b64decode(out["audio_b64"]).startswith(b"RIFF") and out["mime"] == "audio/wav"
        assert played == []  # the phone plays it; nothing plays on the HUDs
        again = await (await client.post("/api/voice/phone", data=b"RIFFfakewav")).json()
        assert again["handled_by"] == "ignored"  # the same words a moment later are a second copy
        assert (await client.post("/api/voice/phone", data=b"")).status == 400
    finally:
        await client.close()
        await basil.stop()


async def test_the_reply_streams_as_clips(settings, clock) -> None:  # type: ignore[no-untyped-def]
    import json

    basil, client = await make(settings, clock, "Hey Basil, quick one: am I on time?", "Plenty of time. Boarding's at five.")
    played: list[Any] = []
    basil.bus.subscribe("speaker.play", lambda e: played.append(e))
    try:
        resp = await client.post("/api/voice/phone/stream?client=android-test", data=b"RIFFfakewav")
        assert resp.status == 200 and resp.headers["Content-Type"].startswith("application/x-ndjson")
        lines = [json.loads(line) for line in (await resp.text()).splitlines() if line.strip()]
        kinds = [x["type"] for x in lines]
        assert kinds[0] == "heard" and kinds[-1] == "done" and "clip" in kinds
        assert lines[0]["text"].startswith("Hey Tactwell")
        clip = next(x for x in lines if x["type"] == "clip")
        assert base64.b64decode(clip["audio_b64"]).startswith(b"RIFF")
        assert lines[-1]["reply"] == "Plenty of time. Boarding's at five." and lines[-1]["handled_by"] == "brain"
        assert played == []  # streamed to the phone only
        dup = [json.loads(x) for x in (await (await client.post("/api/voice/phone/stream", data=b"RIFFfakewav")).text()).splitlines() if x]
        assert dup == [{"type": "done", "heard": "Hey Tactwell, quick one: am I on time?", "reply": "", "handled_by": "ignored"}]
    finally:
        await client.close()
        await basil.stop()


async def test_the_app_download(settings, clock, monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    import basil.server as server_mod

    monkeypatch.setattr(server_mod, "DIST_APK", tmp_path / "dist" / "basil-android.apk")  # not the real build
    basil, client = await make(settings, clock, "x", "y")
    try:
        assert (await client.get("/download/basil-android.apk")).status == 404  # not built yet
        apk = settings.data_dir / "android" / "basil-android.apk"
        apk.parent.mkdir(parents=True, exist_ok=True)
        apk.write_bytes(b"PK\x03\x04 fake apk")
        resp = await client.get("/download/basil-android.apk")
        assert resp.status == 200 and resp.headers["Content-Type"] == "application/vnd.android.package-archive"
        assert (await resp.read()).startswith(b"PK")
    finally:
        await client.close()
        await basil.stop()


async def test_the_first_clip_starts_with_silence_and_keeps_every_word(settings, clock) -> None:  # type: ignore[no-untyped-def]
    """Dec 11, "First half of his first sentence is cut off a lot": the station's EMEET wakes on the clip's own first
    samples. The first clip now leads with silence, and the speech after it is all there."""
    import json

    import numpy as np

    from basil.voice.audio import COLD_LEAD_S, pcm_to_wav, wav_to_pcm

    speech = np.full(2400, 0.5, np.float32)  # 0.1 s of "voice" at 24 kHz, loud from its very first sample
    basil, client = await make(settings, clock, "Hey Basil, am I on time?", "Plenty of time.")

    async def render(text: str) -> Any:
        return SimpleNamespace(text=text, spoken_text=text, audio=pcm_to_wav(speech, 24000), mime="audio/wav")

    basil.tts.render = render  # type: ignore[method-assign]
    try:
        resp = await client.post("/api/voice/phone/stream?client=android-test", data=b"RIFFfakewav")
        clip = next(json.loads(x) for x in (await resp.text()).splitlines() if '"clip"' in x)
        samples, rate = wav_to_pcm(base64.b64decode(clip["audio_b64"]))
        lead = int(COLD_LEAD_S * rate)
        assert rate == 24000 and not samples[:lead].any()  # silence while the speaker wakes
        assert np.allclose(samples[lead:], speech, atol=1e-4)  # then every sample of the words, none trimmed
    finally:
        await client.close()
        await basil.stop()


async def test_discreet_mode_sends_words_and_silence_to_the_phone(settings, clock) -> None:  # type: ignore[no-untyped-def]
    import json

    from basil.cos.discreet import SILENCE

    basil, client = await make(settings, clock, "Hey Basil, am I on time?", "Plenty of time.")
    pushed: list[tuple[str, dict[str, Any]]] = []

    async def push(title: str, body: str, **kw: Any) -> int:
        pushed.append((body, kw))
        return 1

    basil.push.send = push  # type: ignore[method-assign]
    await basil.discreet.set(True, "hud")
    try:
        resp = await client.post("/api/voice/phone/stream?client=android-test", data=b"RIFFfakewav")
        lines = [json.loads(line) for line in (await resp.text()).splitlines() if line.strip()]
        clips = [base64.b64decode(x["audio_b64"]) for x in lines if x["type"] == "clip"]
        assert clips and all(b"fake" not in c and len(c) >= len(SILENCE) for c in clips)
        assert lines[-1]["reply"] == "Plenty of time."
        assert [(b, k["silent"]) for b, k in pushed] == [("Plenty of time.", True)]
        # a wall station is at home, not in public with him: it still talks
        basil.voice.stt = STT("Hey Basil, what about tomorrow?")
        resp = await client.post("/api/voice/phone/stream?station=tablet", data=b"RIFFfakewav")
        said = [base64.b64decode(json.loads(x)["audio_b64"]) for x in (await resp.text()).splitlines() if '"clip"' in x]
        assert said and b"fake" in said[0] and len(pushed) == 1
    finally:
        await client.close()
        await basil.stop()


@pytest.mark.parametrize("route", ["/api/voice/phone", "/api/voice/phone/stream"])
async def test_a_station_answered_through_the_app_is_where_he_was_last_heard(settings, clock, route) -> None:  # type: ignore[no-untyped-def]
    basil, client = await make(settings, clock, "Hey Basil, am I on time?", "Plenty of time.")
    try:
        await (await client.post(route, data=b"RIFFfakewav")).text()
        assert basil.stations.active() == ""  # the phone in his pocket is not a station
        basil.voice.stt = STT("Hey Basil, what about tomorrow?")
        await (await client.post(f"{route}?station=tablet", data=b"RIFFfakewav")).text()
        assert basil.stations.active() == "tablet"
    finally:
        await client.close()
        await basil.stop()
