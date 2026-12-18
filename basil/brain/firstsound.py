"""One switch for a faster first sound on a local model: BASIL_FAST_FIRST_SOUND (off unless set to 1, on, true or
yes). Read on every call, so it can be turned on or off without a restart.

With it on, a local turn keeps the start of its prompt the same from one turn to the next, so the model server's
prompt cache is reused and only the new part is read before the first word (brain/local_engine.py).
"""
from __future__ import annotations

import os

ENV = "BASIL_FAST_FIRST_SOUND"


def enabled() -> bool:
    return os.environ.get(ENV, "").strip().lower() in ("1", "on", "true", "yes")
