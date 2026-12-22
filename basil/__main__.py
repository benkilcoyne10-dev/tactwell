"""Command line: ``python -m basil <command>`` (or just ``basil <command>`` once installed).

serve           run the HUD server (default)
chat            talk to Basil in the terminal
doctor          check settings, keys, optional packages and hardware
set-pin         hash a PIN for BASIL_PIN_HASH (the PIN itself is never stored)
skills ...      list / show / approve / revoke skills
tasks           show the task board and open loops
mcp             show the MCP servers in config/mcp.json and the tools they expose
import-health   import a Garmin / food-log CSV or a .fit file
briefing        print the morning briefing
checkin         run a check-in now
mindmap         print the mind map; --refresh files new items, --import re-reads a board export
frigate-config  write a starting Frigate config from camera names and IPs
google-auth     sign in to Google once (read-only scopes) and save the token
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import faulthandler
import importlib.util
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any, Sequence

from . import atomic
from .brand import NAME, said
from .config import Settings
from .security import hash_pin

OPTIONAL = [
    ("faster_whisper", "speech to text (faster-whisper)"),
    ("piper", "local text to speech (piper-tts)"),
    ("sounddevice", "local microphone and speaker"),
    ("cv2", "RTSP / webcam frames (opencv)"),
    ("paho", "Frigate events over MQTT (paho-mqtt)"),
    ("pychromecast", "Google Cast speakers"),
    ("googleapiclient", "Google Calendar and Gmail"),
    ("garminconnect", "Garmin Connect sync"),
    ("fitparse", ".fit file import"),
    ("yaml", "seed profile (pyyaml)"),
]


def _print(data: Any) -> None:
    if isinstance(data, str):
        print(data)
    else:
        print(json.dumps(data, indent=2, default=str))


def _app(settings: Settings, **kwargs: Any) -> Any:
    from .app import BasilApp

    return BasilApp(settings, background=False, **kwargs)


def above_normal_priority() -> bool:
    """Basil's voice is the interactive thing on this PC: a step above other work there (a test run, a Claude Code
    session), so his first words don't wait on it. His opening clip took 0.6-1.2 s, but 2.0-2.6 s while other
    work ran (10:25-10:35, one of them a Claude Code run Basil had filed). Windows' ABOVE_NORMAL class, not HIGH: his
    work comes in short bursts and nothing else is starved. False anywhere else, or if Windows says no."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        kernel = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined]  # its own copy: argtypes set here stay here
        # handles are pointer-sized: left as ctypes' default int, GetCurrentProcess's -1 came out cut to 32 bits and
        # the call failed quietly (13:01 restart: still Normal)
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel.SetPriorityClass.restype = ctypes.c_int
        return bool(kernel.SetPriorityClass(kernel.GetCurrentProcess(), 0x00008000))  # ABOVE_NORMAL_PRIORITY_CLASS
    except Exception:  # noqa: BLE001 - priority is a nicety, never a reason not to start
        return False


def watch_python_pauses(longest_s: float = 0.1) -> None:
    """A line in basil.log whenever Python's garbage collector holds everything up longer than ``longest_s``: Basil's
    voice is fed from Python, and a long pause is a dropout ("choppy"). Evidence for the speaker's buffer size."""
    import gc

    started = [0.0]
    log = logging.getLogger("basil.pauses")

    def watch(phase: str, info: dict[str, Any]) -> None:
        import time as _time

        if phase == "start":
            started[0] = _time.perf_counter()
        elif started[0]:
            took = _time.perf_counter() - started[0]
            if took > longest_s:
                log.warning("python paused %.0f ms collecting garbage (generation %s)", took * 1000,
                            info.get("generation"))

    gc.callbacks.append(watch)


