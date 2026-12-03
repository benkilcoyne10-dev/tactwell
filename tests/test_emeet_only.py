"""Basil's own voice plays on the EMEET only (the user, Dec 2): never Windows' default (the Edifier), never another speaker."""
import asyncio

from basil.events import EventBus
from basil.hal import simulator
from basil.hal.simulator import SimulatedSpeakers, desk_speakers

WANT = "emeet"
EMEET = {"name": "Speakers (EMEET OfficeCore Luna)", "max_output_channels": 2, "hostapi": 0}
EDIFIER = {"name": "Speakers (EDIFIER D12)", "max_output_channels": 2, "hostapi": 0}
LAPTOP = {"name": "Speakers (Realtek Audio)", "max_output_channels": 2, "hostapi": 0}
LG = {"name": "LG ULTRAGEAR+ (NVIDIA)", "max_output_channels": 2, "hostapi": 0}
BT_EMEET = {"name": "Headphones (2- EMEET OfficeCore", "max_output_channels": 2, "hostapi": 0}


def test_strict_present_picks_only_emeet():
    devs = [EDIFIER, LAPTOP, EMEET, LG]
    assert desk_speakers(devs, WANT, [], strict=True) == [2]


def test_strict_absent_is_empty_even_with_edifier_default_and_others():
    devs = [EDIFIER, LAPTOP, LG]
    assert desk_speakers(devs, WANT, ["EDIFIER D12"], strict=True) == []
    assert desk_speakers(devs, WANT, [], strict=False) != []  # the old fallback still exists when not pinned


def test_strict_reconnected_and_bluetooth_emeet_ok():
    assert desk_speakers([EDIFIER, LAPTOP], WANT, [], strict=True) == []
    assert desk_speakers([EDIFIER, LAPTOP, EMEET], WANT, [], strict=True) == [2]
    assert desk_speakers([EDIFIER, BT_EMEET], WANT, ["EMEET OfficeCore Luna"], strict=True) == [1]


def _speakers(monkeypatch, played, **kw):
    monkeypatch.setattr(simulator, "_tell_desk_route", lambda *a, **k: None)
    sp = SimulatedSpeakers(EventBus(), **kw)
    sp.conversation_device = "Speakers (EMEET"
    sp._play = lambda clip: played.append(("default", clip))  # the winsound path
    sp._play_on = lambda clip, dev, *a: played.append(("emeet", dev, a))
    sp.local_fn = lambda: True  # Edifier is the connected Bluetooth default
    return sp


def _wait(sp):
    sp._conv.shutdown(wait=True)


def test_announcement_goes_to_emeet_not_default(monkeypatch):
    played = []
    sp = _speakers(monkeypatch, played)
    out = asyncio.run(sp.speak(None, "hi", audio=simulator.wake_chime()))
    _wait(sp)
    assert out["local"] and played == [("emeet", "Speakers (EMEET", (True,))]


def test_local_playback_hud_reply_also_pinned(monkeypatch):
    played = []
    sp = _speakers(monkeypatch, played, local_playback=True)
    asyncio.run(sp.speak(None, "hi", audio=simulator.wake_chime(), client="hud-1"))
    _wait(sp)
    assert [p[0] for p in played] == ["emeet"]


def test_pin_off_keeps_old_default_path(monkeypatch):
    played = []
    sp = _speakers(monkeypatch, played)
    sp.emeet_only = False

    async def go():
        await sp.speak(None, "hi", audio=simulator.wake_chime())
        await asyncio.sleep(0.1)

    asyncio.run(go())
    assert played and played[0][0] == "default"


def test_chime_pinned(monkeypatch):
    played = []
    sp = _speakers(monkeypatch, played)
    assert sp.chime()
    _wait(sp)
    assert played[0][2] == (True,)


def test_missing_emeet_is_silent_and_says_so(monkeypatch):
    import sys
    import types

    notes, opened = [], []
    fake = types.SimpleNamespace(query_devices=lambda: [EDIFIER, LAPTOP, LG],
                                 OutputStream=lambda **k: opened.append(k))
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    monkeypatch.setattr(simulator, "DESK_NOTE", notes.append)
    monkeypatch.setattr(simulator, "_desk_route", {"name": None})
    monkeypatch.setattr(simulator, "_endpoint_muted", lambda n: False)
    simulator.play_on_device(simulator.wake_chime(), "Speakers (EMEET", True)
    simulator.play_on_device(simulator.wake_chime(), "Speakers (EMEET", True)
    assert opened == [] and len(notes) == 1 and "staying silent" in notes[0]
