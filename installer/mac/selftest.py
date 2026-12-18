"""Tactwell Mac self-test: run the checks on a throwaway copy of the app and write one plain-text report.

Standard library only, so it still writes a report when setup failed. Her own data and settings are never copied,
and names, paths, keys and addresses are removed from the report.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import tempfile
import time
import traceback
import unicodedata
import urllib.parse
import urllib.request

LIGHT_OFF, LIGHT_ON = "turn off the kitchen lights", "turn on the kitchen lights"
REMINDER = "remind me to call mom in 10 minutes"
# Never copied into the test: her saved things, her settings (which can hold a key) and her logs.
LEFT_OUT = shutil.ignore_patterns(".env", "*.log", "__pycache__")


def _ask(*command: str) -> str:
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        return ""


def private_words(package: str) -> dict[str, str]:
    """Everything about this Mac and its owner that must not leave in the report, with what to say instead."""
    home = os.path.expanduser("~")
    words = {package: "<folder>", os.path.realpath(package): "<folder>", home: "<home>"}
    try:
        words[getpass.getuser()] = "<user>"
    except Exception:
        pass
    words[os.path.basename(home)] = "<user>"
    full = _ask("id", "-F")
    for name in [full, *full.split()]:
        words.setdefault(name, "<name>")
    for host in (socket.gethostname(), platform.node(), _ask("scutil", "--get", "ComputerName"),
                 _ask("scutil", "--get", "LocalHostName")):
        words.setdefault(host, "<computer>")
        words.setdefault(host.split(".")[0], "<computer>")
    return {w: v for w, v in words.items() if len(w) >= 2 and w not in ("/", "localhost")}


PATTERNS = [
    (r"(?i)\b(https?|socks5?)://[^/\s:@]+(:[^/\s@]*)?@", r"\1://<login>@"),
    (r"/Users/(?!<)[^/\s\"':]+", "/Users/<user>"),
    (r"(?:/private)?/var/folders/[^\s\"':]+", "<temp>"),
    (r"[A-Za-z]:\\Users\\(?!<)[^\\\s\"']+", r"C:\\Users\\<user>"),
    (r"[\w.+-]+@[\w-]+\.[\w.-]+", "<email>"),
    (r"(?i)(authorization\s*[=:]\s*(?:bearer\s+)?|bearer\s+(?=[\w.-]{12})|[?&]key=)[^\s,&\"']+", r"\1<hidden>"),
    (r"(?i)([\w-]*(?:token|secret|password|passwd|api[_-]?key)[\w-]*[\"']?\s*[=:]\s*)[^\s,&\"']+", r"\1<hidden>"),
    (r"\bsk-[A-Za-z0-9_-]{8,}", "<key>"),
    (r"\b[A-Za-z0-9_-]{32,}\b", "<long code>"),
    (r"\b(?!127\.0\.0\.1\b)(?:\d{1,3}\.){3}\d{1,3}\b", "<address>"),
    (r"\b(?:[0-9A-Fa-f]{1,4}:){4,7}[0-9A-Fa-f]{0,4}", "<address>"),
    (r"\b(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b", "<address>"),
]


def forms(word: str) -> set[str]:
    """How a name can reach a log: as typed, in either Unicode form (a Mac file name can be decomposed), escaped by
    JSON (Zo\\u00eb) and escaped for a URL (Zo%C3%AB)."""
    out = {word}
    for form in ("NFC", "NFD"):
        out.add(unicodedata.normalize(form, word))
    for w in list(out):
        out.add(json.dumps(w)[1:-1])
        out.add(urllib.parse.quote(w))
    return out


def redact(text: str, words: dict[str, str]) -> str:
    every = {}
    for word, instead in words.items():
        for form in forms(word):
            every.setdefault(form, instead)
    words = every
    text = unicodedata.normalize("NFC", text)
    for word in sorted(words, key=len, reverse=True):
        # a short or plain name is only replaced as a whole word, so it doesn't eat parts of other words
        edge = r"(?<![A-Za-z0-9])", r"(?![A-Za-z0-9])"
        text = re.sub(edge[0] + re.escape(word) + edge[1], lambda _m, v=words[word]: v, text, flags=re.I)
    for pattern, instead in PATTERNS:
        text = re.sub(pattern, instead, text)
    return text


def tail(path: str, lines: int = 60) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return "".join(f.readlines()[-lines:]).rstrip() or "(empty)"
    except OSError:
        return "(no file)"


def clean_env(temp: str) -> dict[str, str]:
    """This Mac's environment without anything that could point the test at her data or at a paid service."""
    env = {k: v for k, v in os.environ.items()
           if not re.match(r"(?i)(ANTHROPIC|BASIL|OPENAI|GOOGLE|SPOTIFY|HA_|HOME_ASSISTANT|HARDWARE)", k)}
    env.update(HARDWARE_MODE="simulator", BASIL_DATA_DIR="data", BASIL_TTS="browser", PYTHONUNBUFFERED="1",
               BASIL_LOCAL_LLM_URL="http://127.0.0.1:9/v1", PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1",
               HOME=os.path.join(temp, "home"), USERPROFILE=os.path.join(temp, "home"))
    return env


