"""Where Basil's answers at the desk play when the EMEET isn't on USB (Nov 29, 12:52, the user: "Basil is coming through
choppy like its breaking up on the speaker"). The EMEET was on DUMMY's Bluetooth only, its USB speaker wasn't listed,
and the answers went to the Windows default: the Edifier, over Bluetooth to the kitchen a floor down."""
from __future__ import annotations

from typing import Any

from basil.hal import simulator
from basil.hal.simulator import desk_label, desk_speakers


def dummy(usb_emeet: bool = False) -> list[dict[str, Any]]:
    """DUMMY's output list as sounddevice gives it (MME names cut at 31 characters), Nov 29 12:55."""
    names = ["Microsoft Sound Mapper - Output", "Speakers (EDIFIER D12)", "LG ULTRAGEAR+ (HD Audio Driver ",
             "Speakers (Senary Audio)", "Headphones (2- EMEET OfficeCore"]
    if usb_emeet:
        names.append("Speakers (EMEET OfficeCore Luna")
    return [{"name": n, "max_output_channels": 2, "hostapi": 0} for n in names] + [
        {"name": "Speakers (EDIFIER D12)", "max_output_channels": 2, "hostapi": 1}]  # DirectSound's copy


BLUETOOTH = ["EDIFIER D12", "EMEET OfficeCore Luna", "Pixel 10", "HARPOON RGB Wireless"]
WANT = "speakers (emeet"


def test_the_usb_emeet_first_whenever_its_there() -> None:
    devices = dummy(usb_emeet=True)
    assert desk_speakers(devices, WANT, BLUETOOTH)[0] == 5


def test_without_it_the_desk_never_hears_the_kitchen() -> None:
    devices = dummy()
    laptop_muted = lambda name: "senary" in name.lower()  # noqa: E731 - as Windows has it on DUMMY
    order = desk_speakers(devices, WANT, BLUETOOTH, muted=laptop_muted)
    assert [devices[i]["name"] for i in order] == ["Headphones (2- EMEET OfficeCore", "LG ULTRAGEAR+ (HD Audio Driver "]
    order = desk_speakers(devices, WANT, BLUETOOTH)  # the laptop's speakers unmuted: they're wired and at the desk
    assert devices[order[0]]["name"] == "Speakers (Senary Audio)"
    assert all("EDIFIER" not in devices[i]["name"] for i in order)  # never the Edifier, a floor down


def test_the_notice_names_the_speaker_the_way_owner_would() -> None:
    assert desk_label("Headphones (2- EMEET OfficeCore", WANT) == "the EMEET over Bluetooth"
    assert desk_label("Speakers (Senary Audio)", WANT) == "the PC's own speakers (Senary Audio)"
    assert desk_label("LG ULTRAGEAR+ (HD Audio Driver ", WANT) == "LG ULTRAGEAR+"


def test_the_speaker_buffers_half_a_second_and_counts_its_dropouts() -> None:
    """Nov 29, 13:2x, the user: "still choppy" on the EMEET's USB. A silent test saw Python keep the speaker waiting 193 ms
    against Windows' default 0.18 s buffer. The stream now buffers 0.5 s and counts what still drops."""
    import time
    from types import SimpleNamespace

    import numpy as np

    from basil.hal.simulator import StandingStream

    opened: dict[str, Any] = {}

    class Out:
        active = True

        def __init__(self, **kw: Any) -> None:
            opened.update(kw)

        def start(self) -> None:
            pass

    s = StandingStream(8, SimpleNamespace(OutputStream=Out))
    assert opened["latency"] == StandingStream.LATENCY_S == 0.5 and opened["device"] == 8
    buf = np.zeros(1248, dtype=np.float32)
    s.fill(buf, 1248, None, SimpleNamespace(output_underflow=False))
    s._filled_at -= 0.3  # the next callback came 0.3 s late...
    s.fill(buf, 1248, None, SimpleNamespace(output_underflow=True))  # ...and the device ran dry
    dropped, waited = s.take_dropouts()
    assert dropped == 1 and 0.29 < waited < 1.0
    assert s.take_dropouts() == (0, 0.0)  # counted once, per sentence
    assert time.monotonic() - s._filled_at < 1.0


def test_python_pauses_are_watched(caplog: Any) -> None:
    import gc
    import logging

    from basil.__main__ import watch_python_pauses

    before = list(gc.callbacks)
    caplog.set_level(logging.WARNING, logger="basil.pauses")
    try:
        watch_python_pauses(longest_s=0.0)
        gc.collect()
        assert "python paused" in caplog.text
    finally:
        gc.callbacks[:] = before


def test_a_change_of_desk_speaker_is_said_once(monkeypatch: Any) -> None:
    notes: list[str] = []
    monkeypatch.setattr(simulator, "DESK_NOTE", notes.append)
    monkeypatch.setattr(simulator, "_desk_route", {"name": ""})
    simulator._tell_desk_route("Speakers (EMEET OfficeCore Luna", WANT)  # as it should be: nothing to say
    simulator._tell_desk_route("Headphones (2- EMEET OfficeCore", WANT)
    simulator._tell_desk_route("Headphones (2- EMEET OfficeCore", WANT)  # the next answer: no second notice
    simulator._tell_desk_route("Speakers (EMEET OfficeCore Luna", WANT)
    assert notes == ["The desk EMEET isn't on the PC's USB, so I'm answering at the desk through the EMEET over "
                     "Bluetooth.", "My answers at the desk are back on the EMEET."]
