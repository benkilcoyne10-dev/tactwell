#!/usr/bin/env python3
"""Build the Mac test zip from a scanned export that has a built dashboard in hud/dist. Run on the release machine.

    python scripts/build_mac_zip.py --app EXPORT --out FILE.zip [--dashboard-licenses node_modules]

The zip holds the app, installer/mac's .command files (with the Unix execute bit), self-test and read-me, and a cut of
requirements.lock for Mac. No Python and no packages are inside: setup downloads them on the Mac, hash checked.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import tempfile
import zipfile
from importlib import metadata

import build_release as br

FOLDER = "Tactwell-Mac"
# Left off Mac: phone notifications (cryptography has no Intel Mac wheel in the locked version, and pywebpush's
# http-ece has no wheel at all) and .fit file import (fitparse is not in the lock). Both are imported only on use.
DROPPED = {"cryptography", "pywebpush", "fitparse"}
MAC_ENVS = [dict(br.WIN, sys_platform="darwin", platform_system="Darwin", os_name="posix", platform_machine=m,
                 python_version=v, python_full_version=v + ".0")
            for m in ("arm64", "x86_64") for v in ("3.12", "3.13", "3.14")]
TOP = ["Test Tactwell.command", "Install Tactwell.command", "Start Tactwell.command", "selftest.py",
       "READ ME FIRST.txt"]


def closure(roots):
    """Every distribution the roots need on a Mac, read from the packages installed on this machine."""
    seen, todo = set(), []
    for r in roots:
        name, extras, marker = br.parse_req(r)
        # a Windows-only line (tzdata) is not installed on a Mac, so it can't be read there either
        if name not in DROPPED and any(br.marker_true(marker, None, env) for env in MAC_ENVS):
            todo += [(name, "")] + [(name, e) for e in extras]
    while todo:
        name, extra = todo.pop()
        if (name, extra) in seen:
            continue
        seen.add((name, extra))
        try:
            requires = metadata.distribution(name).requires or []
        except metadata.PackageNotFoundError:
            raise br.BuildError(f"{name} is needed on Mac but isn't installed here, so its needs can't be read")
        for line in requires:
            dep, extras, marker = br.parse_req(line)
            if any(br.marker_true(marker, extra or None, env) for env in MAC_ENVS):
                if dep in DROPPED:
                    raise br.BuildError(f"{name} needs {dep}, which the Mac build leaves out")
                todo += [(dep, "")] + [(dep, e) for e in extras]
    return {n for n, _ in seen}


def mac_lock(lock_text, names):
    """The blocks of requirements.lock for these names (pins and hashes unchanged)."""
    blocks, found = [], set()
    for block in re.findall(r"^[A-Za-z0-9].*(?:\n[ \t]+.*)*", lock_text, re.M):
        name = br.norm(re.split(r"[=\[ ]", block, maxsplit=1)[0])
        if name in names:
            blocks.append(block.rstrip(" \\"))
            found.add(name)
    if names - found:
        raise br.BuildError("not in requirements.lock: " + ", ".join(sorted(names - found)))
    return "# Mac packages, cut from requirements.lock. Install with --require-hashes.\n" + "\n".join(blocks) + "\n"


def write_zip(root, out):
    files = sorted(os.path.relpath(os.path.join(dp, f), root).replace(os.sep, "/")
                   for dp, _, fn in os.walk(root) for f in fn)
    with zipfile.ZipFile(out, "x", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for rel in files:
            info = zipfile.ZipInfo(FOLDER + "/" + rel, br.FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3                       # Unix, so the Mac unzipper honours the mode bits
            info.external_attr = (0o100755 if rel.endswith(".command") else 0o100644) << 16
            with open(os.path.join(root, *rel.split("/")), "rb") as f:
                z.writestr(info, f.read(), compresslevel=9)
    return len(files)


# What the scripts and read-me call the sender; --to puts a name there, so the public code carries none.
SENDER = "the person who gave you Tactwell"


def build(app, out, dashboard_extra=None, names=None, to=None):
    if to and not re.fullmatch(r"[A-Za-z][A-Za-z ]{0,40}", to):
        raise br.BuildError("--to takes a plain name: letters and spaces")
    with open(os.path.join(app, "requirements.lock"), encoding="utf-8") as f:
        lock = mac_lock(f.read(), names or closure(br.core_requirements(app)))
    with tempfile.TemporaryDirectory() as root:
        br.stage_app(app, os.path.join(root, "app"))
        br.dashboard_licenses(app, os.path.join(root, "app", "LICENSES"), dashboard_extra)
        for name in TOP:
            shutil.copyfile(os.path.join(app, "installer", "mac", name), os.path.join(root, name))
            with open(os.path.join(root, name), "rb") as f:
                data = f.read()
            if b"\r" in data:
                raise br.BuildError(f"{name} has Windows line endings")
            if to:
                with open(os.path.join(root, name), "wb") as f:
                    f.write(data.replace(SENDER.encode(), to.encode()))
        with open(os.path.join(root, "requirements-mac.lock"), "w", encoding="utf-8", newline="\n") as f:
            f.write(lock)
        return write_zip(root, out)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--app", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--dashboard-licenses")
    p.add_argument("--to", help="who the tester sends the report to")
    a = p.parse_args(argv)
    n = build(a.app, a.out, a.dashboard_licenses, to=a.to)
    print(f"files {n} bytes {os.path.getsize(a.out)}\nsha256 {br.sha256_file(a.out)}")


if __name__ == "__main__":
    main()