class Server:
    def __init__(self, python: str, app: str, temp: str):
        self.python, self.app, self.temp = python, app, temp
        self.log = os.path.join(temp, "server.log")
        self.process: subprocess.Popen | None = None
        self.url = ""

    def get(self, path: str, body: dict | None = None) -> str:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.url + path, data, {"Content-Type": "application/json"})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=60) as reply:
            return reply.read().decode("utf-8", "replace")

    def start(self, wait_s: float = 90) -> None:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        with open(self.log, "ab") as log:
            self.process = subprocess.Popen(
                [self.python, "-m", "basil", "serve", "--host", "127.0.0.1", "--port", str(port)],
                cwd=self.app, env=clean_env(self.temp), stdout=log, stderr=subprocess.STDOUT)
        end = time.monotonic() + wait_s
        while time.monotonic() < end:
            if self.process.poll() is not None:
                raise RuntimeError(f"the server stopped with code {self.process.returncode}")
            try:
                self.get("/")
                return
            except OSError:
                time.sleep(0.5)
        raise RuntimeError(f"the server did not answer within {int(wait_s)} seconds")

    def stop(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(20)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(10)


def run_checks(package: str, python: str, temp: str, results: list[tuple[str, bool, str]]) -> Server | None:
    """Fill ``results``; a check that can't run because an earlier one failed is left out and said so."""
    def check(name, work) -> bool:
        try:
            results.append((name, True, work() or ""))
            return True
        except Exception as e:
            results.append((name, False, f"{type(e).__name__}: {e}"))
            return False

    def mac():
        version = platform.mac_ver()[0]
        if not version:
            raise RuntimeError(f"this is not a Mac ({platform.system()} {platform.release()})")
        return f"macOS {version}, chip {platform.machine()}"

    check("Mac version and chip", mac)
    check("Python found", lambda: f"Python {platform.python_version()}")
    app = os.path.join(temp, "app")

    def packages():
        if not os.path.isfile(python):
            raise RuntimeError("setup did not finish: there is no .venv folder with Python in it")
        shutil.copytree(os.path.join(package, "app"), app,
                        ignore=lambda d, names: set(LEFT_OUT(d, names)) |
                        ({n for n in names if n != ".gitkeep"} if os.path.basename(d) == "data" and
                         os.path.dirname(d) == os.path.join(package, "app") else set()))
        os.makedirs(os.path.join(temp, "home"), exist_ok=True)
        done = subprocess.run([python, "-c", "import basil.server"], cwd=app, env=clean_env(temp),
                              capture_output=True, text=True, timeout=180)
        if done.returncode:
            raise RuntimeError("the app does not load:\n" + done.stderr[-3000:])
        return "the app and its packages load"

    if not check("Packages installed", packages):
        return None
    server = Server(python, app, temp)
    if not check("Server starts", lambda: server.start()):
        return server

    def dashboard():
        page = server.get("/")
        asset = re.search(r'(?:src|href)="\.?(/assets/[^"]+\.js)"', page)
        if not asset:
            raise RuntimeError("the page came back without the app's script")
        server.get(asset.group(1))
        return "page and its script load"

    def light():
        for text, wanted in ((LIGHT_OFF, False), (LIGHT_ON, True)):
            reply = server.get("/api/chat", {"text": text})
            on = json.loads(server.get("/api/state"))["house"]["rooms"]["kitchen"]["light"]["on"]
            if on is not wanted:
                raise RuntimeError(f'after "{text}" the pretend light is {"on" if on else "off"}; reply: {reply[:200]}')
        return "pretend kitchen light switched off, then on, with no API key"

    def reminded():
        if "call mom" not in server.get("/api/reminders").lower():
            raise RuntimeError("the reminder is not in the list")
        return "the test reminder is listed"

    def remind():
        server.get("/api/chat", {"text": REMINDER})
        return reminded()

    def restart():
        server.stop()
        server.start()
        reminded()
        return "the test reminder is still there after a restart"

    check("Dashboard answers", dashboard)
    check("Demo light command", light)
    if check("Reminder without an API key", remind):
        check("Restart keeps the reminder", restart)
    return server


def write_report(text: str, wanted: str, fallback: str) -> str:
    for path in (wanted, fallback):
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            return path
        except OSError:
            continue
    print(text)
    return ""


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--package", required=True)
    p.add_argument("--python", help="the app's own Python (default: the package's .venv)")
    p.add_argument("--report", required=True)
    p.add_argument("--where", help="a file to write the report's own path into")
    p.add_argument("--setup", default="ok", help="ok, or what happened to setup")
    a = p.parse_args(argv)
    package = os.path.abspath(a.package)
    python = a.python or os.path.join(package, ".venv", "bin", "python")
    results: list[tuple[str, bool, str]] = []
    server = None
    crash = ""
    with tempfile.TemporaryDirectory(prefix="tactwell-test-", ignore_cleanup_errors=True) as temp:
        try:
            if a.setup != "ok":
                results.append(("Setup", False, a.setup))
            server = run_checks(package, python, temp, results)
        except Exception:
            crash = traceback.format_exc()
        finally:
            if server:
                server.stop()
        failed = [name for name, ok, _ in results if not ok]
        lines = ["Tactwell test report (Mac)", time.strftime("%Y-%m-%d %H:%M"),
                 f"macOS {platform.mac_ver()[0] or '?'}, chip {platform.machine()}, Python {platform.python_version()}",
                 "", "RESULT: " + ("everything checked passed" if not failed and not crash else
                                   f"something failed ({', '.join(failed) or 'the test itself'})"), ""]
        for name, ok, detail in results:
            lines.append(f"{'PASS' if ok else 'FAIL'}  {name}" + (f": {detail}" if detail else ""))
        if server is None:
            lines.append("NOT RUN  server, dashboard, light, reminder and restart checks")
        if failed or crash:
            if crash:
                lines += ["", "--- the test itself stopped ---", crash.rstrip()]
            lines += ["", "--- last lines of setup ---", tail(os.path.join(package, "install-log.txt"))]
            if server:
                lines += ["", "--- last lines of the test server ---", tail(server.log)]
        lines += ["", "This report has no names, folders, keys or files from this Mac.",
                  "The test used a throwaway copy; nothing you saved was read or changed.",
                  "", "Please email this file to the person who gave you Tactwell.", ""]
        text = redact("\n".join(lines), private_words(package))
    written = write_report(text, a.report, os.path.join(package, os.path.basename(a.report)))
    print("\n".join(line for line in text.splitlines() if line.startswith(("RESULT", "PASS", "FAIL", "NOT RUN"))))
    if a.where:
        with open(a.where, "w", encoding="utf-8", newline="\n") as f:
            f.write(written)
    return 1 if failed or crash else 0


if __name__ == "__main__":
    raise SystemExit(main())
