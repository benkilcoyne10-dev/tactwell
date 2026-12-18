"""Poll cameras, detect scene changes, analyse changed frames and publish the results."""
from __future__ import annotations

import asyncio
import base64
import io
import logging
import time
from typing import Any

from PIL import Image

from ..clock import Clock
from ..events import Event, EventBus
from ..hal.base import CameraProvider
from .analyzer import VisionAnalyzer
from .detector import SceneChangeDetector

log = logging.getLogger(__name__)


def thumbnail_b64(jpeg: bytes, width: int = 480) -> str:
    image = Image.open(io.BytesIO(jpeg)).convert("RGB")
    image.thumbnail((width, width))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=70)
    return base64.b64encode(buffer.getvalue()).decode()


class VisionPipeline:
    def __init__(self, cameras: CameraProvider, analyzer: VisionAnalyzer | None, bus: EventBus, clock: Clock,
                 detector: SceneChangeDetector | None = None, poll_s: float = 2.0, home: Any = None,
                 auto_analyze: bool = True) -> None:
        self.cameras = cameras
        self.analyzer = analyzer
        self.bus = bus
        self.clock = clock
        self.detector = detector or SceneChangeDetector()
        self.poll_s = poll_s
        self.home = home
        # False: watch for changes but only pay for an analysis when someone asks (simulated cameras)
        self.auto_analyze = auto_analyze
        self.latest: dict[str, dict[str, Any]] = {}
        self._task: asyncio.Task[Any] | None = None
        self._lock = asyncio.Lock()
        self._unsubs: list[Any] = []

    async def _mode(self) -> str:
        if self.home is None:
            return "home"
        try:
            return (await self.home.get_state()).get("mode", "home")
        except Exception:  # noqa: BLE001
            return "home"

    async def check_camera(self, camera: str, force: bool = False, question: str | None = None) -> dict[str, Any] | None:
        self.latest.get(camera, {}).pop("error", None)
        frame = await self.cameras.get_frame(camera)
        if frame is None:
            return None
        changed, score = await asyncio.to_thread(self.detector.update, camera, frame, force=force)  # decodes the image
        entry = self.latest.setdefault(camera, {})
        entry.update(camera=camera, frame_ts=time.time(), score=score)
        if not changed:
            return None
        await self.bus.publish("vision.change", {"camera": camera, "score": score})
        if not (force or self.auto_analyze):
            return None
        if self.analyzer is None or not self.analyzer.available:
            entry["analysis"] = {"summary": "Scene changed (vision analysis needs an Anthropic API key).",
                                 "objects": [], "events": ["other"], "severity": "info",
                                 "should_alert": False, "answer": ""}
            return entry["analysis"]
        try:
            analysis = await self.analyzer.analyze(frame, camera, self.clock.now().strftime("%H:%M"),
                                                   await self._mode(), question)
        except Exception as exc:  # noqa: BLE001
            log.exception("vision analysis failed for %s", camera)
            entry["error"] = f"{type(exc).__name__}: {exc}"
            await self.bus.publish("vision.error", {"camera": camera, "error": f"{type(exc).__name__}: {exc}"})
            return None
        entry.update(analysis=analysis, analysed_at=time.time())
        await self.bus.publish("vision.analysis", {"camera": camera, "score": score, "analysis": analysis,
                                                   "thumbnail_b64": await asyncio.to_thread(thumbnail_b64, frame)})
        return analysis

    async def analyze_now(self, camera: str, question: str | None = None) -> dict[str, Any]:
        async with self._lock:
            analysis = await self.check_camera(camera, force=True, question=question)
        if analysis is None:
            failed = self.latest.get(camera, {}).get("error")
            return {"camera": camera, "error": f"the analysis failed ({failed})" if failed
                    else "no frame from that camera"}
        return {"camera": camera, **analysis}

    async def poll_once(self) -> list[dict[str, Any]]:
        results = []
        async with self._lock:
            for cam in await self.cameras.list_cameras():
                try:
                    result = await self.check_camera(cam["id"])
                except Exception:  # noqa: BLE001
                    log.exception("camera %s failed", cam["id"])
                    continue
                if result is not None:
                    results.append({"camera": cam["id"], **result})
        return results

    async def _on_scene(self, event: Event) -> None:
        await self.poll_once()

    def start(self) -> None:
        self._unsubs.append(self.bus.subscribe("scene.changed", self._on_scene))
        self._unsubs.append(self.bus.subscribe("camera.upload", self._on_scene))
        self._unsubs.append(self.bus.subscribe("device.changed", self._on_device))
        if not self.auto_analyze:
            return  # no background polling: rendering and diffing frames every 2 s buys nothing here

        async def loop() -> None:
            while True:
                try:
                    await self.poll_once()
                except Exception:  # noqa: BLE001
                    log.exception("vision poll failed")
                await asyncio.sleep(self.poll_s)

        self._task = asyncio.get_running_loop().create_task(loop(), name="vision")

    async def _on_device(self, event: Event) -> None:
        if event.data.get("kind") in ("garage", "lock"):
            await self.poll_once()

    async def stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
