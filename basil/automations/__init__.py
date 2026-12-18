"""Automations in plain words (D16-7): rules the user writes as a sentence, read back, tried against the last 14
days and only then switched on. Off unless BASIL_AUTOMATIONS=on. See AUTOMATIONS.md."""
from __future__ import annotations

import os
from typing import Any, Mapping

ENV = "BASIL_AUTOMATIONS"


def enabled(env: Mapping[str, Any] | None = None) -> bool:
    value = (env if env is not None else os.environ).get(ENV, "")
    return str(value).strip().lower() in ("1", "on", "yes", "true")
