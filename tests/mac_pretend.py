"""A pretend Mac for the Mac installer tests: stand-in Mac commands on PATH, a pretend release and a home folder
whose name has a space and an accent. It runs on Linux only and it is not a Mac: what macOS itself does (Gatekeeper,
its own curl, ps and lsof) is only imitated. Nothing here reaches a network; downloads are file:// copies."""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAC = ROOT / "installer" / "mac"
ON_LINUX = sys.platform.startswith("linux") and bool(shutil.which("bash")) and Path("/proc/self/cmdline").exists()
linux_only = unittest.skipUnless(ON_LINUX, "the pretend Mac needs Linux, bash and /proc")
HOME_NAME = "Zoë Example"  # an invented person; a space and an accent, as a real home folder may have

STANDINS = {
    "uname": 'case "$1" in -m) echo "${FAKE_ARCH:-arm64}" ;; *) echo "${FAKE_OS:-Darwin}" ;; esac\n',
    # sw_vers answers 10.16 when SYSTEM_VERSION_COMPAT=1, as macOS 11 and later do for old programs
    "sw_vers": '[ "${SYSTEM_VERSION_COMPAT:-}" = 1 ] && { echo 10.16; exit 0; }\necho "${FAKE_MACOS:-15.5}"\n',
    "sysctl": '[ -n "${FAKE_TRANSLATED:-}" ] || exit 1\necho "$FAKE_TRANSLATED"\n',
    "df": 'echo "Filesystem 1024-blocks Used Available Capacity Mounted on"\n'
          'echo "/dev/disk3s5 500000000 1 ${FAKE_FREE_KB:-90000000} 1% /"\n',
    "open": 'echo "open $*" >> "$FAKE_CALLS"\n',
    # lsof: FAKE_LSOF_CMD names another program; FAKE_LSOF_BLIND=1 sees nothing (a program of another account,
    # which lsof without sudo cannot see on a Mac); otherwise whoever answers on the port is this install's server
    "lsof": 'port="$(printf \'%s\\n\' "$@" | sed -n \'s/^-iTCP:\\([0-9]*\\)$/\\1/p\')"\n'
            '[ -n "${FAKE_LSOF_BLIND:-}" ] && exit 1\n'
            'if [ -n "${FAKE_LSOF_CMD:-}" ]; then printf \'p%s\\nc%s\\n\' "${FAKE_LSOF_PID:-99999}" "$FAKE_LSOF_CMD"; exit 0; fi\n'
            'if "$REAL_CURL" --noproxy "*" -fs -m 1 -o /dev/null "http://127.0.0.1:$port/"; then\n'
            '  printf \'p%s\\ncPython\\n\' "$(cat "$TACTWELL_HOME_DIR/tactwell.pid" 2>/dev/null)"; exit 0\nfi\nexit 1\n',
    "shasum": '[ -n "${FAKE_SHASUM_BROKEN:-}" ] && { echo "shasum: perl: command not found" >&2; exit 127; }\n'
              'shift 2\nsha256sum "$@"\n',
    "openssl": '[ -n "${FAKE_OPENSSL_BROKEN:-}" ] && exit 127\n'
               '[ "$1 $2 $3" = "dgst -sha256 -r" ] || exit 1\nsha256sum "$4" | sed \'s/  / */\'\n',
    # curl: local addresses and file:// copies go to the real curl. The release file (tactwell-*.tar.gz) obeys
    # FAKE_NET: "down" fails at once (7), "drop" writes half the file then stops (FAKE_DROP_CODE, default 56),
    # "stall" stops sending: it hangs unless a speed limit or a time limit was asked for (then 28, as curl does)
    "curl": 'echo "curl $*" >> "$FAKE_CALLS"\n'
            'case "$*" in *tactwell-*.tar.gz*) ;; *) exec "$REAL_CURL" "$@" ;; esac\n'
            'out=""; prev=""; for a in "$@"; do [ "$prev" = -o ] && out="$a"; prev="$a"; done\n'
            'case "${FAKE_NET:-}" in\n'
            '  down) exit 7 ;;\n'
            '  drop) "$REAL_CURL" -s "$@" && head -c "$(( $(wc -c < "$out") / 2 ))" "$out" > "$out.half" && mv "$out.half" "$out"\n'
            '        exit "${FAKE_DROP_CODE:-56}" ;;\n'
            '  stall) case " $* " in *" --speed-time "*|*" -m "*|*" --max-time "*) sleep 1; exit 28 ;; esac\n'
            '         sleep 3600; exit 28 ;;\n'
            'esac\nexec "$REAL_CURL" "$@"\n',
}
# ps -p PID -o command=: the real command line, without the bash that runs a pretend python3. With FAKE_PS_VIS=1
# and a locale that is not UTF-8, bytes above 127 come out the way BSD vis(3) writes them (\M-C\M-+ for an e with
# two dots). That is an assumption about macOS ps, not something checked on a Mac.
PY_STANDINS = {
    "ps": """import os, sys
try:
    raw = open("/proc/%s/cmdline" % sys.argv[2], "rb").read()
except (OSError, IndexError):
    sys.exit(1)
parts = raw.rstrip(b"\\0").split(b"\\0")
if parts and parts[0].endswith(b"bash"):
    parts = parts[1:]
line = b" ".join(parts)
where = (os.environ.get("LC_ALL") or os.environ.get("LANG") or "").upper()  # Python itself may set LC_CTYPE
if os.environ.get("FAKE_PS_VIS") and "UTF-8" not in where and "UTF8" not in where:
    line = b"".join(b"\\\\M-" + bytes([c - 128]) if c > 127 else bytes([c]) for c in line)
sys.stdout.buffer.write(line + b"\\n")
""",
}
# Never needed by the installer: each says so in the call log and fails, so a run shows whether anything asked.
REFUSING = ["sudo", "brew", "launchctl", "xattr", "codesign", "spctl"]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def hold_port(port: int, wait_s: float = 10) -> socket.socket:
    """A listener on 127.0.0.1:port, playing a program the stand-in lsof cannot see. Waits while a just-stopped
    server lets go of the port."""
    import time
    end = time.monotonic() + wait_s
    while True:
        s = socket.socket()
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            s.listen(5)
            return s
        except OSError:
            s.close()
            if time.monotonic() > end:
                raise
            time.sleep(0.2)


