"""Local-first by default: the first run gets a model on this PC answering, so no Claude key is needed.

``setup`` runs on the owner's click in the first-run card (and from Settings):

1. Find Ollama. If it's installed but not running, start it. If it isn't installed, say so: ``setup`` itself
   downloads nothing. Installing Ollama and downloading a model are their own buttons (basil/localsetup.py,
   ``LocalEngine.pull``), each only on the owner's click.
2. Pick a model that answers: the one the installer makes (``tactwell-fast``), then the router's pick for this
   PC's hardware, then the other tool-capable models, smallest first. Each gets a short real test run; the first
   one that writes something is used.
   A model that writes must also pass one tool test (``LocalEngine.smoke``) before it counts as ready.
3. Once one answers, turn ``BASIL_LOCAL_JOBS`` on: the text jobs nobody waits on (summaries, digests, labels) run
   on this PC. With no Claude key, conversations go to the local model too.
4. Give one plain list of what still goes online (``online_list``).

``BASIL_LOCAL_JOBS``: ``on`` makes the local model the default for background jobs until the owner chooses
otherwise on Systems; ``off`` in .env is the owner's no, and the first run then leaves the jobs alone. The first
run saves its result as the owner's own choice (``brain.background``), so it holds across restarts.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import localsetup
from .brain import model_router

log = logging.getLogger(__name__)

ENV = "BASIL_LOCAL_JOBS"
KEY = "localfirst.result"
ON, OFF = ("1", "on", "true", "yes"), ("0", "off", "false", "no")
INSTALLER_MODELS = ("tactwell-fast",)  # config/ollama/tactwell-fast.Modelfile: what the installer makes
MAX_TRIES = 3  # test runs per click: each may load a model from disk
START_WAIT_S = 20.0
# How long the click waits for an answer. A model's first load on a small machine with no graphics card can take
# minutes (an EC2 test with 2 vCPUs: the caller gave up first). The setup keeps going after the reply.
REPLY_WAIT_S = 60.0
FINISH_WAIT_S = 3600.0  # the start that finishes a run left loading has no caller waiting: let it take its time
STILL_LOADING = ("The model is still loading. On a PC like this the first answer can take a few minutes.",
                 "Leave Tactwell running: the setup finishes on its own, and again at the next start if it has to. "
                 "Or press Check again in a few minutes.")
OLLAMA_DOWNLOAD = "ollama.com/download"


def jobs_default(env: Any = None) -> str:
    """The mind for background jobs when the owner hasn't chosen one: "local" when BASIL_LOCAL_JOBS is on."""
    return "local" if (os.environ if env is None else env).get(ENV, "").strip().lower() in ON else "claude"


def jobs_refused(env: Any = None) -> bool:
    return (os.environ if env is None else env).get(ENV, "").strip().lower() in OFF


def ollama_exe(env: Any = None, which: Any = shutil.which) -> str:
    """Where Ollama is installed, or "". PATH first, then the Windows installer's own folders."""
    env = os.environ if env is None else env
    found = which("ollama")
    if found:
        return str(found)
    for base, rest in ((env.get("LOCALAPPDATA"), ("Programs", "Ollama")), (env.get("ProgramFiles"), ("Ollama",))):
        exe = Path(base, *rest, "ollama.exe") if base else None
        if exe is not None and exe.is_file():
            return str(exe)
    return ""


def on_this_pc(url: str) -> bool:
    return (urlsplit(url).hostname or "") in ("127.0.0.1", "localhost", "::1")


async def answering(local: Any) -> bool:
    try:
        await local.models()
        return True
    except Exception:  # noqa: BLE001 - nothing is listening, or it isn't Ollama
        return False


