"""Which hotkeys are allowed, and which windows are never read. No Windows calls, so every rule has a plain test."""
from __future__ import annotations

import re
from collections.abc import Iterable

MODS = {"alt": 1, "ctrl": 2, "shift": 4, "win": 8}
NAMED = {"space": 0x20, "enter": 0x0D, "tab": 0x09, "insert": 0x2D, "home": 0x24, "end": 0x23, "pageup": 0x21,
         "pagedown": 0x22, "`": 0xC0, "-": 0xBD, "=": 0xBB, "[": 0xDB, "]": 0xDD, "\\": 0xDC, ";": 0xBA, "'": 0xDE,
         ",": 0xBC, ".": 0xBE, "/": 0xBF}
# tried in order until one is free, when the person hasn't picked their own
DEFAULT_KEYS = ("Alt+Shift+Space", "Ctrl+Alt+Space", "Ctrl+Alt+J")

# Never read, whatever the settings say: password managers and Windows' own sign-in windows.
ALWAYS_BLOCKED = frozenset("""1password agilebits.onepassword bitwarden keepass keepassxc lastpass dashlane protonpass
    proton-pass nordpass enpass roboform keeperpasswordmanager keeper credentialuibroker consent lockapp logonui
    windows-security securityhealthsystray authenticator""".split())
# Other people's messages: not read unless the person says "read it this once" for this window.
CHAT = frozenset("""signal whatsapp whatsapp.root telegram discord slack ms-teams teams olk outlook thunderbird
    messenger skype zoom element wechat line viber mailspring hxoutlook phoneexperiencehost yourphone""".split())
CHAT_WHY = "Chat and mail apps aren't read unless you say so, this once."
BROWSERS = frozenset("chrome msedge firefox brave opera opera_gx vivaldi chromium arc librewolf waterfox zen tor iexplore "
                     "duckduckgo floorp thorium".split())
# The private window's own words, in the languages the browsers ship most. Looked for only in what the browser adds to
# the title (after the page's own title) and on its toolbar, so a page about privacy isn't mistaken for one.
PRIVATE = re.compile(r"incogni|inkogni|inc[oó]gnit|inprivate|private|privat|priv[eé]|privad[ao]|privata|приват|инкогнито|"
                     r"シークレット|プライベート|无痕|無痕|隐私|隱私|시크릿", re.I)

# the badge a browser puts by its address bar in a private window ("Incognito", "InPrivate", "Incognito (2)")
PRIVATE_BUTTON = re.compile(r"(?:" + PRIVATE.pattern + r")[\w ]{0,20}(?:\(\d+\))?$", re.I)


def parse_hotkey(text: str) -> tuple[int, int]:
    """"Alt+Shift+Space" -> (modifiers, key) for RegisterHotKey. ValueError says what's wrong in plain words."""
    parts = [p.strip().lower() for p in str(text or "").split("+") if p.strip()]
    mods, keys = 0, []
    for part in parts:
        part = {"control": "ctrl", "windows": "win", "meta": "win", "option": "alt"}.get(part, part)
        if part in MODS:
            mods |= MODS[part]
        else:
            keys.append(part)
    if len(keys) != 1:
        raise ValueError("Pick one key together with Ctrl, Alt or Shift.")
    key = keys[0]
    if mods & MODS["win"]:
        raise ValueError("Windows keeps the Windows key for itself. Use Ctrl, Alt or Shift.")
    if fkey := re.fullmatch(r"f([1-9]|1\d|2[0-4])", key):
        code = 0x6F + int(fkey[1])
        if code == 0x7B:
            raise ValueError("Windows keeps F12 for itself.")
    elif re.fullmatch(r"[a-z0-9]", key):
        code = ord(key.upper())
    elif key in NAMED:
        code = NAMED[key]
    else:
        raise ValueError(f"\"{key}\" can't be used as a hotkey.")
    if not mods & (MODS["ctrl"] | MODS["alt"]):  # a bare or shifted key would swallow ordinary typing
        raise ValueError("Add Ctrl or Alt, so it doesn't take a key you type with.")
    if (mods, code) in ((1, 0x09), (1, 0x20), (2, 0x43), (2, 0x56), (2, 0x58), (2, 0x5A), (2, 0x41), (2, 0x53), (1, 0x73)):
        raise ValueError("That one already does something in every app. Pick another.")
    return mods, code


