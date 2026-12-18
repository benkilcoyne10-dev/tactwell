"""The voice that can act ("Its still SO robotic I need something that can envelope emotion if
needed"): ElevenLabs' real-time model, handed on as WAV like Kokoro's, with Kokoro saying it when the cloud doesn't."""
from __future__ import annotations

import io
import wave
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from basil.voice.tts import ElevenLabsTTS, SpeechEngine, build_tts, without_delivery_tags


class Fake:
    """An engine that remembers what it was asked to say."""

    def __init__(self, name: str = "fake", tags: bool = False, fail: bool = False) -> None:
        self.name, self.supports_tags, self.fail, self.said = name, tags, fail, []

    async def synthesize(self, text: str) -> tuple[bytes, str]:
        self.said.append(text)
        if self.fail:
            raise RuntimeError("no internet")
        return b"RIFFwav", "audio/wav"


async def _server(handler: Any) -> TestServer:
    app = web.Application()
    app.router.add_post("/v1/text-to-speech/{voice}/stream", handler)
    server = TestServer(app)
    await server.start_server()
    return server


async def test_the_cloud_voice_comes_back_as_wav_the_desk_speaker_can_play() -> None:
    seen: dict[str, Any] = {}

    async def handler(request: web.Request) -> web.Response:
        seen.update(body=await request.json(), key=request.headers.get("xi-api-key"), query=dict(request.query))
        return web.Response(body=b"\x01\x00" * 2400 + b"\x07", content_type="audio/pcm")  # 0.1 s and a stray byte

    server = await _server(handler)
    try:
        tts = ElevenLabsTTS("key123", "voiceA", url=f"http://{server.host}:{server.port}"
                            "/v1/text-to-speech/{voice}/stream?output_format=pcm_24000")
        tts.speed = 1.6  # The user's setting, past what the service takes
        audio, mime = await tts.synthesize("[sighs] Very well, the user.")
        await tts._http().close()
    finally:
        await server.close()
    assert mime == "audio/wav" and seen["key"] == "key123" and seen["query"] == {"output_format": "pcm_24000"}
    assert seen["body"]["model_id"] == "eleven_v4_turbo" and seen["body"]["voice_settings"] == {"speed": 1.2}
    with wave.open(io.BytesIO(audio)) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()) == (24000, 1, 2, 2400)


async def test_a_refusal_is_an_error_so_the_fallback_speaks() -> None:
    async def handler(request: web.Request) -> web.Response:
        return web.json_response({"detail": {"status": "quota_exceeded"}}, status=401)

    server = await _server(handler)
    try:
        tts = ElevenLabsTTS("k", "v", url=f"http://{server.host}:{server.port}/v1/text-to-speech/{{voice}}/stream")
        with pytest.raises(RuntimeError, match="quota_exceeded"):
            await tts.synthesize("Hello")
        await tts._http().close()
    finally:
        await server.close()


def test_only_the_models_that_act_get_delivery_tags() -> None:
    assert ElevenLabsTTS("k", "v").supports_tags and ElevenLabsTTS("k", "v", "eleven_v3").supports_tags
    assert not ElevenLabsTTS("k", "v", "eleven_flash_v2_5").supports_tags
    assert not ElevenLabsTTS("k", "v", "eleven_multilingual_v2").supports_tags


def test_delivery_tags_come_out_and_ordinary_brackets_stay() -> None:
    assert without_delivery_tags("[sighs] Very well. [dry, amused] If you insist.") == "Very well. If you insist."
    assert without_delivery_tags("Chapters [4] and [5B] are due; see [Week 14].") == \
        "Chapters [4] and [5B] are due; see [Week 14]."


async def test_a_voice_that_acts_hears_the_tags_and_the_screen_never_shows_them() -> None:
    actor = Fake(tags=True)
    speech = await SpeechEngine(actor).render("[laughs] The air mattress won again, Basil reports.")
    assert actor.said == ["[laughs] The air mattress won again, Tactwell reports."]
    assert speech.text == "The air mattress won again, Tactwell reports."