async def start_ollama(exe: str, local: Any, wait_s: float = START_WAIT_S, popen: Any = subprocess.Popen,
                       sleep: Any = asyncio.sleep) -> bool:
    """Start the installed Ollama (``ollama serve``, no window) and wait until it answers."""
    quiet = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    try:
        popen([exe, "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
              creationflags=quiet)
    except OSError as exc:
        log.warning("couldn't start Ollama (%s): %s", exe, exc)
        return False
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        if await answering(local):
            return True
        await sleep(0.5)
    return False


async def installed_models(local: Any) -> dict[str, dict[str, Any]]:
    """name -> family, params, capabilities (the same reading the router plans its routes from)."""
    out: dict[str, dict[str, Any]] = {}
    for m in await local.models():
        info = {"family": m["family"], "params": m["params"]}
        with contextlib.suppress(Exception):  # no capabilities known: the family rules still apply
            await local.context_length(m["name"])
            info.update(local._info.get(m["name"], {}))
        out[m["name"]] = info
    return out


def candidates(local: Any, installed: dict[str, dict[str, Any]]) -> list[str]:
    """Which models to test, in order. Abliterated or uncensored models and chat-only models are never offered."""
    good = {n: i for n, i in installed.items() if model_router.allowed_tag(n) and model_router.tool_ok(i)}
    order: list[str] = []
    if local.pinned and local.model:  # the owner already chose one on Systems: it goes first
        order += [n for n in good if model_router.base(n) == model_router.base(local.model)]
    order += [n for tag in INSTALLER_MODELS for n in good if model_router.base(n) == tag]
    route = model_router.pick("voice", local.hw, good)
    order += [route.model] if route.model else []
    order += sorted(good, key=lambda n: model_router._params_b(good[n]) or 99)
    return list(dict.fromkeys(order))


def online_list(basil: Any, env: Any = None) -> list[dict[str, Any]]:
    """What still goes online, in plain words. ``on`` is whether it's set up on this PC right now."""
    env = os.environ if env is None else env
    s = basil.settings
    claude = bool(env.get("ANTHROPIC_API_KEY"))
    google = s.google_provider not in ("off", "fixture") and Path(s.google_token).is_file()
    rows = [
        ("Claude", ("Only if you add a Claude key. Then your questions, and what's needed to answer them, "
                    "go to Anthropic."), claude),
        ("Web search", "Only with a Claude key: the search words go out.", claude and bool(s.web_search)),
        ("Weather", "Your town's coordinates go to Open-Meteo for the forecast.", bool(s.weather_lat and s.weather_lon)),
        ("Mail and calendar", "Only if you connect Google: it reads your mail and calendar from Google.", google),
        ("Watch", "Only if you connect Garmin: it downloads your own health numbers.", bool(s.garmin_email)),
        ("Music", "Only if you connect Spotify: what you ask it to play.",
         bool(getattr(getattr(basil, "spotify", None), "connected", False))),
        ("Cloud voice", "Only if you add an ElevenLabs key: the words to speak go out.", bool(s.elevenlabs_api_key)),
        ("Downloads", "Only when you press Install or Download: Ollama comes from ollama.com, the model from "
                      "Ollama's library.", False),
    ]
    # On by default in the one-click install (README "What leaves your PC"): listed so this screen tells the whole truth
    from . import feedback, updates
    counter = feedback.InstallCount(basil.db, s.data_dir)
    rows.insert(0, ("Install count", ("Once a day, a random id made for this install and the version number go to "
                                      "Tactwell's site. Turn it off in Settings (Count this install) or set "
                                      "TACTWELL_NO_INSTALL_COUNT=1."),
                    counter.on() and not counter.env_off() and feedback.site() is not None))
    rows.insert(1, ("Update check", ("Once a day it asks GitHub whether a newer version is out. Turn it off in "
                                     "Settings (Updates)."),
                    updates.one_click() and updates.Updater(basil.db).switch(updates.CHECK_KEY)))
    return [{"name": name, "what": what, "on": on} for name, what, on in rows]


async def setup(basil: Any, env: Any = None, find_exe: Any = ollama_exe, start: Any = start_ollama,
                wait_s: float | None = None) -> dict[str, Any]:
    """Run the first-run local setup and save what happened. Never downloads anything. Answers within
    ``REPLY_WAIT_S``: a run still loading its model is said plainly (STILL_LOADING) and finishes on its own, saving
    its result and telling the HUD then. A second click while it runs waits on the same run."""
    task = getattr(basil, "_local_setup", None)
    if task is None or task.done():
        task = basil.bus.spawn(_setup(basil, env, find_exe, start), name="local-setup")
        basil._local_setup = task
    try:
        return await asyncio.wait_for(asyncio.shield(task), REPLY_WAIT_S if wait_s is None else wait_s)
    except asyncio.TimeoutError:
        return still_loading(basil, env)


_SAVED = ("ok", "ollama", "model", "tried", "jobs", "chat", "say", "how", "warn", "short_memory", "recommend", "at",
          "loading", "loading_model")


def still_loading(basil: Any, env: Any = None, model: str = "", run: dict[str, Any] | None = None) -> dict[str, Any]:
    """Saved and returned while the model loads: not a failure, and ``loading`` makes the next start finish it."""
    base = run if run is not None else last_result(basil, env)
    saved = {k: v for k, v in base.items() if k in _SAVED}
    saved.update(ok=False, loading=True, say=STILL_LOADING[0], how=STILL_LOADING[1], at=time.time())
    if model:
        saved.update(model="", loading_model=model)
    basil.db.set_setting(KEY, json.dumps(saved))
    return {**saved, **live(basil, saved, env)}


def resume_due(basil: Any) -> bool:
    """Whether the last run ended still loading its model, so this start should finish it."""
    return bool(last_result(basil).get("loading"))


async def _setup(basil: Any, env: Any, find_exe: Any, start: Any) -> dict[str, Any]:
    environ = os.environ if env is None else env
    local, db = basil.local_mind, basil.db
    out: dict[str, Any] = {"ok": False, "ollama": "", "model": "", "tried": [], "jobs": False, "chat": basil.brain.mode(),
                           "say": "", "how": "", "warn": "", "short_memory": False, "recommend": None,
                           "at": time.time()}

    def done(say: str, how: str = "") -> dict[str, Any]:
        out.update(say=say, how=how)
        db.set_setting(KEY, json.dumps(out))
        return {**out, **live(basil, out, environ)}

    if local is None:
        return done("No local model server is set.", "Put its address on the LOCAL_LLM_URL line in .env, then restart.")
    if await answering(local):
        out["ollama"] = "answering"
    else:
        exe = find_exe() if on_this_pc(local.url) else ""
        if not exe:
            out["ollama"] = "missing"
            return done("Ollama isn't on this PC yet.",
                        f"Press Install Ollama, or get it from {OLLAMA_DOWNLOAD}. Then press Check again."
                        if localsetup.can_install(local) else
                        f"Install it from {OLLAMA_DOWNLOAD}, then press Check again.")
        if not await start(exe, local):
            out["ollama"] = "installed"
            return done("Ollama is installed but didn't start.", "Open Ollama from the Start menu, then press Check again.")
        out["ollama"] = "started"
    installed = await installed_models(local)
    names = candidates(local, installed)
    if not names:
        out["recommend"] = model_router.recommend(local.hw)
        return done("Ollama is running, but there's no model on this PC that can use tools yet.",
                    f"Download {out['recommend']['model']} (about {out['recommend']['gb']} GB), then press Check again.")
    no_tools = ""  # why the last model that writes failed the tool test
    for name in names[:MAX_TRIES]:
        try:
            run = await local.bench(name)
            ok, why = run["write_tps"] > 0 and bool(run["sample"]), "it wrote nothing"
            if ok:  # it writes: now one turn that needs a tool call. Only a model that passes is ready
                test = await local.smoke(name)
                if test.get("timeout"):  # the first turn may have waited on the load: once more
                    test = await local.smoke(name)
                if test.get("timeout"):
                    return still_loading(basil, env, name, out)
                ok, why = test["ok"], test["why"]
                no_tools = "" if ok else f"{model_router.base(name)}: {why}"
            out["tried"].append({"model": name, "ok": ok, "why": "" if ok else why,
                                 "load_s": run["load_s"], "write_tps": run["write_tps"]})
        except asyncio.TimeoutError:  # its first load outlasted the test run: still loading, not broken
            return still_loading(basil, env, name, out)
        except Exception as exc:  # noqa: BLE001 - this model can't answer: try the next one
            ok = False
            out["tried"].append({"model": name, "ok": False, "why": f"{type(exc).__name__}: {exc}"[:160]})
        if ok:
            out["model"] = name
            break
    if not out["model"] and no_tools:
        offer = model_router.recommend(local.hw)
        out["recommend"] = None if offer["model"] in names else offer  # it's here already: nothing to download
        return done("A model on this PC answers, but it failed the tool test, so it isn't ready.",
                    f"{no_tools} Press Check again, or pick another model under Systems.")
    if not out["model"]:
        return done("None of the models on this PC answered a test.", "Open Ollama and check a model loads, then press "
                                                                      "Check again.")
    with contextlib.suppress(Exception):  # how much of it is on the graphics card, now that it's loaded
        out["warn"] = localsetup.cpu_note(localsetup.find_loaded(await local.loaded(), out["model"]), local.hw)
    out["short_memory"] = local.ctx_plan(out["model"])[1]  # a shorter context so it fits this PC and stays fast
    local.use(out["model"])
    db.set_setting("brain.local_model", out["model"])
    if not jobs_refused(environ):  # the owner's own "off" in .env is kept
        environ[ENV] = "on"
        db.set_setting("brain.background", "local")
        out["jobs"] = True
    if not basil.brain.available:  # no Claude key: conversations go to the model on this PC too
        db.set_setting("brain.mode", "local")
    out.update(ok=True, chat=basil.brain.mode())
    await basil.bus.publish("brain.mode", {"mode": out["chat"], "background": basil.brain.background_mode(),
                                           "local_model": out["model"]})
    await basil.bus.publish("localfirst.done", {"model": out["model"]})  # the HUD reloads its status light
    jobs = "Summaries and other text jobs now run on this PC." if out["jobs"] else \
        "Text jobs were left as they are (they are switched off in .env)."
    return done(f"{model_router.base(out['model'])} answers on this PC and passed the tool test, so it's ready. {jobs}")


def live(basil: Any, saved: dict[str, Any], env: Any = None) -> dict[str, Any]:
    """What's read fresh each time the screen asks: what goes online, this PC's hardware, an install or a download
    in progress, and whether the buttons can be offered."""
    local = basil.local_mind
    out: dict[str, Any] = {"online": online_list(basil, env), "install": dict(localsetup.INSTALL),
                           "pull": dict(getattr(local, "pulling", None) or {}), "can_install": False, "pull_block": ""}
    if local is not None:
        out["hardware"] = localsetup.hardware(local, env)
        out["can_install"] = saved.get("ollama") == "missing" and localsetup.can_install(local)
        if saved.get("recommend"):
            out["pull_block"] = localsetup.pull_block(local, env)
    return out


def last_result(basil: Any, env: Any = None) -> dict[str, Any]:
    """The saved result of the last setup run (``ok`` False and no ``at`` when it never ran), with today's list."""
    try:
        saved = json.loads(basil.db.get_setting(KEY, "") or "{}")
    except ValueError:
        saved = {}
    out = saved if isinstance(saved, dict) else {}
    return {"ok": False, **out, **live(basil, out, env)}