# ---------------------------------------------------------------------------- commands
def cmd_serve(settings: Settings, args: argparse.Namespace) -> int:
    from .app import BasilApp
    from .server import PortTaken, serve

    host = args.host or settings.host
    port = args.port or settings.port
    if host not in ("127.0.0.1", "localhost", "::1") and not settings.api_token:
        print("Refusing to listen on the network without BASIL_API_TOKEN. Set one in .env, or use --host 127.0.0.1.")
        return 2
    from .supervise import hold

    # One Basil per data folder, whoever starts him (the supervisor, a deploy, a terminal): a second copy would
    # share the database and the mic. Windows drops the lock when this process ends. Tried twice: the supervisor
    # looks at the same lock for a moment to see whether Basil is running.
    lock_path = Path(settings.data_dir) / "logs" / "serve.lock"
    lock = hold(lock_path) or (time.sleep(0.5), hold(lock_path))[1]
    if lock is None:
        print(f"{NAME} is already running from this folder: not starting a second copy.")
        return 3
    try:  # a crash in native code (Dec 11: exit 0xC0000005, nothing in the log) leaves every thread's stack in the log
        faulthandler.enable()
    except (RuntimeError, ValueError, OSError):  # no stderr to write to (pythonw)
        pass
    above_normal_priority()
    watch_python_pauses()
    try:
        if asyncio.run(serve(BasilApp(settings), host, port)):
            return 3  # stopped to restart into an update: run-bundled.ps1 closes its window without waiting
    except KeyboardInterrupt:
        pass
    except PortTaken:
        print(said(f"Port {port} is in use, so {NAME} is probably already running: open http://127.0.0.1:{port}. "
                   "Nothing was started."))
        return 1
    except Exception as exc:
        if not disk_full(exc):
            raise
        print(said(f"The disk is full, so {NAME} couldn't start. Free some space on this drive, then start {NAME} "
                   "again."))
        return 4
    return 0


def disk_full(exc: BaseException | None) -> bool:
    """A full disk, as SQLite or the file system reports it, anywhere in the chain of causes."""
    import errno
    import sqlite3

    seen = 0
    while exc is not None and seen < 10:
        if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
            return True
        if isinstance(exc, sqlite3.Error) and ("disk is full" in str(exc) or
                                               getattr(exc, "sqlite_errorcode", None) == 13):  # SQLITE_FULL
            return True
        exc, seen = exc.__cause__ or exc.__context__, seen + 1
    return False


async def _chat_loop(settings: Settings, lines: Sequence[str] | None = None) -> int:
    app = _app(settings)
    await app.start()
    printer_unsub = None

    async def on_delta(event: Any) -> None:
        if event.topic == "brain.text":
            print(event.data.get("delta", ""), end="", flush=True)

    printer_unsub = app.bus.subscribe("brain.text", on_delta)
    if lines is None and app.needs_name() and sys.stdin.isatty():  # first run: ask once, never again
        try:
            answer = await asyncio.to_thread(input, "What should I call you? (Enter to skip) ")
        except EOFError:
            answer = ""
        app.set_user_name(answer)
    source = iter(lines) if lines is not None else None
    print(f"{NAME} is listening. Type 'exit' to quit." if source is None else "", end="\n" if source is None else "")
    try:
        while True:
            if source is not None:
                try:
                    text = next(source)
                except StopIteration:
                    break
            else:
                try:
                    text = await asyncio.to_thread(input, "you> ")
                except EOFError:
                    break
            if text.strip().lower() in {"exit", "quit"}:
                break
            if not text.strip():
                continue
            if text.strip().startswith("/confirm "):
                parts = text.split()
                pin = parts[2] if len(parts) > 2 else None
                try:
                    result = await app.confirmations.confirm(parts[1], pin=pin, source="cli")
                    _print({"confirmed": parts[1], "result": result})
                except Exception as exc:  # noqa: BLE001
                    print(f"Couldn't confirm: {exc}")
                continue
            print("basil> ", end="", flush=True)
            reply = await app.chat(text, session="cli", source="cli")
            if not app.brain.available or reply.get("offline"):
                print(reply.get("text", ""))
            else:
                print()
    finally:
        if printer_unsub:
            printer_unsub()
        await app.stop()
    return 0


def cmd_chat(settings: Settings, args: argparse.Namespace) -> int:
    return asyncio.run(_chat_loop(settings, [args.message] if args.message else None))


def house_mode(settings: Settings) -> str:
    """What the server will run. With no HARDWARE_MODE the first-run answer decides, and a new install is off."""
    if not settings.hardware_mode_defaulted:
        return settings.hardware_mode
    if not settings.db_path.is_file():
        return "off"
    from .db import Database
    from .hal.offline import chosen_mode

    db = Database(settings.db_path)
    try:
        return chosen_mode(settings.hardware_mode, db, True)
    finally:
        db.close()


