"""Zip Basil's code before an unattended change, and put it back if the change fails.

    .venv\\Scripts\\python.exe scripts\\snapshot.py <label>                        -> data\\snapshots\\<YYYYmmdd-HHMMSS>-<label>.zip
    .venv\\Scripts\\python.exe scripts\\snapshot.py --changed <zip>                -> what differs from the zip now
    .venv\\Scripts\\python.exe scripts\\snapshot.py --restore <zip> --only <file>…  -> just those files put back
    .venv\\Scripts\\python.exe scripts\\snapshot.py --restore <zip>                -> every file in the zip put back

Only code and docs go in: basil/, tests/, scripts/, hud/src, hud/public, the HUD's config files, the example
configs and the top-level docs and requirements. Never data/, .env, credentials, .venv, node_modules or build
output, so a restore can't touch the user's data or secrets. A restore lists files that are new since the snapshot
instead of deleting them; delete those yourself if the failed change made them. The newest 40 are kept.

Live sessions edit the repo while the overnight builder runs, so roll back with --only and the files your own
change touched: a full restore would also undo their work (and every changelog entry since the snapshot).
"""
from __future__ import annotations

import argparse
import re
import sys
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "snapshots"
KEEP = 40
KEEP_S = 3 * 86400  # and everything this recent: a busy day makes more than 40
TREES = ["basil", "tests", "scripts", "hud/src", "hud/public"]
FILES = ["hud/index.html", "hud/package.json", "hud/package-lock.json", "hud/vite.config.ts", "hud/tsconfig.json",
         "hud/tsconfig.app.json", "hud/tsconfig.node.json", "config/ha_entities.example.json", "config/mcp.example.json",
         "pyproject.toml", "requirements.txt", "requirements-optional.txt", "start.ps1", "start.sh", ".env.example",
         ".gitignore", "Dockerfile", "docker-compose.yml"]
SKIP_DIRS = {"__pycache__", "node_modules", ".pytest_cache"}
NEVER = re.compile(r"(^|/)\.env$|credentials?\.json$|secret|(^|/)token\.json$", re.IGNORECASE)
# What a credential looks like inside a file: an Anthropic key, or a refresh token's value (the word alone, as in
# code that handles one, is fine). The API token itself is matched exactly.
SECRET_PATTERNS = [
    ("an Anthropic API key", re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}")),
    ("a refresh token", re.compile(r"""refresh_token["']?\s*[:=]\s*["']?(?!\{|<|\$|os\.|env|None|null)[A-Za-z0-9/_.+\-]{20,}""")),
    ("a Google refresh token", re.compile(r"\b1//0[A-Za-z0-9_\-]{30,}")),
]
SCAN_MAX_BYTES = 2_000_000


def api_token(root: Path | None = None) -> str:
    """BASIL_API_TOKEN from the environment or .env, read without printing it (only to look for it in files)."""
    import os

    if os.environ.get("BASIL_API_TOKEN"):
        return os.environ["BASIL_API_TOKEN"]
    env = (root or ROOT) / ".env"
    try:
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("BASIL_API_TOKEN="):
                return line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return ""


def secret_in(path: Path, token: str = "") -> str:
    """What credential-looking thing the file holds ('' when clean). Big files are skipped."""
    try:
        if path.stat().st_size > SCAN_MAX_BYTES:
            return ""
        text = path.read_bytes().decode("utf-8", errors="ignore")
    except OSError:
        return ""
    if len(token) >= 8 and token in text:
        return "the API token"
    for what, pattern in SECRET_PATTERNS:
        if pattern.search(text):
            return what
    return ""


def scan(files: list[Path], token: str = "") -> tuple[list[Path], list[tuple[Path, str]]]:
    """(files safe to zip, [(refused file, why)])."""
    kept, refused = [], []
    for p in files:
        why = secret_in(p, token)
        if why:
            refused.append((p, why))
        else:
            kept.append(p)
    return kept, refused


def members() -> list[Path]:
    found = [ROOT / f for f in FILES if (ROOT / f).is_file()]
    found += [p for p in ROOT.glob("*.md") if p.is_file()]
    for tree in TREES:
        base = ROOT / tree
        if base.is_dir():
            found += [p for p in base.rglob("*")
                      if p.is_file() and not SKIP_DIRS.intersection(p.relative_to(ROOT).parts)]
    return sorted({p for p in found if not NEVER.search(p.relative_to(ROOT).as_posix())})


