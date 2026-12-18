"""Stricter log redaction: package 68's redactor plus the rules the D11-28 audit found missing.

    from redact2 import Redactor2
    clean = Redactor2().redact(line)

redact68.py is package 68's redact.py, unchanged (packages 119, 136 and 144 ship the same file). Redactor2
keeps every rule it has and adds these, found by running rules.json through it (23 of 46 samples got past):

  [secret]   Tailscale, Hugging Face, GitLab and Google OAuth token shapes; Slack and Discord webhook URLs;
             name=value and Bearer written percent-encoded (%3D, %3A, %20); a long value after
             "api-key", "token" or "password" with only a space between; a long value in a short URL
             parameter (?t=, &k=, &key=, &s=, &jwt=)
  [email]    percent-encoded (%40) and written out with (at)/[at] and (dot)
  [phone]    the value of a phone-like field (phone, tel, mobile, cell, fax, sms), even with no separators
  [address]  lower-case street names, numbered streets (5th Ave), and the value of an address-like field
             (address, street, home_address, address_line1...) when it holds a number and a word
  [user]     JSON-escaped Windows paths (C:\\\\Users\\\\name), WSL (/mnt/c/Users/name), /var/home/name,
             and ~name/

It also fixes two false alarms in 68:
  - "token refreshed" lost the word "refreshed", because any 8 letters after "Token" counted. A token after
    the word Token now needs a digit in it.
  - a count like "secret: 5" and a value another tool already masked ("token=<SECRET>", "password=****")
    were treated as secrets. They are left as they are.

Like 68, it is a safety net, not a guarantee: a bare random string with no label and no known shape is left.
Running it twice gives the same text as once. Standard library only.
"""
import re

import redact68
from redact68 import QUOTED_OR_BARE, SECRET_NAMES, PLACEHOLDER, _keep_quotes

STREET_LC = (r"st|street|ave|avenue|rd|road|blvd|boulevard|dr|drive|ln|lane|ct|court|way|pl|place|ter|terrace|"
             r"pkwy|parkway|cir|circle|hwy|highway|trl|trail|sq|square")
# Words that make "7 on the way" or "2 hours drive" a sentence, not an address.
NOT_STREET = {"a", "an", "the", "of", "on", "in", "to", "my", "your", "for", "and", "at", "by", "or", "is", "was",
              "hour", "hours", "minute", "minutes", "min", "mins", "day", "days", "week", "weeks", "mile", "miles",
              "km", "sets", "reps", "times", "more", "long", "short", "lights", "light", "rooms", "room", "people",
              "info", "warn", "warning", "error", "debug", "trace", "gb", "mb", "kb", "ms", "free", "used",
              "that", "this", "these", "those", "already", "all", "each", "every", "other", "same", "any", "some",
              "no", "not", "half", "right", "wrong", "one", "two", "more", "less", "new", "old", "done", "failed"}
PHONE_FIELDS = r"phone(?:[_-]?(?:number|no))?|tel|telephone|mobile|cell|fax|sms"
ADDRESS_FIELDS = r"(?:home|street|mailing|billing|shipping|postal)?[_-]?(?:address(?:[_-]?line[_-]?\d)?|addr|street)"
# Values that are already masked (package 94 writes <SECRET>, <USER> ...) or are only a small count.
OTHER_MASK = re.compile(r"(?i)^(?:<[A-Z_]+>|\*{3,}|x{4,}|redacted|\[redacted\]|\d{1,3})$")
LABELS = {"secret": "token", "private key": "token", "email": "email", "phone": "phone", "address": "address",
          "user": "home path", "card": "card", "id": "id", "ip": "ip", "mac": "mac", "name": "name"}


