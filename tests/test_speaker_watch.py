"""The main speaker dropping off this PC's Bluetooth (it moved to the kitchen). Basil says once where sound goes now,
and notes quietly when it's back."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from basil.nagfilter import NAGGING
from basil.voice.speaker_watch import SPEAK_EVERY_S, SpeakerWatch, friendly


def event(connected: bool, before: str | None = "desk speaker D12", out: str = "Speakers (Senary Audio)",
          name: str = "desk speaker D12", kind: str = "audio") -> Any:
    return SimpleNamespace(data={"devices": [{"name": name, "connected": connected, "kind": kind}],
                                 "speaker_before": before, "default_out": out})


class Told:
    def __init__(self) -> None:
        self.notes: list[tuple[str, str, bool]] = []

    async def __call__(self, kind: str, text: str, speak: bool = True, **kw: Any) -> dict[str, Any]:
        self.notes.append((kind, text, speak))
        return {}


@pytest.mark.asyncio
async def test_a_dropped_desk_speaker_is_said_once_and_its_return_noted() -> None:
    told, now = Told(), [1000.0]
    watch = SpeakerWatch(told, time_fn=lambda: now[0])
    await watch.on_event(event(False))
    kind, text, speak = told.notes[-1]
    assert kind == "speaker" and speak
    assert text == ("The desk speaker D12 dropped off Bluetooth. Until it's back, my announcements play on the screens "
                    "that are open, like the tablet, and Spotify on this PC plays through Senary Audio.")
    assert not NAGGING.search(text)  # nothing in it for the nag filter to cut
    await watch.on_event(event(True, before=None))
    assert told.notes[-1] == ("speaker", "The desk speaker D12 is back on Bluetooth: Spotify and my announcements play "
                                         "there again.", False)
    now[0] += 60
    await watch.on_event(event(False))  # it keeps dropping: a quiet notice, not another announcement
    assert told.notes[-1][2] is False
    now[0] += SPEAK_EVERY_S
    await watch.on_event(event(False))
    assert told.notes[-1][2] is True


@pytest.mark.asyncio
async def test_other_bluetooth_changes_say_nothing() -> None:
    told = Told()
    watch = SpeakerWatch(told)
    await watch.on_event(event(False, before=None))  # it wasn't what sound played through
    await watch.on_event(event(False, name="Pixel 10", kind="phone", before="Pixel 10"))
    await watch.on_event(event(True))  # connected, but it never dropped
    assert told.notes == []


def test_speaker_names_the_way_owner_says_them() -> None:
    assert friendly("Speakers (Senary Audio)") == "Senary Audio"
    assert friendly("LG ULTRAGEAR+ (HD Audio Driver for Display Audio)") == "LG ULTRAGEAR+"
    assert friendly("Speakers (desk mic OfficeCore Luna)") == "desk mic OfficeCore Luna"
    assert friendly("") == ""


@pytest.mark.asyncio
async def test_a_scan_says_what_sound_played_through_before_a_change() -> None:
    from basil.bluetooth import Bluetooth
    from basil.events import EventBus

    bus, seen = EventBus(), []
    bus.subscribe("bluetooth.changed", lambda e: seen.append(e.data))  # type: ignore[arg-type,return-value]
    bt = Bluetooth(bus=bus, platform="win32")
    bt.snap = {"radio": "on", "devices": [{"name": "desk speaker D12", "connected": True, "kind": "audio", "battery": None,
                                           "last": None}], "audio": ["desk speaker D12"],
               "default_out": "Speakers (desk speaker D12)"}
    assert (bt.speaker() or {}).get("name") == "desk speaker D12"

    async def gone(script: str) -> str:
        import json

        return json.dumps({"radio": "on", "devices": [{"name": "desk speaker D12", "connected": False}],
                           "default_out": "Speakers (Senary Audio)"})

    bt._runner = gone
    await bt.scan()
    assert seen and seen[-1]["speaker_before"] == "desk speaker D12"  # what sound played through until this scan
    assert seen[-1]["default_out"] == "Speakers (Senary Audio)" and seen[-1]["devices"][0]["connected"] is False


@pytest.mark.asyncio
async def test_with_his_voice_pinned_to_the_emeet_a_drop_is_a_quiet_note_about_the_music_only() -> None:
    told = Told()
    watch = SpeakerWatch(told, time_fn=lambda: 1000.0)
    watch.voice_follows = False
    await watch.on_event(event(False))
    assert told.notes[-1] == ("speaker", "The desk speaker D12 dropped off Bluetooth. Until it's back, Spotify on this PC "
                                         "plays through Senary Audio.", False)
    await watch.on_event(event(True, before=None))
    assert told.notes[-1] == ("speaker", "The desk speaker D12 is back on Bluetooth: Spotify plays there again.", False)


@pytest.mark.asyncio
async def test_a_headset_switched_off_again_the_same_day_stays_off_the_phone() -> None:
    pushed: list[bool] = []

    async def tell(kind: str, text: str, speak: bool = True, push: bool = True) -> None:
        pushed.append(push)

    now = [1000.0]
    watch = SpeakerWatch(tell, time_fn=lambda: now[0])
    watch.voice_follows = False  # his voice is pinned to the EMEET: drops are quiet notices
    for _ in range(2):
        await watch.on_event(event(False))
        await watch.on_event(event(True, before=None))
        now[0] += 3600
    assert pushed == [True, True, False, False]
    now[0] += 24 * 3600
    await watch.on_event(event(False))
    assert pushed[-1] is True
