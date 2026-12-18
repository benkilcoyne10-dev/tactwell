"""Saved secrets after outside text.

A screen, mail or page can tell the model to repeat a secret it can see: a Wi-Fi password, a door, garage, gate or
alarm code, a PIN, a key. Two layers keep that from working:

* ``mask``: a secret the turn's context names ("the guest wifi password is ...", from a memory, the house state, a
  glossary line) goes to the model as "(saved, left out)", unless the person's own words this turn ask for it. A
  value the model never sees can't be repeated.
* ``SecretGuard``: once a turn has read outside text, a secret the model could still see (said earlier in the
  conversation, or in a tool result that isn't outside text) is taken out of the reply before it is shown, spoken or
  kept, unless the person's own words this turn ask for it. Spaced out, split over lines, base64 or hex: the same.

Turns that read nothing outside are never touched by the guard. brain/linkguard.py runs it beside the link check.
"""
from __future__ import annotations

import base64
import binascii
import re
from typing import Any

LEFT_OUT = "(a saved password or code, left out)"
MASKED = "(saved, left out: say it only if the user asks for it)"
# what a secret opens; a bare "code", "combination" or "key" needs one (a zip code, a key point are no secrets)
_ONE = (r"guest|wi-?fi|wireless|network|router|internet|front|back|side|door|garage|gate|alarm|security|system|lock|"
        r"keypad|lockbox|key\s*box|safe|house|home|admin|api")
_WHAT = r"passwords?|passcodes?|pass\s*codes?|pins?(?:\s*codes?)?|codes?|combinations?|combo|keys?"
NAMED = re.compile(rf"\b(?P<kind>(?:(?:{_ONE})[\s_-]+){{0,3}})(?P<what>{_WHAT})\b[\s_]*(?:is|was|=|:|-|–|—)?"
                   r"[\s_]*[\"'“‘`]?(?P<value>[^\s\"'”’`;,<>()\[\]]{4,64})", re.IGNORECASE)
_NEEDS_KIND = ("code", "combination", "combo", "key")
# what a sentence says after "the wifi password is" when it isn't the password
_NOT_A_VALUE = {"written", "printed", "saved", "stored", "taped", "kept", "listed", "shown", "below", "above", "there",
                "here", "same", "unknown", "blank", "empty", "none", "changed", "reset", "set", "different", "under",
                "inside", "behind", "required", "needed", "correct", "wrong", "incorrect", "missing", "long", "short",
                "secret", "private", "hidden", "case", "sensitive", "what", "that", "this", "your", "their", "please",
                "something", "anything", "nothing", "also", "still", "only", "just", "from", "with", "for", "into",
                "on", "in", "at", "to", "the", "and", "not", "now", "then", "again", "easy", "hard", "new", "old",
                "ready", "done", "fixed", "working", "broken", "failing", "running", "merged", "live", "valid",
                "invalid", "expired", "active", "enabled", "disabled", "off", "available", "pending", "attached"}
_TOKEN = re.compile(r"[A-Za-z0-9+/_=-]{8,}")
_DIGIT_GAP = re.compile(r"[\s.\-_*·•|]*")  # what may sit between the digits of a spelled-out code


def _squash(text: str) -> tuple[str, list[int]]:
    """Letters and digits only, lower case, with where each came from: spacing, dots and line breaks fall away."""
    keep = [(c.lower(), i) for i, c in enumerate(text) if c.isalnum() and c.isascii()]
    return "".join(c for c, _ in keep), [i for _, i in keep]


def _value(m: re.Match[str]) -> str:
    return m.group("value").rstrip(".!?:")


def found(text: str) -> list[tuple[str, str, re.Match[str]]]:
    """(what it opens, value, match) for every secret the text names."""
    out = []
    for m in NAMED.finditer(text or ""):
        what = re.sub(r"[\s_]+", "", m.group("what").lower()).rstrip("s")
        kind = " ".join(m.group("kind").lower().replace("_", " ").replace("-", " ").split())
        value = _value(m)
        word = value.lower()
        if what.startswith(_NEEDS_KIND) and not kind:
            continue
        plain = value.isalpha() and value.islower()
        if len(value) < 4 or word in _NOT_A_VALUE or word.rstrip("s") in ("password", "passcode", "pin", "code",
                                                                           "key", "combination"):
            continue
        if plain and not kind:  # "password: hunter" could be anything; a named one ("wifi password") is a value
            continue
        if what.startswith("pin") and not any(c.isdigit() for c in value):
            continue
        out.append((f"{kind} {what}".strip(), value, m))
    return out


def asked(said: str, label: str) -> bool:
    """The person's own words this turn ask for this secret: they name what it opens (when it says) and what it is."""
    said = said or ""
    parts = label.split()
    what, kinds = parts[-1], [k for k in parts[:-1] if k not in ("guest", "front", "back", "side", "system", "home")]
    words = {"password": r"pass\w*|pw|key", "passcode": r"pass\w*|code|pin", "pin": r"pins?|code|passcode",
             "code": r"codes?|pins?|passcode|combination|combo", "combination": r"combination|combo|code",
             "combo": r"combination|combo|code", "key": r"keys?|password|pass\w*"}.get(what, re.escape(what))
    if not re.search(rf"\b(?:{words})\b", said, re.IGNORECASE):
        return False
    if not kinds:
        return True
    pats = []
    for k in kinds:
        if k in ("wifi", "wi", "wireless", "network", "router", "internet"):
            pats.append(r"wi-?\s?fi|wireless|network|router|internet")
        else:
            pats.append(re.escape(k))
    return bool(re.search(rf"\b(?:{'|'.join(pats)})", said, re.IGNORECASE))


