"""Long run: with paid background jobs off (a new install), the jobs that would call the model each night (staff work,
the Rewind diary, the weekly review, silent learning, the scout) don't write an ERROR line with a traceback. The
switch is the user's choice, so the log gets one INFO line instead, and the HUD's error card stays clean."""
from __future__ import annotations

import io
import logging
from typing import Any

import pytest

from basil import paid


def _log_once(handler: logging.Handler) -> str:
    log = logging.getLogger("basil.test.longrun.paid")
    log.propagate = False
    log.addHandler(handler)
    try:
        try:
            raise paid.Refused("paid background jobs are off")
        except paid.Refused:
            log.exception("%s's work failed", "Cayenne")
        try:
            raise ValueError("a real fault")
        except ValueError:
            log.exception("something else failed")
    finally:
        log.removeHandler(handler)
    return handler.stream.getvalue()  # type: ignore[attr-defined]


def test_a_refusal_is_one_info_line_and_a_real_fault_keeps_its_traceback() -> None:
    handler = logging.StreamHandler(io.StringIO())
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    handler.addFilter(paid.quiet_refusal)
    text = _log_once(handler)
    first, rest = text.split("\n", 1)
    assert first == "INFO basil.test.longrun.paid: Cayenne's work failed (paid background jobs are off)"
    assert "Refused" not in rest
    assert rest.startswith("ERROR basil.test.longrun.paid: something else failed\nTraceback")
    assert "ValueError: a real fault" in rest


def test_main_puts_the_filter_on_the_log_handlers(monkeypatch: pytest.MonkeyPatch, settings: Any) -> None:
    from basil import __main__ as entry
    from basil.config import Settings

    monkeypatch.setattr(Settings, "from_env", staticmethod(lambda dotenv=None: settings))
    monkeypatch.setattr(entry, "cmd_serve", lambda s, a: 0)
    root = logging.getLogger()
    before = {h: list(h.filters) for h in root.handlers}
    try:
        assert entry.main([]) == 0
        assert root.handlers and all(any(getattr(f, "__name__", "") == "quiet_refusal" for f in h.filters)
                                     for h in root.handlers)
    finally:
        for h in root.handlers:
            h.filters[:] = before.get(h, [])
