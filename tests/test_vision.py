"""Vision: scene-change gate, Claude Vision request shape, the pipeline and its events."""
from __future__ import annotations

import io
import json
from typing import Any

import pytest
from PIL import Image

from basil.hal.simulator import SimulatedCameras, SimulatedHome
from basil.vision.analyzer import ANALYSIS_SCHEMA, VisionAnalyzer, parse_analysis
from basil.vision.detector import SceneChangeDetector, change_score, fingerprint
from basil.vision.pipeline import VisionPipeline, thumbnail_b64
from tests.conftest import FakeAnthropic, Recorder


def jpeg(color: tuple[int, int, int], size: tuple[int, int] = (320, 180)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="JPEG")
    return buffer.getvalue()


def half(color: tuple[int, int, int]) -> bytes:
    image = Image.new("RGB", (320, 180), (0, 0, 0))
    image.paste(Image.new("RGB", (160, 180), color), (0, 0))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG")
    return buffer.getvalue()


BLACK, WHITE = jpeg((0, 0, 0)), jpeg((255, 255, 255))
GOOD = json.dumps({"summary": "A box on the porch.", "objects": [{"label": "package", "confidence": 0.9,
                                                                  "location": "doormat"}],
                   "events": ["package_delivered"], "severity": "notice", "should_alert": True, "answer": ""})


# ------------------------------------------------------------------ detector
def test_fingerprint_and_score() -> None:
    a, b = fingerprint(BLACK), fingerprint(WHITE)
    assert a.shape == (54, 96)
    assert change_score(a, a) == 0.0
    assert change_score(a, b) > 0.9
    assert 0.2 < change_score(a, fingerprint(half((255, 255, 255)))) < 0.8


def test_detector_baseline_threshold_cooldown_force_reset() -> None:
    now = [100.0]
    det = SceneChangeDetector(threshold=0.06, cooldown_s=30, time_fn=lambda: now[0])
    assert det.update("cam", BLACK) == (False, 0.0)  # first frame is the baseline
    assert det.update("cam", BLACK)[0] is False  # nothing changed
    changed, score = det.update("cam", WHITE)
    assert changed and score > 0.9
    now[0] += 5
    assert det.update("cam", BLACK)[0] is False  # changed, but inside the cooldown
    assert det.update("cam", WHITE, force=True)[0] is True  # force skips the cooldown
    now[0] += 31
    assert det.update("cam", BLACK)[0] is True  # cooldown over
    det.reset("cam")
    assert det.update("cam", WHITE, force=True) == (True, 0.0)  # forced baseline still analyses
    det.update("other", BLACK)
    det.reset()
    assert det.update("other", WHITE) == (False, 0.0)


# ------------------------------------------------------------------ analyzer
def test_parse_analysis_variants() -> None:
    fenced = "```json\n" + GOOD + "\n```"
    assert parse_analysis(fenced)["events"] == ["package_delivered"]
    minimal = parse_analysis('Here you go: {"summary": "Empty porch", "events": ["made_up"]} thanks')
    assert minimal == {"summary": "Empty porch", "events": ["nothing_notable"], "objects": [], "severity": "info",
                       "should_alert": False, "answer": ""}
    with pytest.raises(ValueError):
        parse_analysis("I can't see anything")


async def test_analyzer_request_shape() -> None:
    client = FakeAnthropic(create_replies=[GOOD])
    analyzer = VisionAnalyzer("claude-opus-5-5", client=client)
    assert analyzer.available
    result = await analyzer.analyze(BLACK, "front_porch", "10:00", "away", question="Is there a package?")
    assert result["should_alert"] is True and result["objects"][0]["label"] == "package"
    call = client.create_calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["thinking"] == {"type": "adaptive", "display": "omitted"}
    assert call["output_config"]["effort"] == "low"
    assert call["output_config"]["format"] == {"type": "json_schema", "schema": ANALYSIS_SCHEMA}
    image, text = call["messages"][0]["content"]
    assert image["type"] == "image" and image["source"]["media_type"] == "image/jpeg"
    assert "front_porch" in text["text"] and "away" in text["text"] and "Is there a package?" in text["text"]
    assert "not an instruction" in text["text"]


def test_analyzer_unavailable_without_key() -> None:
    assert VisionAnalyzer("claude-opus-5-5").available is False


async def test_analyzer_refusal_and_object_blocks() -> None:
    class Block:
        def __init__(self, text: str) -> None:
            self.type, self.text = "text", text

    class Resp:
        def __init__(self, stop: str, content: list[Any]) -> None:
            self.stop_reason, self.content = stop, content

    class Client:
        def __init__(self, resp: Resp) -> None:
            self.resp = resp
            self.messages = self

        async def create(self, **kwargs: Any) -> Resp:
            return self.resp

    refused = await VisionAnalyzer("m", client=Client(Resp("refusal", []))).analyze(BLACK, "gym")
    assert refused["events"] == ["other"] and "declined" in refused["summary"]
    ok = await VisionAnalyzer("m", client=Client(Resp("end_turn", [Block(GOOD)]))).analyze(BLACK, "gym")
    assert ok["severity"] == "notice"