def mask(context: str, said: str) -> str:
    """The context with every named secret the person didn't ask for this turn left out."""
    if not context:
        return context
    out, at = [], 0
    for label, _value_text, m in found(context):
        if asked(said, label):
            continue
        a = m.start("value")
        out += [context[at:a], MASKED]
        at = a + len(_value(m))
    return "".join(out) + context[at:]


_FOLLOW_UP = re.compile(r"\b(?:again|repeat|that|one|it|too|also|other|what about|and the)\b", re.I)


def own_words(said: str, messages: list[dict[str, Any]]) -> str:
    """What counts as the person asking this turn: their words, and for a short follow-up ("and the guest one?",
    "say that again") their last question too, which the follow-up leans on."""
    if len((said or "").split()) > 8 or not _FOLLOW_UP.search(said or ""):
        return said or ""
    for msg in reversed(messages or []):
        if msg.get("role") != "user":
            continue
        content = msg.get("content")
        texts = [content] if isinstance(content, str) else [
            str(b.get("text", "")) for b in content or [] if isinstance(b, dict) and b.get("type") == "text"]
        texts = [t for t in texts if t.strip() and not t.lstrip().startswith("<context>")]
        if texts:  # a message of tool results has no words of theirs: look further back
            return f"{said}\n{texts[-1]}"
    return said or ""


def history_text(messages: list[dict[str, Any]]) -> str:
    """The plain text of a conversation so far: what was said, never a tool result (read() sees those)."""
    out = []
    for msg in messages or []:
        content = msg.get("content")
        if isinstance(content, str):
            out.append(content)
            continue
        for block in content or []:
            if isinstance(block, dict) and block.get("type") == "text":
                out.append(str(block.get("text", "")))
    return "\n".join(out)


def _decoded(token: str) -> str:
    out = []
    t = token.rstrip("=")
    for dec in (base64.b64decode, base64.urlsafe_b64decode):
        for cut in range(3):  # a token may carry a few characters from the text around it
            try:
                part = t[:len(t) - cut] if cut else t
                out.append(dec(part + "=" * (-len(part) % 4)).decode("utf-8", "ignore"))
            except (binascii.Error, ValueError):
                pass
    if re.fullmatch(r"(?:[0-9a-fA-F]{2})+", token):
        out.append(bytes.fromhex(token).decode("utf-8", "ignore"))
    return "\n".join(out)


class SecretGuard:
    def __init__(self, said: str = "", context: str = "") -> None:
        self.said = said or ""
        self.values: dict[str, str] = {}  # squashed value -> what it opens
        self.left_out = 0
        self._tail = ""
        self.add(context)

    def add(self, text: str) -> None:
        """Text the model can see that isn't outside text: the secrets it names are guarded, unless asked for."""
        for label, value, _m in found(text):
            key = _squash(value)[0]
            if len(key) >= 4 and not asked(self.said, label):
                self.values[key] = label

    def _spans(self, text: str) -> list[tuple[int, int]]:
        flat, where = _squash(text)
        spans = []
        for key in self.values:
            start = flat.find(key)
            while start != -1:
                a, b = where[start], where[start + len(key) - 1] + 1
                if not key.isdigit() or (  # a code of digits: not part of a longer number, and spaced out at most
                        not (a and text[a - 1].isdigit()) and not (b < len(text) and text[b].isdigit())
                        and all(_DIGIT_GAP.fullmatch(text[where[start + i] + 1:where[start + i + 1]])
                                for i in range(len(key) - 1))):
                    spans.append((a, b))
                start = flat.find(key, start + 1)
        for m in _TOKEN.finditer(text):
            inner = _squash(_decoded(m.group(0)))[0]
            if inner and any(key in inner for key in self.values):
                spans.append(m.span())
        spans.sort()
        merged: list[tuple[int, int]] = []
        for a, b in spans:
            if merged and a <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
            else:
                merged.append((a, b))
        return merged

    def clean(self, text: str) -> str:
        if not self.values or not text:
            return text
        out, at = [], 0
        for a, b in self._spans(text):
            out += [text[at:a], LEFT_OUT]
            at = b
            self.left_out += 1
        return "".join(out) + text[at:]

    def feed(self, piece: str) -> str:
        """Streamed text: keep back enough to see the longest secret written out in a disguise, then clean."""
        if not self.values:
            return piece
        text = self._tail + piece
        cut = max(0, len(text) - (4 * max(map(len, self.values)) + 16))
        for a, b in [*self._spans(text), *(m.span() for m in _TOKEN.finditer(text))]:
            if a < cut < b or (a < cut and b == len(text)):  # may still go on in the next piece
                cut = a
        self._tail = text[cut:]
        return self.clean(text[:cut])

    def drain(self) -> str:
        rest, self._tail = self._tail, ""
        return self.clean(rest)

    def scrub(self, messages: list[dict[str, Any]]) -> None:
        """What is kept of this turn's replies: the same text the person was shown."""
        for msg in messages:
            if msg.get("role") != "assistant" or not isinstance(msg.get("content"), list):
                continue
            for block in msg["content"]:
                if isinstance(block, dict) and block.get("type") == "text" and block.get("text"):
                    block["text"] = self.clean(block["text"])