def doctor_report(settings: Settings) -> dict[str, Any]:
    from .memory.profile import load_profile

    report: dict[str, Any] = {
        "python": sys.version.split()[0],
        "hardware_mode": house_mode(settings),
        "autonomy": settings.effective_autonomy,
        "anthropic_api_key": bool(os.environ.get("ANTHROPIC_API_KEY")),
        "model": settings.model,
        "pin_set": bool(settings.pin_hash),
        "api_token_set": bool(settings.api_token),
        "data_dir": str(settings.data_dir.resolve()),
        "seed_profile": {"path": settings.seed_profile, "found": Path(settings.seed_profile).is_file(),
                         "name": load_profile(settings.seed_profile).get("name", "")},
        "mcp_config": {"path": settings.mcp_config, "found": Path(settings.mcp_config).is_file()},
        "optional_packages": {label: importlib.util.find_spec(mod) is not None for mod, label in OPTIONAL},
        "tts": settings.tts_backend,
        "stt": settings.stt_backend,
        "warnings": [],
    }
    warn = report["warnings"]
    if not report["anthropic_api_key"]:
        warn.append("No ANTHROPIC_API_KEY: the model on this PC answers once the first run has checked it "
                    "(Settings, \"Runs on this PC\"). A Claude key is optional.")
    if not settings.pin_hash:
        warn.append("No PIN: unlocking and opening still need a second 'confirm', but set a PIN with 'set-pin'.")
    if settings.hardware_mode == "live":
        if not settings.ha_url or not settings.ha_token:
            warn.append("Live mode without HA_URL and HA_TOKEN: smart-home control will fail.")
        if settings.host not in ("127.0.0.1", "localhost") and not settings.api_token:
            warn.append("Listening beyond this machine needs BASIL_API_TOKEN.")
    from .voice import supertonic

    if (settings.tts_backend == "piper" and not Path(settings.piper_voice).is_file()
            and not supertonic.ready(settings.supertonic_dir)):
        warn.append(f"Piper voice {settings.piper_voice} not found: {NAME} will speak through the browser instead. "
                    "For a better free voice, run 'python -m basil voice-download'.")
    if settings.tts_backend == "supertonic" and not supertonic.ready(settings.supertonic_dir):
        from .addons import how_to_add

        warn.append("TTS is Supertonic but it isn't ready: run 'python -m basil voice-download'. "
                    + how_to_add("onnxruntime", "The Supertonic voice"))
    if settings.tts_backend == "elevenlabs" and not settings.elevenlabs_api_key:
        warn.append("TTS is ElevenLabs but ELEVENLABS_API_KEY is empty.")
    return report


def cmd_doctor(settings: Settings, args: argparse.Namespace) -> int:
    report = doctor_report(settings)
    _print(report)
    return 0


def cmd_set_pin(settings: Settings, args: argparse.Namespace) -> int:
    pin = args.pin
    if pin is None:
        pin = getpass.getpass("New PIN (4 to 12 digits): ")
        again = getpass.getpass("Again: ")
        if pin != again:
            print("Those didn't match.")
            return 1
    if not pin.isdigit() or not 4 <= len(pin) <= 12:
        print("A PIN is 4 to 12 digits.")
        return 1
    encoded = hash_pin(pin)
    if args.write:
        env_path = Path(args.write)
        lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
        lines = [line for line in lines if not line.startswith("BASIL_PIN_HASH=")]
        lines.append(f"BASIL_PIN_HASH={encoded}")
        atomic.write_text(env_path, "\n".join(lines) + "\n")
        print(f"Saved the PIN hash to {env_path}.")
    else:
        print(f"BASIL_PIN_HASH={encoded}")
    return 0


