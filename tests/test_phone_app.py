"""The Basil phone app's side of Basil: a WAV in, the words heard, the reply and its audio out; and the APK."""
from __future__ import annotations

import base64
from types import SimpleNamespace
from typing import Any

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
