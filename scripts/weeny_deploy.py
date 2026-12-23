"""Put Tactwell on your own weeny.cloud server. Read docs/HOSTING.md first.

    python scripts/weeny_deploy.py              makes the upload folder and lists it; sends nothing
    python scripts/weeny_deploy.py --push       uploads it (you must already have run weeny's login and create)
    python scripts/weeny_deploy.py --check URL  confirms the address answers nothing without a login or token

It never signs up, pays, logs in or handles a key. Only the code is uploaded: never data/, .env or your config.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHIP = ["basil", "hud/dist", "pyproject.toml", "README.md", "LICENSE", "NOTICE.md"]  # everything else stays on this PC
APP, PORT = "tactwell", 8765
BUILD = """set -e
python3 -m venv .venv
.venv/bin/pip install -e .
"""
START = f"""set -e
[ -n "$BASIL_API_TOKEN" ] || {{ echo "Set BASIL_API_TOKEN first (docs/HOSTING.md, step 4)."; exit 1; }}
export BASIL_DATA_DIR="$WEENY_DATA_DIR" BASIL_BEHIND_PROXY=1 HARDWARE_MODE=off
exec .venv/bin/python -m basil serve --host 127.0.0.1 --port {PORT}
"""


def stage(target: Path, root: Path = ROOT) -> list[str]:
    """Copy only the code into ``target``; returns the file names."""
    if not (root / "hud/dist/index.html").is_file():
        raise SystemExit("The web screens aren't built. Run: cd hud && npm ci && npm run build")
    for name in SHIP:
        source, to = root / name, target / name
        if source.is_dir():
            shutil.copytree(source, to, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".env*", "*.db"))
        else:
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, to)
    for name, text in (("weeny-build.sh", BUILD), ("weeny-start.sh", START)):
        (target / name).write_bytes(text.encode("utf-8"))  # Linux line endings, also from Windows
    return sorted(p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file())


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: object) -> None:  # a sign-in redirect is a refusal, not a page to follow
        return None


def locked(url: str) -> bool:
    """True when the private API gives nothing to a stranger."""
    try:
        request = urllib.request.Request(url.rstrip("/") + "/api/state", headers={"User-Agent": "deploy-check"})
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=20) as reply:
            return "application/json" not in reply.headers.get("Content-Type", "")  # a sign-in page is fine
    except urllib.error.HTTPError as exc:
        return exc.code in (301, 302, 303, 307, 401, 403)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--push", action="store_true", help="upload to your weeny.cloud server")
    parser.add_argument("--check", metavar="URL", help="the address weeny gave the app")
    args = parser.parse_args(argv)
    if args.check:
        good = locked(args.check)
        print("ok: strangers get nothing" if good else
              "NOT SAFE: the address answered without a login. Remove the app from the server now.")
        return 0 if good else 1
    with tempfile.TemporaryDirectory() as folder:
        files = stage(Path(folder))
        if not args.push:
            print("\n".join(files))
            print(f"{len(files)} files would be uploaded. Nothing was sent. Add --push to upload.")
            return 0
        npx = shutil.which("npx")
        if not npx:
            print("Node.js (npx) isn't installed.")
            return 1
        done = subprocess.run([npx, "--yes", "weeny-cloud", "push", folder, APP, "--build", "sh weeny-build.sh",
                               "--", "sh", "weeny-start.sh"], check=False)
        if done.returncode == 0:
            print("Uploaded. Next: docs/HOSTING.md, step 4.")
        return done.returncode


if __name__ == "__main__":
    sys.exit(main())
