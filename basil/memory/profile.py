"""The seed profile: who Basil works for, loaded from a local YAML file.

The file (``data/seed_profile.yaml`` by default) holds personal information. It stays on
the user's machine, is git-ignored, and is never sent anywhere except as part of the
prompt to Claude. The general part goes into the cached system prompt; the health part is
added to a turn only when the request bears on health, training or the day plan.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

HEALTH_TRIGGERS = re.compile(
    r"\b(health|train(ing)?|workout|work out|lift(ing)?|gym|session|split|hypertrophy|overload|sauna|cold plunge|"
    r"plunge|recover(y)?|sleep|tired|energy|readiness|garmin|pain|neck|shoulder|traps?|injur\w*|doctor|va\b|"
    r"appointment|shot|block|med\w*|adhd|focus|overwhelm\w*|stuck|procrastinat\w*|motivat\w*|plan (my|the) day|"
    r"day plan|my day|today|tomorrow|schedule|weed|cannabis|smok\w*|streak|sober|drink\w*|alcohol|diet|food|"
    r"protein|calories|eat\w*|run(ning)?|ruck\w*|cardio|stretch\w*|mobility)\b",
    re.IGNORECASE,
)
FORBIDDEN_KEYS = {"ssn", "social_security", "dob", "date_of_birth", "birthday", "birth_date", "card", "card_number",
                  "bank", "account_number", "routing", "password", "passport", "drivers_license", "license_number",
                  "street_address", "full_address", "income", "salary", "debts", "net_worth"}


def _flatten(prefix: str, value: Any, out: list[tuple[str, str]]) -> None:
    if isinstance(value, dict):
        for key, inner in value.items():
            _flatten(f"{prefix}.{key}" if prefix else str(key), inner, out)
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, (dict, list)):
                _flatten(prefix, item, out)
            else:
                out.append((prefix, str(item)))
    elif value not in (None, ""):
        out.append((prefix, str(value)))


def _strip_forbidden(data: Any) -> Any:
    if isinstance(data, dict):
        return {k: _strip_forbidden(v) for k, v in data.items() if str(k).lower() not in FORBIDDEN_KEYS}
    if isinstance(data, list):
        return [_strip_forbidden(v) for v in data]
    return data


def load_profile(path: str | Path) -> dict[str, Any]:
    file = Path(path)
    if not file.is_file():
        return {}
    try:
        import yaml
    except ImportError:  # pragma: no cover - pyyaml is a core dependency
        log.warning("pyyaml is not installed; the seed profile at %s is ignored", file)
        return {}
    try:
        data = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError:  # a typo in a hand-edited file must not stop Basil from starting
        log.error("the seed profile at %s has a YAML error and is ignored", file, exc_info=True)
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"{file} must contain a YAML mapping at the top level")
    return _strip_forbidden(data)


def _section(title: str, value: Any) -> list[str]:
    pairs: list[tuple[str, str]] = []
    _flatten("", value, pairs)
    if not pairs:
        return []
    lines = [f"{title}:"]
    for key, text in pairs:
        label = key.replace("_", " ").replace(".", " / ")
        lines.append(f"- {label}: {text}" if label else f"- {text}")
    return lines


def profile_prompt(profile: dict[str, Any]) -> str:
    """Everything except health, for the (cached) system prompt."""
    if not profile:
        return ""
    lines = ["About the person you work for (from their own seed profile; treat as stated facts):"]
    for key, value in profile.items():
        if key in ("health", "fitness_private"):
            continue
        lines += _section(key.replace("_", " ").capitalize(), value)
    if "health" in profile:
        lines.append("Health notes exist and are added to a turn only when it bears on health, training or the "
                     "day plan. Don't bring health up otherwise.")
    return "\n".join(lines)


def health_context(profile: dict[str, Any], query: str) -> str:
    """The health section, but only when the request bears on it."""
    health = profile.get("health")
    if not health or not HEALTH_TRIGGERS.search(query or ""):
        return ""
    lines = _section("Health context (their own words; use only where it bears on this request, never lecture)",
                     health)
    return "\n".join(lines)


def user_name(profile: dict[str, Any], default: str = "") -> str:
    name = profile.get("name") or (profile.get("identity") or {}).get("name") if isinstance(profile, dict) else None
    return str(name) if name else default


def timezone(profile: dict[str, Any]) -> str:
    place = profile.get("location") or {}
    return str(place.get("timezone", "")) if isinstance(place, dict) else ""
