"""The Mac test zip: execute bits, line endings, the package cut, and the two scripts run with stand-in tools.
Nothing here has run on a Mac; the scripts run under bash with a fake Python, curl and open."""
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_mac_zip as mz  # noqa: E402
sys.path.insert(0, str(ROOT / "installer" / "mac"))
import selftest  # noqa: E402

MAC = ROOT / "installer" / "mac"
SCRIPTS = ["Install Tactwell.command", "Start Tactwell.command", "Test Tactwell.command"]
LOCK = ("# header\nalpha==1.0 \\\n    --hash=sha256:aa \\\n    --hash=sha256:bb\n"
        "beta==2.0 \\\n    --hash=sha256:cc\ngamma==3.0 \\\n    --hash=sha256:dd\n")


def bash():
    if sys.platform == "win32":  # not System32's bash.exe, which is WSL
        found = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "bin" / "bash.exe"
        return str(found) if found.is_file() else None
    return shutil.which("bash")


needs_bash = pytest.mark.skipif(not bash(), reason="no bash here")


def test_lock_cut_keeps_hashes_and_refuses_a_missing_name():
    cut = mz.mac_lock(LOCK, {"alpha", "gamma"})
    assert "sha256:aa" in cut and "sha256:bb" in cut and "gamma==3.0" in cut and "beta" not in cut
    assert cut.endswith("--hash=sha256:dd\n")
    with pytest.raises(mz.br.BuildError, match="delta"):
        mz.mac_lock(LOCK, {"delta"})


def test_the_real_mac_set_leaves_out_what_macs_cannot_install():
    names = mz.closure(mz.br.core_requirements(str(ROOT)))
    assert {"anthropic", "aiohttp", "certifi", "pydantic-core"} <= names
    assert not names & {"cryptography", "pywebpush", "http-ece", "py-vapid", "fitparse", "tzdata"}
    cut = mz.mac_lock((ROOT / "requirements.lock").read_text(encoding="utf-8"), names)
    assert cut.count("==") == len(names)


def test_zip_has_execute_bits_unix_entries_and_lf(tmp_path):
    app = tmp_path / "app"
    for rel in ("basil/__init__.py", "hud/dist/index.html", ".env.example"):
        (app / rel).parent.mkdir(parents=True, exist_ok=True)
        (app / rel).write_bytes(b"x\n")
    (app / "hud" / "package.json").write_text('{"dependencies": {}}', encoding="utf-8")
    (app / "requirements.lock").write_text(LOCK, encoding="utf-8")
    shutil.copytree(MAC, app / "installer" / "mac")
    out = tmp_path / "m.zip"
    mz.build(str(app), str(out), names={"beta"})
    with zipfile.ZipFile(out) as z:
        modes = {i.filename: (i.create_system, i.external_attr >> 16) for i in z.infolist()}
        for name in SCRIPTS:
            assert modes["Tactwell-Mac/" + name] == (3, 0o100755)
            data = z.read("Tactwell-Mac/" + name)
            assert data.startswith(b"#!/bin/bash\n") and b"\r" not in data
        assert modes["Tactwell-Mac/app/basil/__init__.py"] == (3, 0o100644)
        assert {"Tactwell-Mac/READ ME FIRST.txt", "Tactwell-Mac/requirements-mac.lock",
                "Tactwell-Mac/app/.env.example", "Tactwell-Mac/app/hud/dist/index.html"} <= set(modes)


def test_the_sender_is_named_only_in_a_zip_built_for_them(tmp_path):
    app = tmp_path / "app"
    for rel in ("basil/__init__.py", "hud/dist/index.html"):
        (app / rel).parent.mkdir(parents=True, exist_ok=True)
        (app / rel).write_bytes(b"x\n")
    (app / "hud" / "package.json").write_text('{"dependencies": {}}', encoding="utf-8")
    (app / "requirements.lock").write_text(LOCK, encoding="utf-8")
    shutil.copytree(MAC, app / "installer" / "mac")
    mz.build(str(app), str(tmp_path / "m.zip"), names={"beta"}, to="Sam")
    with zipfile.ZipFile(tmp_path / "m.zip") as z:
        for name in ("selftest.py", "Test Tactwell.command", "READ ME FIRST.txt"):
            text = z.read("Tactwell-Mac/" + name).decode()
            assert "Sam" in text and mz.SENDER not in text, name
    with pytest.raises(mz.br.BuildError, match="plain name"):
        mz.build(str(app), str(tmp_path / "n.zip"), names={"beta"}, to='x"; rm -rf ~')


