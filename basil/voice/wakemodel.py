"""The hands-free mic's wake-word model: Vosk's small English model, fetched on the user's yes.

``python -m basil wake-download`` (the installer's hands-free mic step) downloads the model's zip from Alpha Cephei's
own page, keeps it only when its size and SHA-256 match the ones recorded here, and unpacks it into
voices/vosk-model-small-en-us-0.15, where the app finds it (basil/config.py, mic_default). Tactwell doesn't ship it.
The model is Apache 2.0. It listens only for "hey <name>" / "okay <name>" (basil/voice/turns.py, VoskWakeGate).
"""
from __future__ import annotations

import hashlib
import shutil
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Callable

NAME = "vosk-model-small-en-us-0.15"
URL = f"https://alphacephei.com/vosk/models/{NAME}.zip"
SIZE = 41_205_931  # bytes of the zip (checked download, Dec 8 2026)
SHA256 = "30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498"
LICENSE = "Apache 2.0"
TERMS = (f"The wake-word model is Vosk's small English model ({LICENSE}), made by Alpha Cephei, not part of Tactwell.\n"
         f"Download: about 40 MB from {URL}, unpacked into voices\\{NAME} on this PC.")
LIMIT = 200_000_000  # unpacked bytes: a zip that grows past this is not this model


def folder(voices: str | Path = "voices") -> Path:
    return Path(voices) / NAME


def ready(voices: str | Path = "voices") -> bool:
    return (folder(voices) / "am").is_dir()


def _unpack(zip_path: Path, dest: Path) -> None:
    """Every file under the zip's one top folder NAME/, into ``dest``; any other path stops it."""
    total = 0
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            parts = PurePosixPath(info.filename.replace("\\", "/")).parts
            if not parts or parts[0] != NAME or any(p in ("..", "") or ":" in p for p in parts):
                raise RuntimeError(f"the model zip has an unexpected path ({info.filename}), so nothing was kept")
            if info.is_dir() or len(parts) == 1:
                continue
            total += info.file_size
            if total > LIMIT:
                raise RuntimeError("the model zip unpacks bigger than expected, so nothing was kept")
            out = dest.joinpath(*parts[1:])
            out.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, out.open("wb") as dst:
                shutil.copyfileobj(src, dst)


def download(voices: str | Path = "voices", *, opener: Callable[..., Any] = urllib.request.urlopen,
             progress: Callable[[str], None] = lambda text: None) -> Path:
    """Fetch, check and unpack the model; returns its folder. Already there: nothing is fetched."""
    target = folder(voices)
    if ready(voices):
        return target
    if not SHA256 or not SIZE:
        raise RuntimeError("this release has no checksum for the wake-word model, so it won't download it")
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.parent / f"{NAME}.zip.part"
    staging = target.parent / f"{NAME}.unpacking"
    seen, got = hashlib.sha256(), 0
    try:
        progress(f"{NAME}.zip")
        request = urllib.request.Request(URL, headers={"User-Agent": "tactwell"})
        with opener(request, timeout=300) as reply, part.open("wb") as out:
            while chunk := reply.read(1 << 20):
                got += len(chunk)
                if got > SIZE:
                    break
                seen.update(chunk)
                out.write(chunk)
        if got != SIZE or seen.hexdigest() != SHA256:
            raise RuntimeError("the model didn't arrive as expected, so it was thrown away")
        shutil.rmtree(staging, ignore_errors=True)
        _unpack(part, staging)
        if not (staging / "am").is_dir():
            raise RuntimeError("the model zip has no am folder, so nothing was kept")
        shutil.rmtree(target, ignore_errors=True)
        staging.replace(target)
    finally:
        part.unlink(missing_ok=True)
        shutil.rmtree(staging, ignore_errors=True)
    return target
