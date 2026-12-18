"""Why Basil stopped: a restart of the PC, or the Python crash or hang, Windows logged around the time he was last
running.

Read-only on the Windows System and Application logs. No matching entry (the PC was off, or he was closed on purpose) means no
line at all, never a guess.
"""
from __future__ import annotations

import logging
import subprocess
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, tzinfo

log = logging.getLogger(__name__)
BEFORE_S, AFTER_S = 600, 1800  # a hung process stops ticking well before Windows closes it
_NS = {"e": "http://schemas.microsoft.com/win/2004/08/events/event"}
_WHAT = {"Application Error": "crashed", "Application Hang": "stopped responding and Windows closed it"}


def _query(log_name: str, match: str, since: float) -> str:
    stamp = datetime.fromtimestamp(since, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    query = f"*[System[{match} and TimeCreated[@SystemTime>='{stamp}']]]"
    return subprocess.run(["wevtutil", "qe", log_name, f"/q:{query}", "/f:xml", "/c:50"], capture_output=True,
                          text=True, errors="replace", timeout=15, check=True,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout


def read_events(since: float) -> str:
    """The crash and hang events after ``since``, oldest first, as XML."""
    names = " or ".join(f"@Name='{n}'" for n in _WHAT)
    return _query("Application", f"Provider[{names}]", since)


def read_restarts(since: float) -> str:
    """Who asked Windows to restart or shut down (event 1074) after ``since``, oldest first, as XML."""
    return _query("System", "Provider[@Name='User32'] and (EventID=1074)", since)


def _restart(last_alive: float, tz: tzinfo | None, read) -> str:  # type: ignore[no-untyped-def]
    try:
        for event in ET.fromstring(f"<all>{read(last_alive - BEFORE_S)}</all>").findall("e:Event", _NS):
            stamp = event.find("e:System/e:TimeCreated", _NS).get("SystemTime", "")
            at = datetime.fromisoformat(stamp[:19]).replace(tzinfo=timezone.utc)
            if not -BEFORE_S <= at.timestamp() - last_alive <= AFTER_S:
                continue
            data = {d.get("Name"): (d.text or "") for d in event.findall("e:EventData/e:Data", _NS)}
            when = at.astimezone(tz).strftime("%I:%M %p").lstrip("0")
            program = data.get("param1", "").lower()
            if "mousocoreworker" in program or "trustedinstaller" in program:  # Windows Update's own two
                return f"Windows restarted this PC for an update at {when}."
            return f"Windows logged a restart or shutdown of this PC at {when}."
    except Exception:  # noqa: BLE001 - the missed note goes out with or without a cause
        log.warning("couldn't read the Windows System log for a restart", exc_info=True)
    return ""


def cause(last_alive: float, tz: tzinfo | None = None, read=read_events, restarts=None) -> str:  # type: ignore[no-untyped-def]
    """One sentence about the PC restart, else the first Python crash or hang, near ``last_alive``, or "" when
    Windows logged none."""
    if restarts is not None and (restarted := _restart(last_alive, tz, restarts)):
        return restarted
    try:
        events = ET.fromstring(f"<all>{read(last_alive - BEFORE_S)}</all>")
        for event in events.findall("e:Event", _NS):
            system = event.find("e:System", _NS)
            what = _WHAT.get(system.find("e:Provider", _NS).get("Name", ""))
            program = (event.findtext("e:EventData/e:Data", "", _NS) or "").lower()
            if not what or not program.startswith("python"):
                continue
            stamp = system.find("e:TimeCreated", _NS).get("SystemTime", "")
            at = datetime.fromisoformat(stamp[:19]).replace(tzinfo=timezone.utc)
            if not -BEFORE_S <= at.timestamp() - last_alive <= AFTER_S:
                continue
            return f"Windows logged that Python {what} at {at.astimezone(tz).strftime('%I:%M %p').lstrip('0')}."
    except Exception:  # noqa: BLE001 - the missed note goes out with or without a cause
        log.warning("couldn't read the Windows log for why Basil stopped", exc_info=True)
    return ""