def show_hotkey(text: str) -> str:
    """The same hotkey written one way: Ctrl+Alt+Shift+Key."""
    mods, _ = parse_hotkey(text)
    key = next(p.strip() for p in text.split("+") if p.strip() and p.strip().lower() not in
               (*MODS, "control", "windows", "meta", "option"))
    names = {"pageup": "PageUp", "pagedown": "PageDown"}
    return "+".join([name.capitalize() for name in ("ctrl", "alt", "shift") if mods & MODS[name]]
                    + [names.get(key.lower(), key.capitalize())])


def app_key(name: str) -> str:
    """"C:\\...\\Signal.exe" or "Signal" -> "signal"."""
    base = re.split(r"[\\/]", str(name or "").strip().lower())[-1]
    return base.removesuffix(".exe")[:80]


def why_not(app: str, blocked: Iterable[str] = (), once: bool = False) -> str:
    """The reason this app is never read, or "" when it may be. An app that can't be named is never read. ``once``: the
    person asked to read this one chat or mail window; their own list and the always-blocked apps still win."""
    key = app_key(app)
    if not key:
        return "Windows wouldn't say which app this is, so nothing was read."
    if key in ALWAYS_BLOCKED:
        return "Password and sign-in windows are never read."
    if key in {app_key(b) for b in blocked}:
        return "This app is on your never-read list."
    if key in CHAT and not once:
        return CHAT_WHY
    return ""


def is_browser(app: str) -> bool:
    return app_key(app) in BROWSERS


def private_title(title: str) -> bool:
    """Does the part of a window title the browser itself adds say this is a private window?"""
    clean = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2060]", "", str(title or ""))
    parts = re.split(r"\s[-\u2013\u2014]\s*", clean)
    own = " ".join(parts[-2:] if len(parts) > 2 else parts[-1:])
    return bool(PRIVATE.search(own))


# ---------------------------------------------------------------- secrets in what was read
# What a screen shows that is never passed on, even from an app that may be read: the label stays, the value goes.
_LABELLED = re.compile(r"(?i)((?<![a-z])(?:password|passwd|passcode|pwd|pin|secret|api[ _-]?key|access[ _-]?key|token|"
                       r"recovery code|security code|cvv|cvc)s?(?![a-z])\s*(?:is|:|=|-)\s*)(\"[^\"\n]+\"|'[^'\n]+'|\S+)")
_KEYS = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|AKIA[0-9A-Z]{16}|"
                   r"xox[abposr]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{35}|glpat-[A-Za-z0-9_-]{20})")
_PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S)
# a sign-in or verification code a site texted or mailed: "Your verification code is 482913", "G-482913 is your code"
_DIGITS = r"(?:[A-Z]-)?(?:\d{3,4}[ -]\d{3,4}|\d{4,8})\b"
_NOT_SIGN_IN = "".join(f"(?<!{w} )" for w in ("zip", "postal", "area", "error", "exit", "status"))
_CODE_AFTER = re.compile(r"(?i)(" + _NOT_SIGN_IN + r"\b(?:code|otp|passcode)\b\s*(?:is|was)?\s*[:=#-]?\s*)" + _DIGITS)
_CODE_BEFORE = re.compile(r"\b" + _DIGITS + r"(?=\s+is your\b[^\n]{0,40}\bcode\b)", re.I)
_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_CARD = re.compile(r"\b(?:\d{4}([ -]?)\d{4}\1\d{4}\1\d{1,7}|\d{4}[ -]?\d{6}[ -]?\d{4,5}|\d{13,19})\b")


def _luhn(digits: str) -> bool:
    total = 0
    for i, d in enumerate(reversed(digits)):
        n = int(d) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def scrub(text: str) -> str:
    """What was read, with passwords, keys, card and social security numbers taken out. Shown to the person this
    way too, so what they see is what the model gets."""
    from ..redact import MASK, redact

    out = _PRIVATE_KEY.sub(MASK, redact(text))
    out = _LABELLED.sub(lambda m: m.group(1) + MASK, out)
    out = _CODE_BEFORE.sub(MASK, _CODE_AFTER.sub(lambda m: m.group(1) + MASK, out))
    out = _KEYS.sub(MASK, _SSN.sub(MASK, out))
    return _CARD.sub(lambda m: MASK if _luhn(re.sub(r"\D", "", m.group())) else m.group(), out)
