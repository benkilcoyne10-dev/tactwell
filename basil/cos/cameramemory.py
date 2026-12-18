"""What the cameras saw this week, so "did a package come today?" has an answer after the moment has passed."""
from __future__ import annotations

import io
import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

from ..events import Event, EventBus
from ..skills.registry import Tool, ToolContext, obj_schema

KEY = "camera.memory"
KEEP_S = 7 * 86400
COOLDOWN_S = 300  # the same thing on the same camera again within this is one sighting
COOLDOWNS_KEY = "camera.cooldowns"  # {"front_porch": 900}: a busy camera can have a longer one
THUMB_NAME = re.compile(r"\d+-[a-z0-9_-]*\.jpg")
# shortcut: one settings row capped at MAX sightings; a table when a week of real cameras overflows it
MAX = 300
DULL = {"nothing_notable", "other"}


class CameraMemory:
    def __init__(self, db: Any, clock: Any, simulated: bool = False, thumbs: Path | None = None,
                 frame: Callable[[str], Awaitable[bytes | None]] | None = None) -> None:
        self.db = db
        self.clock = clock
        self.simulated = simulated
        self.thumbs = thumbs
        self.frame = frame

    def _all(self) -> list[dict[str, Any]]:
        try:
            return json.loads(self.db.get_setting(KEY) or "[]")
        except ValueError:
            return []

    def cooldown(self, camera: str) -> float:
        try:
            return float(json.loads(self.db.get_setting(COOLDOWNS_KEY) or "{}").get(camera, COOLDOWN_S))
        except (ValueError, TypeError, AttributeError):
            return COOLDOWN_S

    def add(self, camera: str, what: str, summary: str = "") -> dict[str, Any] | None:
        """Remember a sighting; None when the camera already reported it inside its cooldown."""
        now = self.clock.now().timestamp()
        seen = [s for s in self._all() if now - s["ts"] < KEEP_S]
        wait = self.cooldown(camera)
        if any(s["camera"] == camera and s["what"] == what and now - s["ts"] < wait for s in seen):
            return None
        sighting = {"ts": now, "camera": camera, "what": what, "summary": summary[:200]}
        seen.append(sighting)
        self.db.set_setting(KEY, json.dumps(seen[-MAX:]))
        return sighting

    @staticmethod
    def _thumb_name(sighting: dict[str, Any]) -> str:
        return f"{int(sighting['ts'])}-{re.sub(r'[^a-z0-9_-]', '', sighting['camera'].lower())}.jpg"

    async def _keep_picture(self, sighting: dict[str, Any] | None) -> None:
        if not sighting or self.thumbs is None or self.frame is None:
            return
        path = self.thumbs / self._thumb_name(sighting)
        if path.exists():
            return
        try:
            jpeg = await self.frame(sighting["camera"])
            if not jpeg:
                return
            from PIL import Image

            image = Image.open(io.BytesIO(jpeg)).convert("RGB")
            image.thumbnail((320, 320))
            self.thumbs.mkdir(parents=True, exist_ok=True)
            image.save(path, "JPEG", quality=70)
            for old in self.thumbs.glob("*.jpg"):
                if THUMB_NAME.fullmatch(old.name) and sighting["ts"] - int(old.name.split("-")[0]) > KEEP_S:
                    old.unlink(missing_ok=True)
        except Exception:  # noqa: BLE001 - a sighting without a picture is still a sighting
            logging.getLogger(__name__).warning("no thumbnail from %s", sighting["camera"], exc_info=True)

    def picture(self, name: str) -> Path | None:
        if self.thumbs is None or not THUMB_NAME.fullmatch(name):
            return None
        path = self.thumbs / name
        return path if path.is_file() else None

    def summaries(self, hours: float = 24, limit: int = 12) -> dict[str, Any]:
        """One sentence per event, newest first: what one camera saw within one of its cooldowns."""
        since = self.clock.now().timestamp() - hours * 3600
        tz = self.clock.now().tzinfo
        events: list[list[dict[str, Any]]] = []
        open_event: dict[str, list[dict[str, Any]]] = {}
        for s in self._all():
            if s["ts"] < since:
                continue
            group = open_event.get(s["camera"])
            if group and s["ts"] - group[0]["ts"] < self.cooldown(s["camera"]):
                group.append(s)
            else:
                open_event[s["camera"]] = group = [s]
                events.append(group)
        out = []
        for group in reversed(events[-limit:]):
            first = group[0]
            camera = first["camera"].replace("_", " ")
            at = datetime.fromtimestamp(first["ts"], tz).strftime("%I:%M %p").lstrip("0")
            seen = list(dict.fromkeys(s["what"].replace("_", " ") for s in group))
            listed = seen[0] if len(seen) == 1 else f"{', '.join(seen[:-1])} and {seen[-1]}"
            described = next((s["summary"].strip().rstrip(".") for s in group if s["summary"].strip()), "")
            text = f"{camera[:1].upper()}{camera[1:]} at {at}: {described or listed}."
            thumb = next((n for s in group if self.picture(n := self._thumb_name(s))), None)
            out.append({"ts": first["ts"], "camera": camera, "text": text, "thumb": thumb})
        return {"events": out, "simulated": self.simulated}

    async def on_detection(self, event: Event) -> None:  # Frigate or Home Assistant saw an object
        data = event.data
        if data.get("phase") in (None, "new") and not data.get("stationary") and data.get("camera") and data.get("label"):
            await self._keep_picture(self.add(str(data["camera"]), str(data["label"])))

    async def on_analysis(self, event: Event) -> None:  # Claude Vision described a frame
        analysis = event.data.get("analysis") or {}
        for what in analysis.get("events") or []:
            if what not in DULL:
                await self._keep_picture(
                    self.add(str(event.data.get("camera", "camera")), what, str(analysis.get("summary", ""))))

    def attach(self, bus: EventBus) -> list[Any]:
        return [bus.subscribe("vision.detection", self.on_detection),
                bus.subscribe("vision.analysis", self.on_analysis)]

    def recent(self, hours: float = 24, what: str = "") -> dict[str, Any]:
        since = self.clock.now().timestamp() - hours * 3600
        want = what.strip().lower().replace(" ", "_")
        tz = self.clock.now().tzinfo
        sightings = [
            {"when": datetime.fromtimestamp(s["ts"], tz).strftime("%a %I:%M %p"),
             "camera": s["camera"].replace("_", " "), "what": s["what"].replace("_", " "), "summary": s["summary"]}
            for s in reversed(self._all()) if s["ts"] >= since and want in s["what"].lower()
        ]
        out: dict[str, Any] = {"hours": hours, "sightings": sightings[:20], "total": len(sightings)}
        if not sightings:
            out["note"] = "No camera reported that in this time. That doesn't prove it didn't happen."
        if self.simulated:
            out["simulated"] = "These cameras are simulated: say so, this isn't the user's real house."
        return out


def register_camera_memory_tool(registry: Any, memory: CameraMemory) -> None:
    async def camera_events(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
        return memory.recent(float(args.get("hours") or 24), str(args.get("what") or ""))

    registry.register(Tool(
        "camera_events",
        "What the cameras saw earlier, newest first, up to a week back (\"did a package come today?\"). "
        "'what' filters, e.g. package, person, vehicle, animal.",
        obj_schema({"what": {"type": "string"}, "hours": {"type": "number", "minimum": 1, "maximum": 168}}),
        camera_events, category="house", skill_callable=True))
