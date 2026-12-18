"""The names Windows gives the desk mic and the desk speaker.

Set BASIL_DESK_MIC and BASIL_DESK_SPEAKER in .env to the names your PC shows for them. The defaults are generic,
so a new install runs without knowing anyone's hardware.
"""
from __future__ import annotations

import os

from .localpack import own


def desk_mic_name() -> str:
    return os.environ.get("BASIL_DESK_MIC", "").strip() or own("desk.mic", "desk mic")


def desk_speaker_name() -> str:
    return os.environ.get("BASIL_DESK_SPEAKER", "").strip() or own("desk.speaker", "desk speaker")
