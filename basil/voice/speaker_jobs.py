"""What each speaker is for, written down once (Settings shows it).

The owner, Nov 28: the Edifier D12 is for Spotify, the EMEETs do the two-way talking. Dec 2: Basil's own voice plays on the
EMEETs only. Built from the live routing switches, so the words can't say one thing while the sound does another.
"""
from __future__ import annotations

from typing import Any

MUSIC = "edifier"


def speaker_jobs(speakers: Any, connected: list[dict[str, Any]]) -> list[dict[str, str]]:
    """``speakers`` is the hardware speakers object; ``connected`` is what's on this PC's Bluetooth now."""
    desk = str(getattr(speakers, "conversation_device", "") or "")
    pinned = bool(getattr(speakers, "emeet_only", False) and desk)
    on = any(MUSIC in str(d.get("name") or "").lower() for d in connected)
    return [
        {"name": "Desk EMEET",
         "job": "Talks with you at the PC" + (", and every announcement. If it's missing, Basil stays silent and "
                                              "shows a notice." if pinned else ".")},
        {"name": "Tablet EMEET", "job": "Talks with you at the tablet station."},
        {"name": "Edifier D12",
         "job": "Spotify and surround. Basil's voice never plays on it." if pinned
         else "Spotify, surround and announcements. Conversations stay on the EMEET.",
         "now": "On this PC's Bluetooth" if on else "Not on this PC's Bluetooth"},
    ]