async def _skills(settings: Settings, args: argparse.Namespace) -> int:
    app = _app(settings)
    app.skills.scan()
    if args.action == "list":
        _print([{k: s[k] for k in ("name", "status", "description") if k in s}
                for s in app.skills.list_dicts(include_code=False)])
    elif args.action == "show":
        match = [s for s in app.skills.list_dicts() if s["name"] == args.name]
        if not match:
            print(f"No skill called {args.name}.")
            return 1
        _print(match[0])
    elif args.action == "approve":
        info = app.skills.skills.get(args.name)
        reviewed = info.sha256 if info else None  # taken before the PIN prompt, which can sit for a while
        if settings.pin_hash:
            from .security import verify_pin

            pin = args.pin if args.pin is not None else getpass.getpass("PIN: ")
            if not verify_pin(pin, settings.pin_hash):
                print("Wrong PIN.")
                return 1
        _print(await app.skills.approve(args.name, approver="cli", reviewed=reviewed))
    elif args.action == "revoke":
        await app.skills.revoke(args.name)
        print(f"Revoked {args.name}.")
    app.db.close()
    return 0


def cmd_skills(settings: Settings, args: argparse.Namespace) -> int:
    if args.action in ("show", "approve", "revoke") and not args.name:
        print("Name the skill.")
        return 1
    return asyncio.run(_skills(settings, args))


def cmd_tasks(settings: Settings, args: argparse.Namespace) -> int:
    app = _app(settings)
    _print({"tasks": app.board.list(include_done=args.all), "open_loops": app.loops.list()})
    app.db.close()
    return 0


async def _mcp(settings: Settings) -> int:
    app = _app(settings)
    await app.mcp.start()
    _print({"servers": app.mcp.servers(),
            "tools": [t.name for t in app.registry.list() if t.origin == "mcp"]})
    await app.mcp.stop()
    app.db.close()
    return 0


def cmd_mcp(settings: Settings, args: argparse.Namespace) -> int:
    return asyncio.run(_mcp(settings))


def cmd_import_health(settings: Settings, args: argparse.Namespace) -> int:
    app = _app(settings)
    path = Path(args.path)
    if not path.is_file():
        print(f"No file at {path}.")
        return 1
    _print(app.health.import_file(path))
    app.db.close()
    return 0


async def _briefing(settings: Settings, speak: bool) -> int:
    app = _app(settings)
    result = await app.briefing.run(speak=speak)
    print(result.get("text", ""))
    app.db.close()
    return 0


def cmd_briefing(settings: Settings, args: argparse.Namespace) -> int:
    return asyncio.run(_briefing(settings, args.speak))


async def _checkin(settings: Settings) -> int:
    app = _app(settings)
    _print(await app.checkins.run(force=True, manual=True))
    app.db.close()
    return 0


def cmd_checkin(settings: Settings, args: argparse.Namespace) -> int:
    return asyncio.run(_checkin(settings))


async def _mindmap(settings: Settings, args: argparse.Namespace) -> int:
    from .mindmap import import_seed, import_whiteboard
    from .mindmap.importer import load_export

    app = _app(settings)
    try:
        if args.import_path:
            path = Path(args.import_path)
            if not path.exists():
                print(f"No board export at {path}.")
                return 1
            elements, meta = load_export(path)
            result = await import_whiteboard(app.mindmap, elements, meta, year=app.clock.now().year)
            _print({k: v for k, v in result.items() if k != "loose"} | {"loose": len(result.get("loose", []))})
        elif app.mindmap.is_empty():
            result = await import_seed(app.mindmap, settings.mindmap_seed, app.profile, year=app.clock.now().year)
            print(f"Seeded the map from {result['source']}.")
        if args.refresh:
            stats = await app.mindmap_updater.refresh("cli")
            print(f"Refreshed: {stats['added']} added, {stats['updated']} changed, {stats['archived']} put away."
                  + (f" Couldn't read: {'; '.join(stats['errors'])}." if stats["errors"] else ""))
        print(app.mindmap.outline(args.branch))
    finally:
        app.db.close()
    return 0


def cmd_mindmap(settings: Settings, args: argparse.Namespace) -> int:
    return asyncio.run(_mindmap(settings, args))


def cmd_garmin_login(settings: Settings, args: argparse.Namespace) -> int:
    from .integrations.health import garmin_sign_in

    try:
        garmin_sign_in(settings.garmin_email, settings.garmin_tokenstore)
    except Exception as exc:  # noqa: BLE001
        print(f"Garmin sign-in failed: {type(exc).__name__}: {exc}")
        return 1
    return 0