def stage(tmp_path):
    """The package folder with stand-ins: a Python that records what it was asked, curl that finds nothing, open."""
    home = tmp_path / "Tactwell Mac"  # a space in the path, as a real folder may have
    (home / "app").mkdir(parents=True)
    (home / "app" / ".env.example").write_bytes(b"A=1\n")
    (home / "requirements-mac.lock").write_bytes(b"")
    for name in SCRIPTS + ["selftest.py"]:
        shutil.copyfile(MAC / name, home / name)
    tools = tmp_path / "tools"
    tools.mkdir()
    fake_python = (b'#!/bin/bash\necho "$*" >> "$CALLS"\n'
                   b'if [ "$2" = venv ]; then mkdir -p .venv/bin; cp "$0" .venv/bin/python; fi\nexit 0\n')
    for name, body in {"python": fake_python, "curl": b"#!/bin/bash\nexit 7\n", "open": b'#!/bin/bash\necho "open $*" >> "$CALLS"\n',
                       "ollama": b'#!/bin/bash\necho "ollama $*" >> "$CALLS"\n', "sleep": b"#!/bin/bash\nexit 0\n"}.items():
        (tools / name).write_bytes(body)
        (tools / name).chmod(0o755)
    return home, tools


def run(home, tools, script, python, typed="", **extra):
    calls = home.parent / "calls.txt"
    env = dict(os.environ, CALLS=calls.as_posix(), TACTWELL_PYTHON=python, **extra)
    env.pop("ANTHROPIC_API_KEY", None)
    done = subprocess.run([bash(), "-c", 'PATH="$(cd "$1" && pwd):$PATH"; export PATH; exec bash "$2"', "-",
                           tools.as_posix(), (home / script).as_posix()],
                          input=typed.encode(),  # bytes: text mode would add a carriage return on Windows
                          capture_output=True, env=env, timeout=120)
    done.stdout, done.stderr = done.stdout.decode(errors="replace"), done.stderr.decode(errors="replace")
    return done, calls.read_text() if calls.exists() else ""


@needs_bash
@pytest.mark.parametrize("script", SCRIPTS)
def test_scripts_parse(script):
    assert subprocess.run([bash(), "-n", (MAC / script).as_posix()]).returncode == 0


@needs_bash
def test_a_mac_without_python_is_sent_to_the_download_page(tmp_path):
    home, tools = stage(tmp_path)
    done, calls = run(home, tools, SCRIPTS[0], "/no/such/python", "\n")
    assert done.returncode == 2
    assert "does not have one yet" in done.stdout
    assert "open https://www.python.org/downloads/macos/" in calls
    assert not (home / ".venv").exists()


@needs_bash
def test_setup_installs_with_hashes_skips_the_model_unless_yes_and_starts_on_this_mac_only(tmp_path):
    home, tools = stage(tmp_path)
    done, calls = run(home, tools, SCRIPTS[0], (tools / "python").as_posix(), "\n\n")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "--require-hashes --only-binary=:all: -r requirements-mac.lock" in calls
    assert "-m basil serve --host 127.0.0.1 --port 8765" in calls
    assert "ollama" not in calls
    settings = (home / "app" / ".env").read_bytes()
    assert settings.startswith(b"A=1\n") and settings.endswith(b"\nHARDWARE_MODE=simulator\n")  # something to try
    assert "Setup finished" in (home / "install-log.txt").read_text()
    assert "Tactwell stopped" in (home / "tactwell-log.txt").read_text()


@needs_bash
def test_the_model_downloads_only_after_a_y_and_settings_are_kept(tmp_path):
    home, tools = stage(tmp_path)
    (home / "app" / ".env").write_bytes(b"MINE=1\n")
    done, calls = run(home, tools, SCRIPTS[0], (tools / "python").as_posix(), "y\n\n")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "ollama pull llama3.2" in calls and "ollama cp llama3.2 tactwell" in calls
    assert (home / "app" / ".env").read_bytes() == b"MINE=1\n"