async def test_a_voice_that_cant_act_is_never_given_a_tag_to_read_aloud() -> None:
    flat = Fake()
    await SpeechEngine(flat).render("[sighs] Very well, the user.")
    assert flat.said == ["Very well, the user."]


async def test_the_cloud_down_and_the_local_voice_says_it_without_the_tags() -> None:
    cloud, local = Fake("elevenlabs", tags=True, fail=True), Fake("kokoro")
    engine = SpeechEngine(cloud, local)
    speech = await engine.render("[sighs] Very well, the user.")
    assert local.said == ["Very well, the user."] and speech.spoken_text == "Very well, the user." and speech.audio
    assert "no internet" in (engine.last_error or "")


async def test_offline_the_cloud_voice_isnt_even_tried() -> None:
    """Dec 7 research (round 2): offline, each line sat through the cloud voice's timeout before the local voice
    said it. Offline mode now goes straight to the local voice; online, the cloud voice speaks as before."""
    cloud, local = Fake("elevenlabs", tags=True), Fake("piper")
    cloud.cloud = True  # type: ignore[attr-defined]
    offline = [True]
    engine = SpeechEngine(cloud, local)
    engine.offline_fn = lambda: offline[0]
    speech = await engine.render("[sighs] Kitchen light on.")
    assert cloud.said == [] and local.said == ["Kitchen light on."] and speech.audio
    offline[0] = False
    await engine.render("Kitchen light on.")
    assert cloud.said == ["Kitchen light on."]


def test_basil_offline_voice_piper_puts_piper_behind_the_cloud_voice(tmp_path) -> None:  # type: ignore[no-untyped-def]
    kokoro = tmp_path / "kokoro"
    kokoro.mkdir()
    (kokoro / "kokoro-v1.0.onnx").write_bytes(b"x")
    (kokoro / "voices-v1.0.bin").write_bytes(b"x")
    piper = tmp_path / "voice.onnx"
    piper.write_bytes(b"x")
    base = dict(tts_backend="elevenlabs", elevenlabs_api_key="k", elevenlabs_voice_id="v",
                elevenlabs_model="eleven_v4_turbo", piper_voice=str(piper), kokoro_voice="bm_lewis",
                kokoro_model=str(kokoro / "kokoro-v1.0.onnx"), kokoro_voices=str(kokoro / "voices-v1.0.bin"),
                kokoro_fast=False)
    assert build_tts(SimpleNamespace(**base)).fallback.name == "kokoro"  # as before
    assert build_tts(SimpleNamespace(offline_voice="piper", **base)).fallback.name == "piper"


def test_no_voice_picked_yet_means_no_cloud_voice() -> None:
    base = dict(tts_backend="elevenlabs", elevenlabs_api_key="k", elevenlabs_model="eleven_v4_turbo",
                piper_voice="p.onnx", kokoro_voice="bm_lewis")
    assert build_tts(SimpleNamespace(elevenlabs_voice_id="", **base)).name == "browser"
    assert build_tts(SimpleNamespace(elevenlabs_voice_id="v", **base)).name == "elevenlabs"


# ---------------------------------------------------------------- tone cues: to the voice, never to the screen
def _stream(pieces: list[str]) -> tuple[str, str]:
    from basil.voice.tts import DeliveryTagStream

    cues, shown, voiced = DeliveryTagStream(), "", ""
    for piece in pieces:
        s, v = cues.feed(piece)
        shown, voiced = shown + s, voiced + v
    rest = cues.rest()
    return shown + rest, voiced + rest


def test_a_cue_reaches_the_voice_and_not_the_screen() -> None:
    shown, voiced = _stream(["[amused] Well. The air mattress won again.", " [gentle] Two more nights, the user."])
    assert shown.strip() == "Well. The air mattress won again. Two more nights, the user."
    assert voiced == "[amused] Well. The air mattress won again. [gentle] Two more nights, the user."


def test_a_cue_that_arrives_in_halves_is_still_one_cue() -> None:
    shown, voiced = _stream(["Done. ", "[am", "used] The", " truck is booked."])
    assert shown == "Done. The truck is booked." and voiced == "Done. [amused] The truck is booked."


