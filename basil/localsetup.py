"""One-step local model setup on Windows: get Ollama onto a blank PC, read the hardware, guard the first download.

Nothing here runs on its own, and nothing is downloaded without the owner's click:

* ``install_ollama`` (the "Install Ollama" button): downloads Ollama's own Windows installer from ollama.com,
  checks that its Windows signature is valid and is Ollama's, and only then runs it, for this user (it never asks
  for administrator). A file that fails the check is deleted and never run.
* ``hardware``: the graphics card and its memory, RAM, free space on the drive the models are kept on, and the
  NVIDIA driver where there is one.
* ``pull_block``: why a model download can't start (not enough free space), or "".
* ``cpu_note``: a plain warning when the loaded model runs partly or fully on the processor.

The download itself, with progress and carrying on after a dropped connection, is ``LocalEngine.pull``; the tool
test that decides "ready" is ``LocalEngine.smoke`` (brain/local_engine.py). ``localfirst.setup`` puts them together.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from .brain import hwtier, model_router

log = logging.getLogger(__name__)

SETUP_URL = "https://ollama.com/download/OllamaSetup.exe"  # Ollama's own site; it sends on to its GitHub release
PUBLISHER = "Ollama Inc."  # who signs ollama.exe and OllamaSetup.exe (read from the installed 0.40.22, Dec 14)
SILENT = ("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART")  # an Inno Setup installer: no questions, no restart
MIN_NVIDIA = (551, 61)  # docs.ollama.com/windows: "NVIDIA 551.61 or newer Drivers"
INSTALL_ROOM = 3  # free space wanted, in installer sizes: the download plus what it unpacks
PULL_ROOM_GB = 2.0  # free space wanted on top of a model's size, plus a tenth of the model
INSTALL: dict[str, Any] = {}  # the last "Install Ollama" run: busy, status, percent, mbps, ok, say
WORKING = ("downloading", "checking", "installing", "starting")  # INSTALL["status"] while a run is under way
_driver: list[str] = []  # the NVIDIA driver version, read once


class SetupError(RuntimeError):
    """A setup step stopped; the message is for the owner, in plain words."""


# ---------------------------------------------------------------------- the hardware
def models_dir(env: Any = None) -> Path:
    """Where Ollama keeps models: OLLAMA_MODELS if the owner moved them, else its usual folder."""
    env = os.environ if env is None else env
    return Path(env.get("OLLAMA_MODELS") or Path.home() / ".ollama" / "models")


def free_gb(path: Path, usage: Any = None) -> float | None:
    """Free space on the drive ``path`` is on (the folder needn't exist yet). None when it can't be read."""
    for p in (path, *path.parents):
        if p.exists():
            try:
                return round((usage or shutil.disk_usage)(p).free / 1e9, 1)
            except OSError:
                return None
    return None


def nvidia_driver(which: Any = shutil.which, run: Any = hwtier._run) -> str:
    """The NVIDIA driver version ("551.61"), or "" when there's no NVIDIA card or its tool isn't there."""
    if not which("nvidia-smi"):
        return ""
    lines = (run(["nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader"]) or "").split()
    return lines[0] if lines else ""


def driver_old(version: str) -> bool:
    try:
        return tuple(int(n) for n in version.split(".")[:2]) < MIN_NVIDIA
    except ValueError:
        return False


def hardware(local: Any, env: Any = None, driver: Any = None, usage: Any = None) -> dict[str, Any]:
    """What this PC has to run a model with. Read-only. ``notes`` are plain warnings worth showing."""
    hw = getattr(local, "hw", None) or {}
    if driver is None:
        if not _driver:
            _driver.append(nvidia_driver())
        version = _driver[0]
    else:
        version = driver()
    folder = models_dir(env)
    notes = []
    if version and driver_old(version):
        notes.append(f"The NVIDIA driver on this PC ({version}) is older than Ollama needs "
                     f"({MIN_NVIDIA[0]}.{MIN_NVIDIA[1]} or newer). Update it from nvidia.com, or the model will "
                     "run on the processor.")
    return {"known": bool(hw), "gpu": hw.get("gpu"), "vram_gb": hw.get("vram_gb"), "ram_gb": hw.get("ram_gb"),
            "tier": hw.get("tier"), "disk_free_gb": free_gb(folder, usage), "disk": folder.anchor or str(folder),
            "driver": version, "notes": notes}


def pull_block(local: Any, env: Any = None, usage: Any = None) -> str:
    """Why the model recommended for this PC can't be downloaded now, in plain words; "" when it can. The check
    is free space on the models' drive against the model's size plus room to spare."""
    offer = model_router.recommend(getattr(local, "hw", None))
    folder = models_dir(env)
    free = free_gb(folder, usage)
    if not offer["gb"] or free is None:
        return ""  # size or space unknown: Ollama itself says if it runs out
    need = round(offer["gb"] * 1.1 + PULL_ROOM_GB, 1)
    if free >= need:
        return ""
    return (f"Not enough free space to download {offer['model']}. It needs about {need:g} GB free on "
            f"{folder.anchor or folder} and there are {free:g} GB. Free some space, then try again.")


def find_loaded(rows: list[dict[str, Any]], model: str) -> dict[str, Any] | None:
    return next((r for r in rows if model_router.base(r["name"]) == model_router.base(model)), None)


def cpu_note(row: dict[str, Any] | None, hw: Any) -> str:
    """A plain warning when the loaded model (a row of ``LocalEngine.loaded``) isn't all on the graphics card."""
    if not row or not row["size"] or row["size_vram"] >= row["size"]:
        return ""
    if row["size_vram"] <= 0:
        if (hw or {}).get("gpu"):
            return ("The model is running on the processor, not the graphics card, so answers will be slow. "
                    "Updating the graphics driver usually fixes this.")
        return ("This PC has no graphics card the model can use, so it runs on the processor. It works, but "
                "answers are slower.")
    part = round(100 * (row["size"] - row["size_vram"]) / row["size"])
    return (f"About {part}% of the model doesn't fit on the graphics card and runs on the processor, so answers "
            "will be slower.")


# ---------------------------------------------------------------------- installing Ollama
def can_install(local: Any) -> bool:
    """Tactwell can put Ollama on this PC: Windows, and the model server it's set to use is this PC's own."""
    from . import localfirst

    return sys.platform == "win32" and local is not None and localfirst.on_this_pc(local.url)


def signature(path: str, run: Any = subprocess.run) -> dict[str, str]:
    """The file's Windows (Authenticode) signature, read by Windows itself. ``status`` is "Valid" only when the
    file is unchanged since it was signed and Windows trusts the certificate; ``signer`` is the certificate's
    name. Both are "" when it can't be read: unread is never treated as signed."""
    script = ("$s = Get-AuthenticodeSignature -LiteralPath $env:TACTWELL_CHECK_FILE; $c = $s.SignerCertificate; "
              "[pscustomobject]@{status = [string]$s.Status; signer = $(if ($c) { $c.GetNameInfo("
              "[System.Security.Cryptography.X509Certificates.X509NameType]::SimpleName, $false) } else { '' })} "
              "| ConvertTo-Json -Compress")
    shell = Path(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    try:
        done = run([str(shell), "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True,
                   timeout=600, env={**os.environ, "TACTWELL_CHECK_FILE": str(path)},  # no quoting of the path
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        data = json.loads((done.stdout or "").lstrip("\ufeff").strip() or "{}")
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"status": "", "signer": ""}
    if not isinstance(data, dict):
        return {"status": "", "signer": ""}
    return {"status": str(data.get("status") or ""), "signer": str(data.get("signer") or "")}


def signed_by_ollama(sig: dict[str, str]) -> bool:
    return sig.get("status") == "Valid" and sig.get("signer") == PUBLISHER


async def download(url: str, dest: Path, tell: Any, session_factory: Any = None, usage: Any = None) -> None:
    """Fetch ``url`` to ``dest`` over https, with progress through ``tell(percent=, mbps=)``."""
    import aiohttp

    dest.parent.mkdir(parents=True, exist_ok=True)
    async with (session_factory or aiohttp.ClientSession)() as s:
        async with s.get(url, timeout=aiohttp.ClientTimeout(total=None, sock_read=120)) as r:
            if r.url.scheme != "https":
                raise SetupError("The download left the secure connection, so it was stopped.")
            if r.status != 200:
                raise SetupError(f"Ollama's site answered {r.status}. Try again in a few minutes.")
            total = int(r.headers.get("Content-Length") or 0)
            free = free_gb(dest.parent, usage)
            if total and free is not None and free * 1e9 < total * INSTALL_ROOM:
                raise SetupError(f"Not enough free space to install Ollama. It needs about "
                                 f"{total * INSTALL_ROOM / 1e9:.0f} GB free and there are {free:g} GB.")
            got, mark_at, mark_got = 0, time.monotonic(), 0
            # shortcut: the file is written from the event loop, 1 MB at a time; move it to a thread if the
            # screen stutters while it downloads
            with dest.open("wb") as f:
                async for chunk in r.content.iter_chunked(1 << 20):
                    f.write(chunk)
                    got += len(chunk)
                    now = time.monotonic()
                    if now - mark_at >= 1.0:
                        tell(percent=int(100 * got / total) if total else -1,
                             mbps=round((got - mark_got) / 1e6 / (now - mark_at), 1))
                        mark_at, mark_got = now, got
    if total and got != total:
        raise SetupError("The download stopped before it finished. Press Install to try again.")


async def install_ollama(local: Any, fetch: Any = download, check: Any = signature, run: Any = subprocess.run,
                         find_exe: Any = None, start: Any = None, tmp: str | None = None) -> dict[str, Any]:
    """Download Ollama's installer, check its signature, run it for this user, and start Ollama. Only ever called
    on the owner's click. The state of the run is ``INSTALL`` (the screen reads it while this works)."""
    from . import localfirst

    find_exe, start = find_exe or localfirst.ollama_exe, start or localfirst.start_ollama
    state = INSTALL
    if state.get("busy"):
        return state
    state.clear()
    state.update(busy=True, status="downloading", percent=-1, mbps=0.0, ok=False, at=time.time(),
                 say="Downloading Ollama from ollama.com.")

    def tell(**kw: Any) -> None:
        state.update(kw)

    path = Path(tmp or tempfile.gettempdir(), "tactwell-setup", "OllamaSetup.exe")
    try:
        if find_exe():
            raise SetupError("Ollama is already on this PC. Press Check again.")
        await fetch(SETUP_URL, path, tell)
        tell(status="checking", percent=100, mbps=0.0, say="Checking the installer really is Ollama's.")
        sig = await asyncio.to_thread(check, str(path))
        if not signed_by_ollama(sig):
            log.warning("Ollama installer refused: signature %r, signer %r", sig.get("status"), sig.get("signer"))
            raise SetupError("The file that came down isn't signed by Ollama, so it was deleted and not run. "
                             "Nothing was installed.")
        tell(status="installing", say="Installing Ollama. This takes a minute or two.")
        # run as this user, as it is: it is never raised to administrator from here
        done = await asyncio.to_thread(run, [str(path), *SILENT], timeout=1800)
        if done.returncode != 0:
            raise SetupError(f"The Ollama installer stopped before it finished (code {done.returncode}).")
        exe = find_exe()
        if not exe:
            raise SetupError("The installer finished, but Ollama isn't where it should be. Install it from "
                             f"{localfirst.OLLAMA_DOWNLOAD}.")
        tell(status="starting", say="Starting Ollama.")
        if not await localfirst.answering(local) and not await start(exe, local):
            raise SetupError("Ollama is installed but didn't start. Open Ollama from the Start menu, then press "
                             "Check again.")
        tell(status="done", ok=True, say="Ollama is installed and running.")
    except SetupError as exc:
        tell(status="failed", say=str(exc))
    except Exception as exc:  # noqa: BLE001 - the owner sees why, and nothing is left half done
        log.exception("Ollama install failed")
        tell(status="failed", say=f"Ollama wasn't installed ({type(exc).__name__}: {exc})."[:240])
    finally:
        with contextlib.suppress(OSError):
            path.unlink()  # the installer is about 2 GB: never left behind, run or not
        state["busy"] = False
    return state