def cmd_google_auth(settings: Settings, args: argparse.Namespace) -> int:
    from .integrations.google import GoogleWorkspace

    if not Path(settings.google_credentials).is_file():
        print(f"Put your OAuth client file at {settings.google_credentials} first (see the README).")
        return 1
    google = GoogleWorkspace(settings.google_credentials, settings.google_token, write=settings.google_write)
    google.credentials(interactive=True)
    access = ("read + send mail and edit calendar events, each after your confirmation" if settings.google_write
              else "read-only access to Calendar and Gmail")
    print(f"Signed in. Token saved to {settings.google_token} ({access}).")
    return 0


def cmd_hue_pair(settings: Settings, args: argparse.Namespace) -> int:
    from .hal import hue

    try:
        hue._local(args.bridge)
        print("Press the round button on top of the Hue bridge now. Waiting up to 30 seconds...")
        asyncio.run(hue.pair(args.bridge, settings.data_dir))
    except hue.HueError as exc:
        print(exc)
        return 1
    except Exception as exc:  # noqa: BLE001 - not reachable, not a bridge
        print(f"No Hue bridge answered at that address ({type(exc).__name__}).")
        return 1
    print("Paired. Put HARDWARE_MODE=live in .env (and no HA_URL), then restart.")
    return 0


def cmd_kasa_add(settings: Settings, args: argparse.Namespace) -> int:
    from .hal import tplink

    try:
        names = asyncio.run(tplink.add(args.device, settings.data_dir))
    except tplink.KasaError as exc:
        print(exc)
        return 1
    except Exception as exc:  # noqa: BLE001 - not reachable, wrong account, not a TP-Link device
        print(f"No device could be read at that address ({type(exc).__name__}). A Tapo or newer Kasa device also "
              "needs KASA_USERNAME and KASA_PASSWORD in .env.")
        return 1
    print(f"Added: {', '.join(names)}. A plug counts as a light, so \"all lights\" switches it too. "
          "Put HARDWARE_MODE=live in .env (and no HA_URL), then restart.")
    return 0


def cmd_voice_download(settings: Settings, args: argparse.Namespace) -> int:
    import importlib.util

    from .addons import how_to_add, one_zip
    from .voice import supertonic

    if one_zip() and importlib.util.find_spec("onnxruntime") is None:  # 267 MB this install could never run
        print(how_to_add("onnxruntime", "The Supertonic voice"))
        return 1
    print(supertonic.TERMS)
    try:
        answer = input("Type yes to accept the license and download: ")
    except EOFError:
        answer = ""
    if answer.strip().lower() != "yes":
        print("Nothing was downloaded.")
        return 1
    try:
        supertonic.download(settings.supertonic_dir, progress=lambda name: print(f"  {name}"))
    except Exception as exc:  # noqa: BLE001 - offline, disk full, a file that didn't check out
        print(f"The download stopped ({exc}). Run this again to continue.")
        return 1
    if not supertonic.ready(settings.supertonic_dir):
        print("Downloaded. One more step: " + how_to_add("onnxruntime", "The Supertonic voice"))
        return 0
    print("Done. Restart to use the new voice.")
    return 0


def cmd_wake_download(settings: Settings, args: argparse.Namespace) -> int:
    """The hands-free mic's wake-word model (basil/voice/wakemodel.py): asks first unless --yes."""
    from .voice import wakemodel

    if wakemodel.ready():
        print(f"The wake-word model is already in {wakemodel.folder()}.")
        return 0
    print(wakemodel.TERMS)
    if not args.yes:
        try:
            answer = input("Type yes to download it: ")
        except EOFError:
            answer = ""
        if answer.strip().lower() != "yes":
            print("Nothing was downloaded.")
            return 1
    try:
        where = wakemodel.download(progress=lambda name: print(f"  {name}"))
    except Exception as exc:  # noqa: BLE001 - offline, disk full, a zip that didn't check out
        print(f"The download stopped ({exc}). Run this again to try once more.")
        return 1
    print(f"Done: {where}. Restart to use it.")
    return 0