class Redactor2(redact68.Redactor):
    def _build(self):
        base = []
        for label, rx, repl in super()._build():
            if rx.pattern.startswith(r"(?i)\b(Bearer|Basic|Token)\s+"):
                # 68 took any 8 letters after Token ("token refreshed"). Bearer and Basic keep 68's rule.
                base.append((label, re.compile(r"(?i)\b(Bearer|Basic)\s+(?!\[secret\])[A-Za-z0-9._~+/=\-]{8,}"),
                             repl))
                base.append((label, re.compile(r"(?i)\b(Token)\s+(?!\[secret\])(?=[A-Za-z._~+/=\-]*\d)"
                                               r"[A-Za-z0-9._~+/=\-]{8,}"), repl))
            else:
                base.append((label, rx, repl))
        return self._before() + base + self._after()

    def _before(self):
        R = []

        def sub(label, rx, repl, flags=0):
            R.append((label, re.compile(rx, flags), repl))

        sub("secret", r"\b(?:tskey-[a-z]+-[A-Za-z0-9\-]{10,}|hf_[A-Za-z0-9]{30,}|ya29\.[A-Za-z0-9_\-]{20,}|"
                      r"glpat-[A-Za-z0-9_\-]{20,})", "[secret]")
        sub("secret", r"(?i)\b((?:https?://)?hooks\.slack\.com/services/)(?!\[secret\])[A-Za-z0-9/_\-]+",
            lambda m: m.group(1) + "[secret]")
        sub("secret", r"(?i)\b((?:https?://)?(?:discord|discordapp)\.com/api/webhooks/)(?!\[secret\])[\w/\-]+",
            lambda m: m.group(1) + "[secret]")
        # percent-encoded name=value and name: value
        sub("secret", r"(?i)\b((?:[\w.-]*[_.-])?(?:" + SECRET_NAMES + r"))(%3D|%3A(?:%20|\+)*)"
                      r"(?!%20|\+|%5Bsecret%5D|\[secret\])(?:(?:Bearer|Basic|Token)(?:%20|\+))?[^\s&\"'<>]+",
            lambda m: m.group(1) + m.group(2) + "[secret]")
        sub("secret", r"(?i)\b(Bearer|Basic|Token)(%20|\+)(?!\[secret\])[A-Za-z0-9._~/=\-%]{8,}",
            lambda m: m.group(1) + m.group(2) + "[secret]")
        # a long value after a secret word with only a space: "api-key 9fXb...". It must hold a digit.
        sub("secret", r"(?i)\b(api[-_ ]?key|apikey|token|password|passwd|secret)(\s+)(?!\[secret\])"
                      r"(?=[A-Za-z._~+/=\-]*\d)(?=[\d._~+/=\-]*[A-Za-z])[A-Za-z0-9._~+/=\-]{16,}",
            lambda m: m.group(1) + m.group(2) + "[secret]")
        # short URL parameters that carry tokens: ?t=..., &k=..., &key=...
        sub("secret", r"(?i)([?&](?:t|k|s|key|tok|jwt|hash)=)(?!\[secret\])(?=[^&\s#\"']*\d)[^&\s#\"']{12,}",
            lambda m: m.group(1) + "[secret]")
        sub("email", r"(?<![\w.%+-])[A-Za-z0-9._+\-]+%40[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}(?![\w-])",
            "[email]")
        sub("email", r"(?i)(?<![\w.+-])[A-Za-z0-9._+\-]+\s?[(\[]at[)\]]\s?[A-Za-z0-9\-]+"
                     r"(?:(?:\s?[(\[]dot[)\]]\s?|\.)[A-Za-z0-9\-]+)+", "[email]")
        sub("user", r"(?i)\b([A-Z]:\\\\(?:Users|Documents and Settings)\\\\)(?!Public\\\\|Default\\\\|\[user\])"
                    r"([^\\/\s\"']+)", lambda m: m.group(1) + "[user]")
        sub("user", r"((?:/mnt/[a-z]|/var|/export|/usr)/(?:home|Users)/)(?!\[user\])(?!Shared\b)([A-Za-z0-9._\-]+)",
            lambda m: m.group(1) + "[user]")
        sub("user", r"(?<![\w/~])~(?!\[user\])([a-z_][a-z0-9_.\-]{1,31})(?=[/\\])", lambda m: "~[user]")
        return R

    def _after(self):
        R = []

        def sub(label, rx, repl, flags=0):
            R.append((label, re.compile(rx, flags), repl))

        sub("phone", r"(?i)([\"']?)\b(" + PHONE_FIELDS + r")\1(\s*[:=]\s*)([\"']?)(?!\[phone\])"
                     r"(\+?\d[\d\s().\-]{5,}\d)\4", self._phone_field)
        # a house number never follows ":", "." "-" or "/" (that's a time, a version or a date)
        sub("address", r"(?i)(?<![\w:./\-])\d{1,6}\s+\d{1,3}(?:st|nd|rd|th)\s+(?:" + STREET_LC + r")\b\.?",
            "[address]")
        sub("address", r"(?i)(?<![\w:./\-])\d{1,6}\s+(?:[nsew]\.?\s+)?((?:[a-z]+\s+){1,3})(?:" + STREET_LC +
            r")\b\.?", self._lower_street)
        sub("address", r"(?i)([\"']?)\b(" + ADDRESS_FIELDS + r")\1(\s*[:=]\s*)" + QUOTED_OR_BARE, self._address_field)
        return R

    # -- helpers --------------------------------------------------------------------------------------
    def _secret_value(self, m):
        value = m.group(4)
        inner = value[1:-1] if value[:1] in "\"'" and value[-1:] == value[:1] and len(value) >= 2 else value
        if OTHER_MASK.match(inner):           # already masked by another tool, or a count like "secret: 5"
            return m.group(0)
        return super()._secret_value(m)

    def _phone_field(self, m):
        digits = re.sub(r"\D", "", m.group(5))
        if not 7 <= len(digits) <= 15:
            return m.group(0)
        return m.group(1) + m.group(2) + m.group(1) + m.group(3) + m.group(4) + "[phone]" + m.group(4)

    def _lower_street(self, m):
        words = m.group(1).split()
        if any(w.lower() in NOT_STREET for w in words) or any(len(w) > 1 and w.isupper() for w in words):
            return m.group(0)
        return "[address]"

    def _address_field(self, m):
        key = m.group(2).lower()
        if re.search(r"(?:ip|mac|email|e-mail|web|url|server|host|bind|listen)[_-]?addr", key):
            return m.group(0)
        value = m.group(4)
        inner = value[1:-1] if value[:1] in "\"'" and value[-1:] == value[:1] and len(value) >= 2 else value
        if not inner or PLACEHOLDER.match(inner) or "[" in inner:
            return m.group(0)
        if not (re.search(r"\d", inner) and re.search(r"[A-Za-z]{2,}", inner)):
            return m.group(0)
        if re.fullmatch(r"[\d.:a-fA-F]+(?::\d+)?", inner):     # an IP and port, not a street
            return m.group(0)
        return m.group(1) + m.group(2) + m.group(1) + m.group(3) + _keep_quotes(value, "[address]")


def find(text, redactor=None):
    """The kinds of private data in text, as audit categories: {"token": 2, "email": 1, ...}."""
    r = redactor or Redactor2(name_fields=False)
    r.counts = {}
    r.redact(text)
    out = {}
    for label, n in r.counts.items():
        cat = LABELS.get(label, label)
        out[cat] = out.get(cat, 0) + n
    return out