def clean_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """This machine's environment without proxies or keys: the tests talk to 127.0.0.1 and file:// only."""
    env = {k: v for k, v in os.environ.items()
           if "proxy" not in k.lower() and not k.startswith(("ANTHROPIC", "TACTWELL", "FAKE_", "BASIL", "LC_"))}
    env.update(extra or {})
    return env


class PretendMac:
    """One pretend Mac in ``tmp``: stand-ins in tmp/bin, a release in tmp/release, HOME at tmp/<HOME_NAME>."""

    def __init__(self, tmp: Path, version: str = "0.2.0", min_macos: str = "13.0") -> None:
        self.tmp, self.version = tmp, version
        self.bin, self.release, self.calls = tmp / "bin", tmp / "release", tmp / "calls.log"
        self.home = tmp / HOME_NAME
        self.root = self.home / "Library" / "Application Support" / "Tactwell"
        self.app = self.home / "Applications" / "Tactwell.app"
        self.port = free_port()
        self.home.mkdir(parents=True)
        self.calls.write_text("", encoding="utf-8")
        self.bin.mkdir()
        for name, body in STANDINS.items():
            self._tool(name, body)
        for name, body in PY_STANDINS.items():
            path = self.bin / name
            path.write_text(f"#!{sys.executable}\n" + body, encoding="utf-8", newline="\n")
            path.chmod(0o755)
        for name in REFUSING:
            self._tool(name, f'echo "{name} $*" >> "$FAKE_CALLS"\necho "{name}: not allowed here" >&2\nexit 1\n')
        self.install_sh = self._make_release(min_macos)

    def _tool(self, name: str, body: str) -> None:
        path = self.bin / name
        path.write_text("#!/bin/bash\n" + body, encoding="utf-8", newline="\n")
        path.chmod(0o755)

    def _make_release(self, min_macos: str) -> Path:
        stage = self.tmp / "stage"
        (stage / "python" / "bin").mkdir(parents=True)
        (stage / "app").mkdir()
        # The pretend python3 serves the app folder on BASIL_PORT, like Tactwell's server answering "/".
        py = stage / "python" / "bin" / "python3"
        py.write_text('#!/bin/bash\n[ "$1" = "-c" ] && exit 0\n'
                      f'"{sys.executable}" -m http.server --bind 127.0.0.1 "$BASIL_PORT" & child=$!\n'
                      "trap 'kill $child; exit 0' TERM\nwait $child\n", encoding="utf-8", newline="\n")
        py.chmod(0o755)
        (stage / "app" / ".env.example").write_text("EXAMPLE=1\n", encoding="utf-8")
        self.release.mkdir()
        for arch in ("arm64", "x86_64"):
            tarball = self.release / f"tactwell-{self.version}-macos-{arch}.tar.gz"
            subprocess.run(["tar", "-czf", str(tarball), "-C", str(stage), "python", "app"], check=True)
            digest = subprocess.run(["sha256sum", str(tarball)], capture_output=True, text=True, check=True)
            (self.release / f"{arch}.sha256").write_text(digest.stdout.split()[0] + "\n", encoding="utf-8")
            (self.release / f"{arch}.min-macos").write_text(min_macos + "\n", encoding="utf-8")
            (self.release / f"{arch}.mb").write_text("1\n", encoding="utf-8")
        rendered = subprocess.run(["bash", str(ROOT / "scripts" / "build_mac_bundle.sh"), "render", self.version,
                                   str(self.release)], capture_output=True, text=True, check=True,
                                  env=clean_env({"REPO": "example/tactwell"}))
        out = self.tmp / "install.sh"
        out.write_text(rendered.stdout, encoding="utf-8", newline="\n")
        return out

    def env(self, **extra: str) -> dict[str, str]:
        return clean_env({"PATH": f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}", "HOME": str(self.home),
                          "FAKE_CALLS": str(self.calls), "REAL_CURL": shutil.which("curl") or "curl",
                          "REAL_PY": sys.executable, "TACTWELL_TEST": "1", "TACTWELL_PORT": str(self.port),
                          "TACTWELL_HOME_DIR": str(self.root), "LANG": "en_US.UTF-8",
                          "TACTWELL_DOWNLOAD_BASE": "file://" + str(self.release), **extra})

    def install(self, *args: str, timeout: float = 60, shell: str = "bash", **extra: str):
        """install.sh read from a pipe, as ``curl ... | bash`` runs it. A run that hangs comes back as None."""
        return run_group([shell, "-s", "--", *args], self.install_sh.read_bytes(), self.env(**extra), timeout)

    def tool(self, *args: str, timeout: float = 120, **extra: str):
        return subprocess.run([str(self.root / "tactwell"), *args], capture_output=True, env=self.env(**extra),
                              timeout=timeout)

    def answers(self) -> bool:
        done = subprocess.run([shutil.which("curl") or "curl", "--noproxy", "*", "-fs", "-m", "2", "-o", os.devnull,
                               f"http://127.0.0.1:{self.port}/"], env=clean_env())
        return done.returncode == 0

    def stop(self) -> None:
        """Ends any pretend server this Mac started, whatever the tool under test thinks."""
        pid_file = self.root / "tactwell.pid"
        if pid_file.is_file():
            try:
                pid = int(pid_file.read_text().strip())
                os.kill(pid, 15)
            except (ValueError, OSError):
                pass

    def called(self) -> str:
        return self.calls.read_text(encoding="utf-8")


