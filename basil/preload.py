"""Load the libraries Basil would otherwise import on first use, on a side thread at start.

The loop watchdog logged first-use imports holding the event loop for up to 3.3 s (research/audit-2026-11-30.md, P1):
speech, the tablet's stream and every request wait for that. Speech and sound libraries are not listed: the voice
code loads those itself.
"""
from __future__ import annotations

import importlib
import logging
import threading
import time

log = logging.getLogger(__name__)

# anthropic first: its first use (brain/engine.py `client`) held the loop 9.8 s on Python 3.14 right after the
# 08:24 restart on Nov 30 (the import alone takes ~14 s cold); the tablet's music stream stalled with it
LIBRARIES = ("anthropic", "anthropic.types", "requests", "yaml", "google.oauth2.credentials", "google.auth.transport.requests",
             "googleapiclient.discovery", "google_auth_oauthlib.flow", "garminconnect", "garminconnect.exercises",
             "pywebpush", "pypdf", "qrcode", "qrcode.image.svg")


def load(names: tuple[str, ...] = LIBRARIES) -> list[str]:
    """Import each one; a missing or broken library is left for its own caller to report. Returns what loaded."""
    started = time.perf_counter()
    loaded = []
    for name in names:
        try:
            importlib.import_module(name)
            loaded.append(name)
        except Exception as exc:  # noqa: BLE001
            log.debug("preload skipped %s (%s)", name, type(exc).__name__)
    log.info("preloaded %d libraries in %d ms, off the event loop", len(loaded), (time.perf_counter() - started) * 1000)
    return loaded


def start() -> threading.Thread:
    thread = threading.Thread(target=load, name="preload", daemon=True)
    thread.start()
    return thread