@needs_bash
def test_starting_before_setup_says_so(tmp_path):
    home, tools = stage(tmp_path)
    done, calls = run(home, tools, SCRIPTS[1], (tools / "python").as_posix(), "\n")
    assert done.returncode == 1 and "Install Tactwell.command first" in done.stdout and calls == ""


TEST = "Test Tactwell.command"


def desktop(tmp_path):
    home = tmp_path / "home"
    (home / "Desktop").mkdir(parents=True)
    return home, home / "Desktop" / "Tactwell test report.txt"


@needs_bash
def test_one_click_without_python_still_leaves_a_report(tmp_path):
    home, tools = stage(tmp_path)
    mac_home, report = desktop(tmp_path)
    done, calls = run(home, tools, TEST, "/no/such/python", "\n", HOME=mac_home.as_posix())
    assert done.returncode == 2
    assert "double-click Test Tactwell.command again" in done.stdout
    assert "open https://www.python.org/downloads/macos/" in calls
    assert "FAIL  Python found" in report.read_text() and "email this file to the person who gave you Tactwell" in report.read_text()
    assert str(tmp_path.name) not in report.read_text()


@needs_bash
def test_one_click_sets_up_without_questions_tests_then_starts_and_is_safe_to_repeat(tmp_path):
    home, tools = stage(tmp_path)
    mac_home, report = desktop(tmp_path)
    # the stand-in Python also plays the self-test: it writes the report ($5) and says where ($7)
    fake = tools / "python"
    fake.write_bytes(fake.read_bytes().replace(
        b"exit 0\n", b'if [ "$1" = selftest.py ]; then echo report > "$5"; printf %s "$5" > "$7"; fi\nexit 0\n'))
    for _ in range(2):
        done, calls = run(home, tools, TEST, fake.as_posix(), "\n\n", HOME=mac_home.as_posix())
        assert done.returncode == 0, done.stdout + done.stderr
        assert report.exists() and "Please email this file to the person who gave you Tactwell." in done.stdout
    assert calls.count("-m venv --clear .venv") == 1 and "ollama" not in calls
    assert calls.count("-m basil serve --host 127.0.0.1 --port 8765") == 2
    assert "Press Return" not in (home / "install-log.txt").read_text()


def test_the_report_names_nothing_about_the_mac_or_its_owner():
    words = {"/Users/casey/Downloads/Tactwell-Mac": "<folder>", "/Users/casey": "<home>", "casey": "<user>",
             "Caseys-MacBook.local": "<computer>", "Al": "<name>"}
    raw = ("File /Users/casey/Downloads/Tactwell-Mac/app/x.py\n/Users/other/y at Caseys-MacBook.local\n"
           "ANTHROPIC_API_KEY=sk-ant-abc123def456 Authorization: Bearer abc.def password: hunter2\n"
           "https://me:pw@pypi.local/simple?key=zzz999 from 192.168.1.20, kept 127.0.0.1 ; mail s.x@example.com\n"
           "/private/var/folders/ab/xy/T/z  token=" + "a1" * 20 + "\n"
           "PASS  Reminder without an API key: the test reminder is listed. Also Al said hello.\n")
    out = selftest.redact(raw, words)
    for gone in ("casey", "Casey", "other/y", "sk-ant", "abc.def", "hunter2", "me:pw", "zzz999", "192.168",
                 "ab/xy", "a1a1a1", "example.com", " Al "):
        assert gone not in out, gone
    assert "127.0.0.1" in out and "API key: the test reminder is listed" in out and "Also <name> said" in out
    assert "ANTHROPIC_API_KEY=<hidden>" in out


def test_the_throwaway_copy_leaves_her_settings_and_logs_behind():
    assert selftest.LEFT_OUT("app", [".env", "x.log", ".env.example", "basil"]) == {".env", "x.log"}
    assert "ANTHROPIC_API_KEY" not in selftest.clean_env("t")