def test_ordinary_brackets_and_an_unfinished_one_are_just_text() -> None:
    for said in (["Chapters [4] and [5B] are due."], ["See [Week 14] ", "for the outline."], ["It ends on a [dry"],
                 ["A list: [", "x] done"]):
        shown, voiced = _stream(said)
        assert shown == voiced == "".join(said)


def test_basil_is_only_told_to_act_when_his_voice_can() -> None:
    from basil.brain.persona import build_system_prompt
    from basil.voice.tts import voice_acts

    assert "[amused]" in build_system_prompt("the user", acting_voice=True)
    assert "[amused]" not in build_system_prompt("the user")
    on = SimpleNamespace(tts_backend="elevenlabs", elevenlabs_api_key="k", elevenlabs_voice_id="v",
                         elevenlabs_model="eleven_v4_turbo")
    assert voice_acts(on)
    assert not voice_acts(SimpleNamespace(**{**vars(on), "tts_backend": "kokoro"}))
    assert not voice_acts(SimpleNamespace(**{**vars(on), "elevenlabs_model": "eleven_flash_v2_5"}))
    assert not voice_acts(SimpleNamespace(**{**vars(on), "elevenlabs_voice_id": ""}))


# ---------------------------------------------------------------- stored lines: The user's own takes, from this PC
def _bank(tmp_path: Any) -> Any:
    import json

    from basil.voice.tts import LineBank

    (tmp_path / "en").mkdir()
    (tmp_path / "es").mkdir()
    (tmp_path / "en" / "wake.wav").write_bytes(b"RIFFen-wake")
    (tmp_path / "es" / "wake.wav").write_bytes(b"RIFFes-wake")
    (tmp_path / "lines.json").write_text(json.dumps({"voice_id": "fred", "lines": [
        {"slot": "wake", "lang": "en", "text": "Yes, sir. I'm listening.", "file": "en/wake.wav"},
        {"slot": "wake", "lang": "es", "text": "Sí, señor. Lo escucho.", "file": "es/wake.wav"},
        {"slot": "task_done", "lang": "en", "text": "Done. Is there anything else you need?", "file": "en/gone.wav"},
    ]}, ensure_ascii=False), encoding="utf-8")
    return LineBank(tmp_path)


async def test_a_stored_line_plays_from_this_pc_and_the_cloud_is_never_asked(tmp_path: Any) -> None:
    cloud = Fake("elevenlabs", tags=True)
    engine = SpeechEngine(cloud)
    engine.lines = _bank(tmp_path)
    speech = await engine.render("Yes, sir. I'm listening.")
    assert speech.audio == b"RIFFen-wake" and speech.mime == "audio/wav" and cloud.said == []
    assert (await engine.render("[warm] Yes, sir - I'm listening")).audio == b"RIFFen-wake"  # the words decide
    assert (await engine.render("Sí, señor. Lo escucho.")).audio == b"RIFFes-wake"
    await engine.render("Yes, sir. I'm listening to the radio.")  # any other sentence is spoken live
    assert cloud.said == ["Yes, sir. I'm listening to the radio."]


def test_the_bank_knows_its_lines_and_skips_a_missing_recording(tmp_path: Any) -> None:
    bank = _bank(tmp_path)
    assert bank.text("wake") == "Yes, sir. I'm listening." and bank.text("wake", "es") == "Sí, señor. Lo escucho."
    assert bank.text("task_done") == "" and bank.find("Done. Is there anything else you need?") is None
    assert bank.text("quiet_hours") == ""


def test_stored_lines_only_in_the_voice_they_were_recorded_in(tmp_path: Any) -> None:
    _bank(tmp_path)
    base = dict(tts_backend="elevenlabs", elevenlabs_api_key="k", elevenlabs_model="eleven_v4_turbo",
                piper_voice="p.onnx", kokoro_voice="bm_lewis", voice_lines=str(tmp_path))
    assert build_tts(SimpleNamespace(elevenlabs_voice_id="fred", **base)).lines is not None
    assert build_tts(SimpleNamespace(elevenlabs_voice_id="someone-else", **base)).lines is None
    assert build_tts(SimpleNamespace(**{**base, "tts_backend": "browser"}, elevenlabs_voice_id="fred")).lines is None
