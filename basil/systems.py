"""The boot splash's systems check: real, local, fast.

Every check reads state Basil already has (no network call), so the whole list comes back in a few
milliseconds and the HUD can tick through it in about a second. Each line says what is actually true:
"demo" when a simulator or fixture stands in, "off" when something isn't set up, never a fake "online".
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any

log = logging.getLogger(__name__)


def _line(key: str, label: str, value: str, ok: bool) -> dict[str, Any]:
    return {"key": key, "label": label, "value": value, "ok": ok}


def _google(basil: Any) -> dict[str, Any]:
    name = getattr(basil.google, "name", None)
    if name == "google":
        return _line("google", "Google", "Calendar · Gmail", True)
    if name == "fixture":
        return _line("google", "Google", "demo calendar", False)
    return _line("google", "Google", "not connected", False)


def _garmin(basil: Any, today: date) -> dict[str, Any]:
    from .integrations.health import has_garmin_tokens

    s = basil.settings
    signed_in = has_garmin_tokens(s.garmin_tokenstore) or bool(s.garmin_email and s.garmin_password)
    row = basil.db.one("SELECT MAX(date) AS d FROM health_daily WHERE source='garmin'")
    last = row["d"] if row and row["d"] else None
    if not signed_in:
        return _line("garmin", "Garmin", "not signed in", False)
    if not last:
        return _line("garmin", "Garmin", "signed in · no data yet", False)
    age = (today - date.fromisoformat(last[:10])).days
    when = "today" if age <= 0 else "yesterday" if age == 1 else f"{age} days ago"
    return _line("garmin", "Garmin", f"synced {when}", age <= 1)


def _voice(basil: Any) -> dict[str, Any]:
    tts = getattr(basil.tts, "name", "") or type(basil.tts).__name__
    stt = getattr(basil.stt, "name", "") or type(basil.stt).__name__
    if "null" in stt.lower() or stt.lower() == "none":
        ears = "off"
    elif stt == "parakeet" and not getattr(basil.stt, "broken", ""):
        ears = "Parakeet"  # "Whisper" here means Parakeet didn't load and its backup is listening
    else:
        ears = "Whisper"
    backup = getattr(basil.tts, "backup_ok", None)  # None: not checked, or no cloud voice to back up
    note = "" if backup is None else " · backup ready" if backup else " · backup voice not working"
    return _line("voice", "Voice", f"{tts} · {ears}{note}", tts != "browser" and ears != "off" and backup is not False)


def _push(basil: Any) -> dict[str, Any]:
    from .servicemap import _push as node

    n = len(basil.push.subscriptions())
    if n and node(basil, 0)["status"] == "red":  # one rule with the service map: the newest delivery failed
        return _line("push", "Push", "last delivery failed", False)
    return _line("push", "Push", f"{n} device{'s' if n != 1 else ''}" if n else "no devices", n > 0)


def _house(basil: Any) -> dict[str, Any]:
    if getattr(basil.hardware, "mode", "") == "off":
        return _line("house", "Home Assistant", "off until it's set up", False)
    if basil.hardware.simulated:
        return _line("house", "Home Assistant", "simulator", False)
    url = getattr(basil.settings, "ha_url", "")
    return _line("house", "Home Assistant", "live" + (f" · {url.split('//')[-1].split(':')[0]}" if url else ""), True)


def _pin(basil: Any) -> dict[str, Any] | None:
    """The unlock PIN line, only once a real lock or garage is in the device map (else it's noise)."""
    from .lockpin import mapped_secure_devices, systems_line

    path = getattr(basil.settings, "ha_entity_map", "")
    if not isinstance(path, str) or not path or not mapped_secure_devices(path):
        return None
    return systems_line(basil.settings)


def systems_check(basil: Any) -> list[dict[str, Any]]:
    """The roll-call, in display order. A check that throws reports "check failed" instead of hiding."""
    today = basil.clock.now().date()
    up = bool(basil.brain.available)
    local = not up and getattr(basil.brain, "mode", lambda: "claude")() == "local"
    out = [_line("brain", "Brain", (basil.settings.model or "Claude") if up else "on this PC" if local else "no model yet",
                 up or local)]
    checks = [("google", "Google", lambda: _google(basil)), ("garmin", "Garmin", lambda: _garmin(basil, today)),
              ("voice", "Voice", lambda: _voice(basil)), ("push", "Push", lambda: _push(basil)),
              ("house", "Home Assistant", lambda: _house(basil))]
    for key, label, fn in checks:
        try:
            out.append(fn())
        except Exception:  # noqa: BLE001
            log.exception("systems check %s failed", key)
            out.append(_line(key, label, "check failed", False))
    bt = getattr(basil, "bluetooth", None)
    if bt is not None and bt.available and bt.scanned_at is not None:  # once the first scan is in
        try:
            out.append(bt.systems_line())
        except Exception:  # noqa: BLE001
            log.exception("systems check bluetooth failed")
            out.append(_line("bluetooth", "Bluetooth", "check failed", False))
    net = getattr(basil, "netwatch", None)
    if net is not None:  # once the first internet check is in
        try:
            line = net.systems_line()
            if line is not None:
                out.append(line)
        except Exception:  # noqa: BLE001
            log.exception("systems check internet failed")
    sur = getattr(basil, "surround", None)
    if sur is not None:  # only while surround is on, or when it couldn't start
        try:
            line = sur.systems_line()
            if line is not None:
                out.append(line)
        except Exception:  # noqa: BLE001
            log.exception("systems check surround failed")
    sp = getattr(basil, "spotify", None)
    if sp is not None:  # once the user has given it his Spotify app's Client ID
        try:
            line = sp.systems_line()
            if line is not None:
                out.append(line)
        except Exception:  # noqa: BLE001
            log.exception("systems check spotify failed")
    local = getattr(basil, "local_brain", None)
    if local is not None and (local.available or local.error):  # only once the user has pointed it at a model
        out.append(_line("local", "Local brain", local.name if local.available else "off: " + local.error[:60],
                         local.available))
    try:
        pin = _pin(basil)
        if pin is not None:
            out.append({k: v for k, v in pin.items() if k != "hint"})
    except Exception:  # noqa: BLE001
        log.exception("systems check pin failed")
        out.append(_line("pin", "Unlock PIN", "check failed", False))
    return out