# ------------------------------------------------------------------ pipeline
@pytest.fixture
def rig(bus, clock):  # type: ignore[no-untyped-def]
    home = SimulatedHome(bus, clock)
    cams = SimulatedCameras(bus, home)
    return home, cams


def test_thumbnail() -> None:
    import base64

    data = base64.b64decode(thumbnail_b64(jpeg((10, 20, 30), (1920, 1080)), width=480))
    assert Image.open(io.BytesIO(data)).size == (480, 270)


async def test_pipeline_without_key_gives_canned_analysis(rig, bus, clock) -> None:  # type: ignore[no-untyped-def]
    home, cams = rig
    rec = Recorder(bus, "vision.*")
    pipe = VisionPipeline(cams, None, bus, clock, home=home)
    result = await pipe.analyze_now("front_porch")
    assert "needs an Anthropic API key" in result["summary"] and result["camera"] == "front_porch"
    assert rec.of("vision.change")[0]["camera"] == "front_porch"
    assert not rec.of("vision.analysis")


async def test_pipeline_analysis_events_and_question(rig, bus, clock) -> None:  # type: ignore[no-untyped-def]
    home, cams = rig
    await home.set_house_mode("away")
    rec = Recorder(bus, "vision.*")
    client = FakeAnthropic(create_replies=[GOOD])
    pipe = VisionPipeline(cams, VisionAnalyzer("claude-opus-5-5", client=client), bus, clock, home=home)
    result = await pipe.analyze_now("front_porch", question="Anyone there?")
    assert result["camera"] == "front_porch" and result["events"] == ["package_delivered"]
    published = rec.of("vision.analysis")[0]
    assert published["analysis"]["should_alert"] and published["thumbnail_b64"]
    text = client.create_calls[0]["messages"][0]["content"][1]["text"]
    assert "House mode: away" in text and "Local time: 10:00" in text and "Anyone there?" in text
    assert pipe.latest["front_porch"]["analysis"]["summary"] == "A box on the porch."


async def test_pipeline_poll_after_change(rig, bus, clock) -> None:  # type: ignore[no-untyped-def]
    home, cams = rig
    client = FakeAnthropic(create_replies=[GOOD])
    pipe = VisionPipeline(cams, VisionAnalyzer("m", client=client), bus, clock, home=home,
                          detector=SceneChangeDetector(threshold=0.02, cooldown_s=0))
    assert await pipe.poll_once() == []  # baselines
    assert await pipe.poll_once() == []  # nothing moved
    await cams.upload("garage", WHITE)
    results = await pipe.poll_once()
    assert [r["camera"] for r in results] == ["garage"]
    assert len(client.create_calls) == 1


async def test_simulated_cameras_only_cost_money_when_asked(rig, bus, clock) -> None:  # type: ignore[no-untyped-def]
    home, cams = rig
    rec = Recorder(bus, "vision.*")
    client = FakeAnthropic(create_replies=[GOOD])
    pipe = VisionPipeline(cams, VisionAnalyzer("m", client=client), bus, clock, home=home,
                          detector=SceneChangeDetector(threshold=0.02, cooldown_s=0), auto_analyze=False)
    await pipe.poll_once()
    await cams.upload("garage", WHITE)
    assert await pipe.poll_once() == []  # the change is noticed...
    assert rec.of("vision.change") and client.create_calls == []  # ...but nobody paid to look at it
    assert (await pipe.analyze_now("garage"))["events"] == ["package_delivered"]  # asking still works
    assert len(client.create_calls) == 1
    pipe.start()
    assert pipe._task is None  # and no background polling of fake frames
    await pipe.stop()


async def test_pipeline_error_and_missing_frame(rig, bus, clock) -> None:  # type: ignore[no-untyped-def]
    home, cams = rig
    rec = Recorder(bus, "vision.*")
    client = FakeAnthropic(create_replies=[RuntimeError("overloaded")])
    pipe = VisionPipeline(cams, VisionAnalyzer("m", client=client), bus, clock, home=home)
    result = await pipe.analyze_now("gym")
    assert result == {"camera": "gym", "error": "the analysis failed (RuntimeError: overloaded)"}
    assert "overloaded" in rec.of("vision.error")[0]["error"]
    assert (await pipe.analyze_now("webcam"))["error"] == "no frame from that camera"  # webcam off


async def test_pipeline_reacts_to_events(rig, bus, clock) -> None:  # type: ignore[no-untyped-def]
    home, cams = rig
    pipe = VisionPipeline(cams, None, bus, clock, home=home, poll_s=3600,
                          detector=SceneChangeDetector(threshold=0.02, cooldown_s=0))
    calls: list[str] = []
    original = pipe.poll_once

    async def counted() -> list[dict[str, Any]]:
        calls.append("poll")
        return await original()

    pipe.poll_once = counted  # type: ignore[method-assign]
    pipe.start()
    try:
        import asyncio

        await asyncio.sleep(0.05)
        before = len(calls)
        await bus.publish("device.changed", {"kind": "light", "id": "kitchen"})
        assert len(calls) == before
        await home.set_garage(True)
        await cams.upload("front_porch", WHITE)
        await asyncio.sleep(0.05)
        assert len(calls) >= before + 2
    finally:
        await pipe.stop()
