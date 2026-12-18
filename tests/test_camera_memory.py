"""Camera sightings are remembered and "did a package come today?" is answered from them."""
import io
from datetime import datetime, timedelta, timezone

from PIL import Image

from basil.app import BasilApp
from basil.brain.taint import UNTRUSTED_TOOLS
from basil.cos.cameramemory import CameraMemory
from basil.db import Database
from basil.events import EventBus
from basil.skills.registry import ToolContext


class Clock:
    def __init__(self) -> None:
        self.at = datetime(2026, 12, 10, 14, 0, tzinfo=timezone.utc)

    def now(self) -> datetime:
        return self.at


async def test_sightings_are_kept_filtered_and_expire(tmp_path) -> None:  # type: ignore[no-untyped-def]
    clock, bus = Clock(), EventBus()
    memory = CameraMemory(Database(tmp_path / "t.db"), clock)
    memory.attach(bus)
    frigate = {"camera": "front_porch", "label": "person", "phase": "new"}
    await bus.publish("vision.detection", frigate)
    await bus.publish("vision.detection", frigate)  # inside the cooldown
    await bus.publish("vision.detection", {**frigate, "label": "car", "stationary": True})
    await bus.publish("vision.analysis", {"camera": "front_porch", "analysis": {
        "events": ["package_delivered", "nothing_notable"], "summary": "A box by the door."}})
    await bus.drain()
    assert memory.recent()["total"] == 2
    package = memory.recent(what="package")["sightings"]
    assert package == [{"when": "Thu 02:00 PM", "camera": "front porch", "what": "package delivered",
                        "summary": "A box by the door."}]
    clock.at += timedelta(hours=30)
    empty = memory.recent(what="package")
    assert empty["total"] == 0 and "doesn't prove" in empty["note"]
    assert memory.recent(hours=48)["total"] == 2
    clock.at += timedelta(days=8)
    memory.add("garage", "person")
    assert memory.recent(hours=168)["total"] == 1


async def test_basil_has_the_tool_and_treats_it_as_outside_text(settings, clock) -> None:  # type: ignore[no-untyped-def]
    app = BasilApp(settings, None, clock=clock, background=False, mcp_config={})
    await app.start()
    try:
        await app.bus.publish("vision.detection", {"camera": "front_door", "label": "package", "phase": "new"})
        await app.bus.drain()
        result = await app.registry.execute("camera_events", {"what": "package"}, ToolContext(source="chat"))
        assert result.data["total"] == 1 and "simulated" in result.data
        assert "camera_events" in UNTRUSTED_TOOLS
    finally:
        await app.stop()


async def test_each_event_is_one_sentence_with_a_picture(tmp_path) -> None:  # type: ignore[no-untyped-def]
    buffer = io.BytesIO()
    Image.new("RGB", (1280, 720), "gray").save(buffer, "JPEG")

    async def frame(camera: str) -> bytes | None:
        return buffer.getvalue() if camera == "front_porch" else None

    clock, bus, db = Clock(), EventBus(), Database(tmp_path / "t.db")
    memory = CameraMemory(db, clock, thumbs=tmp_path / "thumbs", frame=frame)
    memory.attach(bus)
    db.set_setting("camera.cooldowns", '{"garage": 3600}')

    async def see(camera: str, label: str) -> None:
        await bus.publish("vision.detection", {"camera": camera, "label": label, "phase": "new"})
        await bus.drain()

    await see("front_porch", "person")
    await see("garage", "car")
    clock.at += timedelta(minutes=1)
    await see("front_porch", "package")
    clock.at += timedelta(minutes=20)
    await see("garage", "car")  # still inside the garage's longer cooldown
    await see("front_porch", "person")
    events = memory.summaries()["events"]
    assert [e["text"] for e in events] == [
        "Front porch at 2:21 PM: person.", "Garage at 2:00 PM: car.", "Front porch at 2:00 PM: person and package."]
    assert events[1]["thumb"] is None
    picture = memory.picture(events[0]["thumb"])
    assert picture is not None and Image.open(picture).width == 320
    assert memory.picture("../t.db") is None
    clock.at += timedelta(days=8)
    await see("front_porch", "dog")
    assert len(list((tmp_path / "thumbs").glob("*.jpg"))) == 1  # week-old pictures are gone
