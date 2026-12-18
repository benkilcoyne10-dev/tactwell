"""An urgent alert reaches both floors: every station screen gets its own copy, whatever this PC plays it on."""
from __future__ import annotations

import logging
import time

import pytest

from basil.cos.checkins import Notifier
from basil.events import EventBus
from basil.hal.simulator import URGENT, SimulatedSpeakers


def _speakers(device: str = "", bluetooth: bool = False) -> tuple[SimulatedSpeakers, list]:
    bus, events = EventBus(), []
    bus.subscribe("speaker.play", lambda e: events.append(e.data))
    speakers = SimulatedSpeakers(bus)
    speakers.conversation_device = device
    speakers.local_fn = lambda: "Speakers (EDIFIER D12)" if bluetooth else None
    speakers._play, speakers._play_on = lambda clip: None, lambda *a: None
    return speakers, events


async def _say(speakers: SimulatedSpeakers, urgent: bool, **kw: object) -> dict:
    token = URGENT.set(urgent)
    try:
        return await speakers.speak(None, "water under the sink", b"clip", **kw)
    finally:
        URGENT.reset(token)


async def test_urgent_clip_goes_to_stations_however_the_pc_plays_it(caplog) -> None:  # type: ignore[no-untyped-def]
    for device, bluetooth in (("EMEET", False), ("", True), ("", False)):
        speakers, events = _speakers(device, bluetooth)
        speakers.stations_fn = lambda: ["living"]
        with caplog.at_level(logging.INFO, logger="basil"):
            result = await _say(speakers, True)
        assert result["urgent"] and events[-1]["urgent"] and events[-1]["audio_b64"], (device, bluetooth)
        assert events[-1]["local"] is bool(device or bluetooth)  # the PC's own screen stays quiet
    assert "online: living" in caplog.text


async def test_ordinary_notices_and_replies_are_unchanged() -> None:
    for urgent, client in ((False, None), (True, "tablet-1")):
        speakers, events = _speakers("EMEET")
        result = await _say(speakers, urgent, **({"client": client} if client else {}))
        assert "urgent" not in result and all("urgent" not in e for e in events)
    speakers, events = _speakers("EMEET")
    await _say(speakers, False)
    assert events[-1]["audio_b64"] is None


async def test_the_notifier_marks_only_urgent_speech(db, clock) -> None:  # type: ignore[no-untyped-def]
    seen: list[bool] = []

    async def speak(text: str, room: str | None) -> dict:
        seen.append(URGENT.get())
        return {"spoken": True}

    notifier = Notifier(db, EventBus(), clock, speak, "22:00", "07:00")
    notifier.fold_window_s = 0
    await notifier.notify("anomaly", f"leak {time.time()}", urgent=True)
    await notifier.notify("anomaly", f"lamp {time.time()}", urgent=False, manual=False)
    assert seen[0] is True and not any(seen[1:]) and URGENT.get() is False


async def test_a_line_for_the_tablet_or_phone_room_is_not_dropped() -> None:
    """A timer set at the tablet stores room "tablet", which is no speaker: it must still be heard, there too."""
    for room in ("tablet", "phone", "upstairs"):
        speakers, events = _speakers("EMEET")
        speakers.stations_fn = lambda: ["upstairs"]
        result = await speakers.speak(room, "Timer done", b"RIFF", "audio/wav")
        assert result["spoken"] and events[-1]["urgent"] and events[-1]["audio_b64"], room
    speakers, events = _speakers("EMEET")  # a reply to one screen goes to that screen only
    await speakers.speak("tablet", "Done", b"RIFF", "audio/wav", client="tablet-1")
    assert events[-1]["client"] == "tablet-1" and events[-1]["audio_b64"] and "urgent" not in events[-1]
    with pytest.raises(ValueError):
        await speakers.speak("atlantis", "x")