def run_group(command: list[str], given: bytes, env: dict[str, str], timeout: float, cwd: Path | None = None):
    """Run in its own process group; a run that hangs is ended with everything it started and comes back as None."""
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               env=env, cwd=cwd, start_new_session=True)
    try:
        out, err = process.communicate(given, timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, 9)
        process.communicate()
        return None
    return subprocess.CompletedProcess(command, process.returncode, out, err)


def text(done) -> str:
    return (done.stdout + done.stderr).decode("utf-8", "replace")


# ---- start.sh (the developer's way in) with stand-in Pythons and npm, and none of this machine's own

def fake_python(version: str) -> str:
    """A stand-in Python of one version: venv copies it (so a .venv keeps its version), pip and basil only report."""
    return f"""#!/bin/bash
VER={version}
case "$1" in
  -c) case "$2" in *ensurepip*) exit 0 ;; *version_info*) echo "$VER"; exit 0 ;; esac; exit 0 ;;
  --version|-V) echo "Python $VER.6"; exit 0 ;;
  -m) case "$2" in
        venv) mkdir -p "$3/bin" && cp "$0" "$3/bin/python" &&
              printf 'PATH="%s/bin:$PATH"\\n' "$(cd "$3" && pwd)" > "$3/bin/activate"; exit 0 ;;
        pip) echo "python$VER $*" >> "$FAKE_CALLS"
             case "$VER $*" in "3.9 -m pip install -e"*)
               echo "ERROR: Package 'basil' requires a different Python: 3.9.6 not in '>=3.10'" >&2; exit 1 ;; esac
             exit 0 ;;
        basil) echo "basil $3 ran with Python $VER"; exit 0 ;;
      esac ;;
esac
exit 0
"""


