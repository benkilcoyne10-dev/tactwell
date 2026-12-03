"""The Anthropic API key box: save or remove ANTHROPIC_API_KEY in .env and switch Claude on without a restart.

The key goes one way only. Nothing here returns it, logs it or puts it in an error: a screen learns set / not set.
No call to Anthropic is made to check it; the first thing the person asks does that.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from .config import load_dotenv
from .redact import remember

NAME = "ANTHROPIC_API_KEY"
# letters, digits, - and _ only: no space, newline, quote or # can reach .env and add or break a line
_SHAPE = re.compile(r"[A-Za-z0-9_-]{16,512}")
_LINE = re.compile(rb"(?m)^((?:\xef\xbb\xbf)?[ \t]*(?:export )?ANTHROPIC_API_KEY[ \t]*=)[^\r\n]*")
NOT_HERE = "Basil wasn't started with a .env file, so the key can't be saved from here."
ELSEWHERE = ("The key in use didn't come from .env (it's set in Windows, or .env changed since Basil started). "
             "Change it there, then restart Basil.")
BAD = "That doesn't look like an API key. Paste only the key, with no spaces or line breaks."


def status(env_file: str) -> dict[str, Any]:
    live = os.environ.get(NAME, "")
    why = ""
    if not env_file:
        why = NOT_HERE
    elif live and live != load_dotenv(env_file, {}).get(NAME, ""):
        why = ELSEWHERE
    return {"set": bool(live), "editable": not why, "why": why}


def save(env_file: str, key: Any) -> None:
    """Write ``key`` ("" removes it) into .env, every other byte kept, and put it in this process's environment."""
    if not isinstance(key, str) or (key and not _SHAPE.fullmatch(key)):
        raise ValueError(BAD)
    if why := status(env_file)["why"]:
        raise ValueError(why)
    remember([key])  # from here on it is blanked out of logs and error bodies
    path = Path(env_file)
    data = path.read_bytes() if path.is_file() else b""
    new, found = _LINE.subn(lambda m: m.group(1) + key.encode(), data)
    if not found and key:
        eol = b"\r\n" if b"\r\n" in data else b"\n"
        gap = eol if data and not data.endswith(b"\n") else b""
        new = data + gap + f"{NAME}={key}".encode() + eol
    if new != data:
        temp = path.with_name(path.name + ".new")  # git ignores .env.*
        try:
            temp.write_bytes(new)
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
    if key:
        os.environ[NAME] = key
    else:
        os.environ.pop(NAME, None)


def forget_clients(app: Any) -> None:
    """Clients made with the old key are dropped; the next call makes one with what the environment holds now."""
    for holder in (app.brain, getattr(app.vision, "analyzer", None)):
        if holder is not None and not holder._given:
            holder._client = None