def cmd_leftovers(settings: Settings, args: argparse.Namespace) -> int:
    """App files an older one-click release left behind after a new one was extracted over it (basil/leftovers.py)."""
    from . import leftovers

    if not args.remove:
        found = leftovers.find()
        print(f"{len(found)} files from an older version are left in this folder." if found
              else "Nothing from an older version is left in this folder.")
        for rel in found[:20]:
            print(f"  {rel}")
        return 0
    gone = leftovers.remove()
    print(f"Removed {len(gone)} files an older version left behind." if gone
          else "Nothing from an older version was left in this folder.")
    return 0


def cmd_updates(settings: Settings, args: argparse.Namespace) -> int:
    """One line: check now, the current status, or verify the downloaded update (launch.ps1 runs it before it
    installs one; exit 0 only when the signature, size and SHA-256 all check out)."""
    from . import updates

    if args.action == "verify":
        ok, why = updates.verify_ready()
        print(why)
        return 0 if ok else 1
    updater = updates.Updater()
    if args.action == "check":
        asyncio.run(updater.check(force=True))
    print(updater.line())
    return 0


def cmd_phone_pair(settings: Settings, args: argparse.Namespace) -> int:
    """The installer's last step: Connect a phone, then its link as a QR code here (basil/pairqr.py)."""
    from .pairqr import READY, console_qr, pair

    code, lines, link = pair(settings.port)
    for line in lines:
        if line:
            print(line)
    if code == READY:
        try:
            qr = console_qr(link)
        except ImportError:
            print("This install has no QR maker. Use Connections, This phone, Connect a phone in the app instead.")
            return 1
        print()
        print(qr)
        print()
        print("Scan this with the phone's camera. It opens the app signed in with this phone's own key.")
        print("Don't share this code or a photo of it. A lost phone: revoke its key under Systems, Device keys.")
    return code


# ---------------------------------------------------------------------------- parser
def cmd_install_startup(settings: Settings, args: argparse.Namespace) -> int:
    from .supervise import install

    print(install(remove=args.remove))
    return 0