class PretendDevBox:
    """A copy of start.sh in a folder with a space and an accent, run with only the stand-in Pythons given."""

    TOOLS = ["bash", "cat", "cp", "dirname", "env", "head", "mkdir", "rm", "sed", "touch", "ls", "chmod", "sleep"]

    def __init__(self, tmp: Path, pythons: dict[str, str], npm_exit: int | None = None) -> None:
        self.dir = tmp / "Tactwell Zoë"
        (self.dir / "hud").mkdir(parents=True)
        shutil.copyfile(ROOT / "start.sh", self.dir / "start.sh")
        (self.dir / "start.sh").chmod(0o755)
        (self.dir / "pyproject.toml").write_text("[project]\nname = 'basil'\n", encoding="utf-8")
        (self.dir / ".env.example").write_text("A=1\n", encoding="utf-8")
        self.bin, self.calls = tmp / "bin", tmp / "calls.log"
        self.bin.mkdir()
        self.calls.write_text("", encoding="utf-8")
        for tool in self.TOOLS:  # this machine's basic tools, but not its Pythons or npm
            found = shutil.which(tool)
            if found:
                (self.bin / tool).symlink_to(found)
        for name, version in pythons.items():
            (self.bin / name).write_text(fake_python(version), encoding="utf-8", newline="\n")
            (self.bin / name).chmod(0o755)
        if npm_exit is not None:
            (self.bin / "npm").write_text(f'#!/bin/bash\necho "npm $*" >> "$FAKE_CALLS"\nexit {npm_exit}\n',
                                          encoding="utf-8", newline="\n")
            (self.bin / "npm").chmod(0o755)

    def run(self, timeout: float = 60):
        env = clean_env({"PATH": str(self.bin), "FAKE_CALLS": str(self.calls), "HOME": str(self.dir.parent)})
        env.pop("PYTHON", None)
        return run_group([str(self.bin / "bash"), str(self.dir / "start.sh")], b"", env, timeout, cwd=self.dir.parent)
