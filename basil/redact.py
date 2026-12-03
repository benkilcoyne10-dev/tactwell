"""Keep secrets out of logs and error messages.

The API token, the Anthropic key, the Garmin password and OAuth tokens must never land in basil.log or in an
API error body. Two layers:

* known secret values (read from settings and the environment at startup) are replaced wherever they appear;
* secret-shaped text is replaced even when Basil doesn't know the value: ``?token=…`` / ``access_token=…`` in
  URLs (the phone's links carry the token, and ``-v`` turns the request log on), ``Bearer …`` headers and
  ``sk-ant-…`` keys.

``install(settings)`` adds the filter to every root log handler; ``redact()`` is used on 500 error bodies.
"""
from __future__ import annotations

import logging
import os
import re
from typing import Any, Iterable

MASK = "[redacted]"
_PATTERNS = [
    re.compile(r"(?i)([?&;](?:token|access_token|refresh_token|api_key|key|password|code|ticket)=)[^&\s\"'#]+"),
    re.compile(r"(?i)(\"(?:token|access_token|refresh_token|client_secret|api_key|password)\"\s*:\s*\")[^\"]+"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"()sk-ant-[A-Za-z0-9_-]{8,}"),
    # the same headers as a printed dict shows them, and a notification button's one-time token (security review, SR20)
    re.compile(r"""(?i)(["']?(?:x-basil-token|xi-api-key)["']?\s*[:=]\s*["']?)[^\s"',}]+"""),
    re.compile(r"(/api/push/act/)[A-Za-z0-9_-]{8,}"),
    # a phone's push address (its path is the secret part), with or without the host in front
    re.compile(r"((?:/fcm/send/|/wpush/v\d+/|\.notify\.windows\.com/|web\.push\.apple\.com/))[^\s\"')]+"),
    re.compile(r"()eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),  # a Home Assistant token
    re.compile(r"()sk_[a-f0-9]{20,}"),
    re.compile(r"()\b1//0[A-Za-z0-9_-]{20,}"),  # a Google refresh token
]
# the settings whose value is a secret, whatever they're called next: every one is blanked wherever it appears
SECRET_NAME = re.compile(r"(?:^|_)(?:api_?key|key|token|secret|password|pass|pin_hash|hash)(?:_|$)", re.I)
_known: set[str] = set()


def remember(values: Iterable[str]) -> None:
    """Secret values to blank out wherever they appear (short or empty ones are ignored)."""
    for v in values:
        v = str(v or "").strip()
        if len(v) >= 8:
            _known.add(v)


def redact(text: Any) -> str:
    out = str(text)
    for v in sorted(_known, key=len, reverse=True):
        if v in out:
            out = out.replace(v, MASK)
    for pat in _PATTERNS:
        out = pat.sub(lambda m: m.group(1) + MASK, out)
    return out


class SecretFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001
            return True
        clean = redact(message)
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = redact(record.exc_text)
        if clean != message or record.args:
            record.msg, record.args = clean, None
        return True


# The user's street address stays out of what Basil says and stores. A calendar title can carry a house number and
# street ("Frontier Fiber install - 100200 Maple Ave"); a chat answer or notification quoting it drops them.
_SUFFIX = (r"Ave(?:nue)?|St(?:reet)?|Rd|Road|Dr(?:ive)?|Ln|Lane|Blvd|Boulevard|Ct|Court|Way|Pl(?:ace)?|"
           r"Cir(?:cle)?|Ter(?:race)?|Pkwy|Parkway|Hwy|Highway|Trl|Trail")
STREET_ADDRESS = re.compile(
    r"\s*[-–—,:(]?\s*\b\d{1,6}\s+(?:[NSEW]\.?\s+)?(?:[A-Z][\w'.-]*\s+){1,3}(?:" + _SUFFIX + r")\b\.?\)?,?", re.I)


def strip_street_address(text: str, keep_if_empty: bool = True) -> str:
    """'Frontier Fiber install - 100200 Maple Ave' -> 'Frontier Fiber install'. A title that is nothing but an
    address is kept (an empty title helps no one) unless ``keep_if_empty`` is False, as for a location field."""
    if not text:
        return text
    out = re.sub(r"\s{2,}", " ", STREET_ADDRESS.sub("", text)).strip(" -–—,:")
    return out or (text if keep_if_empty else "")


def install(settings: Any = None, logger: logging.Logger | None = None) -> SecretFilter:
    """Remember this install's secrets and filter every handler on ``logger`` (the root logger by default)."""
    values = [v for k, v in os.environ.items() if SECRET_NAME.search(k)]
    if settings is not None:
        fields = {**vars(type(settings)), **getattr(settings, "__dict__", {})}  # class defaults count too
        values += [v for k, v in fields.items() if SECRET_NAME.search(k) and isinstance(v, str)]
    remember(values)
    target = logger or logging.getLogger()
    filt = SecretFilter()
    for handler in target.handlers:
        if not any(isinstance(f, SecretFilter) for f in handler.filters):
            handler.addFilter(filt)
    return filt