def cmd_frigate_config(settings: Settings, args: argparse.Namespace) -> int:
    from . import frigateconfig

    try:
        text = frigateconfig.build([frigateconfig.parse_camera(c) for c in args.cameras], openvino=args.openvino)
    except ValueError as e:
        print(e)
        return 2
    Path(args.out).write_text(text, encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="basil", description="Tactwell, a local-first AI chief of staff.")
    parser.add_argument("--env", default=".env", help="path to the .env file (default .env)")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command")

    serve = sub.add_parser("serve", help="run the HUD server")
    serve.add_argument("--host")
    serve.add_argument("--port", type=int)
    serve.set_defaults(func=cmd_serve)

    chat = sub.add_parser("chat", help="talk in the terminal")
    chat.add_argument("message", nargs="?", help="send one message and exit")
    chat.set_defaults(func=cmd_chat)

    sub.add_parser("doctor", help="check the setup").set_defaults(func=cmd_doctor)

    pin = sub.add_parser("set-pin", help="hash a PIN for BASIL_PIN_HASH")
    pin.add_argument("--pin", help="the PIN (otherwise you're prompted)")
    pin.add_argument("--write", help="write it into this .env file")
    pin.set_defaults(func=cmd_set_pin)

    skills = sub.add_parser("skills", help="list, show, approve or revoke skills")
    skills.add_argument("action", choices=["list", "show", "approve", "revoke"])
    skills.add_argument("name", nargs="?")
    skills.add_argument("--pin")
    skills.set_defaults(func=cmd_skills)

    tasks = sub.add_parser("tasks", help="show tasks and open loops")
    tasks.add_argument("--all", action="store_true", help="include done tasks")
    tasks.set_defaults(func=cmd_tasks)

    sub.add_parser("mcp", help="show MCP servers and tools").set_defaults(func=cmd_mcp)

    health = sub.add_parser("import-health", help="import a CSV or .fit file")
    health.add_argument("path")
    health.set_defaults(func=cmd_import_health)

    briefing = sub.add_parser("briefing", help="print the morning briefing")
    briefing.add_argument("--speak", action="store_true")
    briefing.set_defaults(func=cmd_briefing)

    sub.add_parser("checkin", help="run a check-in now").set_defaults(func=cmd_checkin)
    mindmap = sub.add_parser("mindmap", help="print, refresh or re-import the mind map")
    mindmap.add_argument("--branch", help="only this branch")
    mindmap.add_argument("--refresh", action="store_true", help="file new items from calendar, mail, tasks, memory")
    mindmap.add_argument("--import", dest="import_path", help="re-read a board export (JSON file or folder)")
    mindmap.set_defaults(func=cmd_mindmap)

    sub.add_parser("google-auth", help="sign in to Google (read-only)").set_defaults(func=cmd_google_auth)
    sub.add_parser("garmin-login", help="sign in to Garmin once; tokens are saved, the password isn't").set_defaults(
        func=cmd_garmin_login)
    frigate = sub.add_parser("frigate-config", help="write a starting Frigate config for Reolink cameras")
    frigate.add_argument("cameras", nargs="+", metavar="name=ip", help="e.g. driveway=192.168.1.20")
    frigate.add_argument("--openvino", action="store_true", help="detect with OpenVINO instead of the CPU")
    frigate.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "config" / "frigate.example.yml"))
    frigate.set_defaults(func=cmd_frigate_config)
    pair = sub.add_parser("hue-pair", help="connect a Philips Hue bridge (press its button first)")
    pair.add_argument("bridge", help="the bridge's home-network address, e.g. 192.168.1.20")
    pair.set_defaults(func=cmd_hue_pair)
    kasa = sub.add_parser("kasa-add", help="add a TP-Link Kasa or Tapo device (needs: pip install python-kasa)")
    kasa.add_argument("device", help="the device's home-network address, e.g. 192.168.1.30")
    kasa.set_defaults(func=cmd_kasa_add)
    sub.add_parser("voice-download", help="get the free Supertonic voice (shows its license first)").set_defaults(
        func=cmd_voice_download)
    wake = sub.add_parser("wake-download", help="get the hands-free mic's wake-word model (Vosk, Apache 2.0)")
    wake.add_argument("--yes", action="store_true", help="don't ask first (the installer already listed it)")
    wake.set_defaults(func=cmd_wake_download)
    left = sub.add_parser("leftovers", help="list (or --remove) app files an older one-click release left behind")
    left.add_argument("--remove", action="store_true", help="delete them")
    left.set_defaults(func=cmd_leftovers)
    upd = sub.add_parser("updates", help="check for an update, show the status, or verify the downloaded one")
    upd.add_argument("action", choices=["check", "status", "verify"])
    upd.set_defaults(func=cmd_updates)
    sub.add_parser("phone-pair", help="connect a phone and show its link as a QR code here (the installer's last step)"
                   ).set_defaults(func=cmd_phone_pair)
    startup = sub.add_parser("install-startup", help="start Tactwell at Windows sign-in (Startup folder shortcut)")
    startup.add_argument("--remove", action="store_true", help="stop starting Tactwell at sign-in")
    startup.set_defaults(func=cmd_install_startup)
    return parser


def utf8_output() -> None:
    """The supervisor hands Basil basil.log as his output, and Windows would write it as cp1252 ("22\ufffdF")."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):  # pythonw has none
            stream.reconfigure(encoding="utf-8", errors="replace")
def public_name(record: logging.LogRecord) -> bool:
    """Log lines use the public name. Only the message template changes, never what was heard or typed."""
    if isinstance(record.msg, str):
        record.msg = said(record.msg)
    return True




def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    utf8_output()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not args.verbose:  # one line per HUD request buries the lines that matter; -v brings them back
        for noisy in ("aiohttp.access", "httpx2", "httpx"):
            logging.getLogger(noisy).setLevel(logging.WARNING)
    from .paid import quiet_refusal

    for handler in logging.getLogger().handlers:
        handler.addFilter(public_name)
        handler.addFilter(quiet_refusal)  # paid background jobs off: one line, not a traceback
    settings = Settings.from_env(dotenv=args.env)
    from .redact import install as hide_secrets

    hide_secrets(settings)  # the token, keys and passwords never reach basil.log, even with -v
    settings.ensure_dirs()
    if args.command is None:
        return cmd_serve(settings, argparse.Namespace(host=None, port=None))
    return int(args.func(settings, args) or 0)


if __name__ == "__main__":
    sys.exit(main())