def snapshot(label: str) -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^a-z0-9-]+", "-", label.lower()).strip("-")[:60] or "run"
    path = OUT / f"{datetime.now():%Y%m%d-%H%M%S}-{safe}.zip"
    files, refused = scan(members(), api_token())
    for p, why in refused:  # never zip a credential; name the file so it gets cleaned up
        print(f"refused (holds {why}): {p.relative_to(ROOT).as_posix()}")
    draft = path.with_name(path.name + ".part")  # an interrupted run never counts as a snapshot
    try:
        with zipfile.ZipFile(draft, "w", zipfile.ZIP_DEFLATED) as z:
            for p in files:
                z.write(p, p.relative_to(ROOT).as_posix())
        draft.replace(path)
    finally:
        draft.unlink(missing_ok=True)
    for old in sorted(OUT.glob("*.zip"))[:-KEEP]:
        if datetime.now().timestamp() - old.stat().st_mtime > KEEP_S:
            old.unlink()
    print(f"snapshot: {path} ({len(files)} files)")
    return path


def _zip(zip_path: Path) -> Path:
    return OUT / zip_path.name if not zip_path.is_file() and (OUT / zip_path.name).is_file() else zip_path


def _repo_name(path: str) -> str:
    """'basil\\x.py', './basil/x.py' or C:\\...\\basil\\basil\\x.py -> 'basil/x.py', as the zip names it."""
    p = Path(path)
    if p.is_absolute():
        try:
            return p.resolve().relative_to(ROOT.resolve()).as_posix()
        except ValueError:
            return p.as_posix()
    name = path.replace("\\", "/")
    while name.startswith("./"):
        name = name[2:]
    return name


def left_out(name: str) -> bool:
    """A file snapshots skip on purpose (a secret by its name or by what it holds): absent from a zip says nothing
    about whether it is new."""
    return bool(NEVER.search(name)) or ((ROOT / name).is_file() and bool(secret_in(ROOT / name, api_token())))


def restore(zip_path: Path, only: list[str] | None = None) -> list[str]:
    """Put files back from a snapshot: only the ones named (the failed change's own files), or all of them."""
    zip_path = _zip(zip_path)
    put_back: list[str] = []
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
        wanted = names
        if only is not None:
            asked = [_repo_name(p) for p in only]
            wanted = [n for n in names if n in set(asked)]
            for name in asked:
                if name in names:
                    continue
                if left_out(name):
                    print(f"never in snapshots, so NOT restored (don't delete it; check it by hand): {name}")
                else:
                    print(f"not in the snapshot (new since it; delete it if your change made it): {name}")
        for name in wanted:
            target = (ROOT / name).resolve()
            if ROOT.resolve() not in target.parents or NEVER.search(name):
                print(f"skipped (outside the repo or a secret): {name}")
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(name))
            put_back.append(name)
    print(f"restored {len(put_back)} file{'' if len(put_back) == 1 else 's'} from {zip_path.name}")
    if only is None:
        new = sorted(n for n in {p.relative_to(ROOT).as_posix() for p in members()} - set(names) if not left_out(n))
        if new:
            print("new since the snapshot (delete them if the failed change made them):")
            for name in new:
                print(f"  {name}")
    return put_back


def changed(zip_path: Path) -> list[tuple[str, str]]:
    """[(how, file)] for every file that differs from the snapshot now: changed, new or gone. The builder reads
    this before a rollback, since a live session's edits since the snapshot show up here too."""
    zip_path = _zip(zip_path)
    out: list[tuple[str, str]] = []
    with zipfile.ZipFile(zip_path) as z:
        names = set(z.namelist())
        for name in sorted(names):
            target = ROOT / name
            if not target.is_file():
                out.append(("gone", name))
            elif target.read_bytes() != z.read(name):
                out.append(("changed", name))
    out += [("new", n) for n in sorted({p.relative_to(ROOT).as_posix() for p in members()} - names)]
    return out


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Snapshot Basil's code, or restore a snapshot.")
    ap.add_argument("label", nargs="?", default="run", help="what the snapshot is for (the item id)")
    ap.add_argument("--restore", type=Path, help="a snapshot zip to put back")
    ap.add_argument("--only", nargs="+", metavar="FILE", help="with --restore: put back only these files")
    ap.add_argument("--changed", type=Path, metavar="ZIP", help="list what differs from this snapshot now")
    args = ap.parse_args()
    if args.only and not args.restore:
        ap.error("--only goes with --restore")
    if args.changed:
        diff = changed(args.changed)
        for how, name in diff:
            print(f"{how}: {name}")
        print(f"{len(diff)} file{'' if len(diff) == 1 else 's'} differ from {_zip(args.changed).name}")
    elif args.restore:
        put_back = restore(args.restore, args.only)
        if args.only and len(put_back) < len({_repo_name(p) for p in args.only}):
            print("NOT everything asked for was restored")
            return 1
    else:
        snapshot(args.label)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
