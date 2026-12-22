"""The one place the product and assistant name lives.

NAME is the product (installer, window, README). The assistant is called NAME too until the user picks another name:
``assistant()`` is what people see, hear and say. INTERNAL is the name the source still spells in its strings and
intent patterns, so nothing outside the program may carry it: ``said`` renames on the way out (screens, voice, push,
model prompts, logs) and ``heard`` renames on the way in (speech and typed words).
"""
from __future__ import annotations

import re
from typing import Any

NAME = "Tactwell"
INTERNAL = "Basil"
IDENT = NAME.lower()
# how speech to text writes NAME (Whisper base.en without a hint: "Tacked Well")
_MISHEARD = ("tact well", "tact-well", "tacked well", "tackedwell", "tacked-well", "tackwell", "tack well", "tacwell")
# The bare word. Not a value that is only the name in quotes (a page key), and not part of a link (/?tab=, #).
_SAID = r'(?<![=#/])(?!(?<=")%s")(?:(?<=\\n)|\b)%s(?![A-Za-z_])' % (INTERNAL, INTERNAL)
_SAID_TEXT = re.compile(_SAID)
# other people's names and words: a reply drafted to someone called Basil is sent as it is shown
_THEIRS = ("draft", "from", "to", "reply_to", "sender", "subject", "snippet")
_SAID_BYTES = re.compile((r'("(?:%s)": "(?:[^"\\]|\\.)*")|' % "|".join(_THEIRS) + _SAID).encode())

NAME_MIN, NAME_MAX = 4, 24
_SHAPE = re.compile(r"[A-Za-z]+(?:['-][A-Za-z]+)*(?: [A-Za-z]+(?:['-][A-Za-z]+)*)?")
# everyday words (and other assistants' names) that people say anyway: as a name they would wake it all day
_COMMON = frozenset("""about after again alexa alright assistant baby back because been before being bixby both buddy
call came cancel come computer confirm cortana could does done dont door down dude each even evening ever every first
from gemini give going gone good google great guys have hear hello help here hers home honey house into jarvis just
keep kitchen know last leave left light lights like listen little look made make many mate maybe mine more morning
most much music must name need never next nice night nobody none nothing okay once only open other over party pause
phone play please really right room said same says send show shut siri some something sorry still stop such sure take
talk tell television than thank thanks that their them then thermostat there these they thing think this those time
timer today told tomorrow tonight took turn very volume wait wake want watch weather week well went were what when
where which while will window with work would yeah year yesterday your yours zero three four five seven eight nine
actually alarm announce anyway attention bathroom bedroom bedtime broadcast check close dim fast front garage goodbye
higher less living lock lockdown louder lower lock mute nope off pardon question quiet radio ready remember repeat
screen seriously set silence sleep slow softer start status switch system unlock unmute
""".split())
# another assistant's name, or a greeting, anywhere in the name
_BARRED = frozenset("alexa siri google cortana bixby hey hi ok okay".split())
_HI = r"\b(?:hey|hi|okay|ok|yo|hello)\b[,.!?]?\s+"


def _address(name: str) -> tuple[re.Pattern[str], ...]:
    """A chosen name counts only where someone is being spoken to ("Hey Maple", a first word "Maple, ..."), so a
    friend or a thing of that name elsewhere in a sentence stays as said."""
    word = r"[\s-]+".join(re.escape(part) for part in re.split(r"[ -]", name))
    return (re.compile(r"(%s)%s(?![\w-])" % (_HI, word), re.I),
            re.compile(r"^(\W*)%s(?=\s*[,.!?:]|\s*$)" % word, re.I))


_ANYWHERE = re.compile(r"\b(?:%s)\b" % "|".join(re.escape(w) for w in (IDENT, *_MISHEARD)), re.I)
# someone saying the source's own name to an assistant that is called something else: it must not wake it
_NOT_INTERNAL = re.compile(r"(^\W*|%s)%s\b" % (_HI, INTERNAL), re.I)
_assistant = NAME
_patterns: tuple[re.Pattern[str], ...] = ()


def check_name(value: Any) -> str:
    """The name as it will be stored, or ValueError with a message for the person who typed it."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Type a name, or skip to keep the current one.")
    if any(not c.isprintable() for c in value):
        raise ValueError("A name can't contain line breaks or control characters.")
    name = " ".join(value.split())
    if len(name) > NAME_MAX:
        raise ValueError(f"That name is too long. Use {NAME_MAX} characters or fewer.")
    if not _SHAPE.fullmatch(name):
        raise ValueError("Use one or two words made of the letters A to Z (an apostrophe or hyphen is fine).")
    if sum(c.isalpha() for c in name) < NAME_MIN:
        raise ValueError(f"That name is too short and would wake by mistake. Use at least {NAME_MIN} letters.")
    words = re.split(r"[ '-]", name.lower())
    if _BARRED.intersection(words):
        raise ValueError("A name can't include a greeting or another assistant's name. Choose a different one.")
    if all(w in _COMMON or len(w) < 3 for w in words):
        raise ValueError("That is an everyday word, so it would wake by mistake. Choose a more unusual name.")
    if INTERNAL.lower() in name.lower() and name.lower() != INTERNAL.lower():
        raise ValueError(f"A name can't contain \"{INTERNAL}\" unless that is the whole name.")
    return name[0].upper() + name[1:]


def assistant() -> str:
    return _assistant


def set_assistant(value: str | None) -> str:
    """Use this name from now on; None or a name that fails the check means the product name."""
    global _assistant, _patterns
    try:
        _assistant = check_name(value)
    except ValueError:
        _assistant = NAME
    if _assistant.lower() == IDENT:
        _assistant = NAME
    _patterns = () if _assistant in (NAME, INTERNAL) else _address(_assistant)
    return _assistant


def spoken_forms() -> tuple[str, ...]:
    """How a speech model with a fixed word list would write the name (the offline wake gate)."""
    return ("tact well",) if _assistant == NAME else (_assistant.lower().replace("-", " "),)


def not_internal(text: str) -> str:
    """For raw speech-to-text, before ``heard``: when the assistant is called something else, "Hey Basil" is left
    as words that wake nothing."""
    if _assistant == INTERNAL or not text:
        return text
    return _NOT_INTERNAL.sub(r"\1bay-sil", text)


def said(value: Any) -> Any:
    """``value`` (text, bytes, or lists and dicts of them) with the public name. A string that is only the name is a
    key, and stays."""
    if isinstance(value, str):
        return value if value == INTERNAL else _SAID_TEXT.sub(lambda _m: _assistant, value)
    if isinstance(value, bytes):
        return _SAID_BYTES.sub(lambda m: m[1] or _assistant.encode(), value)
    if isinstance(value, list):
        return [said(v) for v in value]
    if isinstance(value, dict):
        return {k: v if k in _THEIRS and isinstance(v, str) else said(v) for k, v in value.items()}
    return value


def heard(text: str) -> str:
    """What was said or typed, with the assistant's name written the way the intent patterns spell it."""
    if not text:
        return text
    if _assistant == NAME:
        return _ANYWHERE.sub(INTERNAL, text)
    for pattern in _patterns:
        text = pattern.sub(lambda m: m.group(1) + INTERNAL, text)
    return text
