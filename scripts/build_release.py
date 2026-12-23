"""Builds the one-zip release: the app, its built dashboard, a private Python and the app's packages,
all in one zip, so a new user installs nothing else for the app itself.

This runs on the release machine, never on a user's PC, and it downloads nothing. The release person fetches two
things first: Python's official "Windows embeddable package (64-bit)" zip, and a folder of the app's
packages as Windows wheels. This script checks both, puts them together and writes the zip.

    python build_release.py requirements APP              print the app's own package list, for pip download
    python build_release.py build --app APP --python-zip PY.zip --python-sha256 HEX --wheels WHEELS
                                  [--installer RENDERED] --out RELEASE.zip [--folder NAME]
                                  --vc-runtime DIR [--allow-license DIST] [--dashboard-licenses DIR] [--stt-model DIR]
                                  [--no-voice]

--installer is optional: without it the installer comes from the app folder itself (Install <name>.cmd and the files
at the top of installer\\; installer\\mac is the Mac's own and stays out of this Windows zip).

--mic-models (with --stt-model) ships the hands-free mic's Silero VAD and Smart Turn models in runtime/mic and checks
the wheels of pyproject's "mic" extra (sounddevice, vosk) the same way; its folder is pinned like the speech model's.
--stt-model ships a speech model in runtime/stt/<folder name> (voice input with nothing to install) and checks the
wheels of pyproject's "stt" extra (onnx-asr, onnxruntime) like the app's own. The folder needs the model's files,
MODEL.json (name, source, revision, license) and its LICENSE text. onnxruntime also needs Microsoft's C++ runtime
(msvcp140.dll, msvcp140_1.dll), which a PC without the Visual C++ Redistributable lacks: --vc-runtime names a folder
with Microsoft's signed copies, put next to python.exe.
Every zip also ships the natural voice's packages (pyproject's "voice-natural" extra: onnxruntime), which the
installer's voice step runs on, so --vc-runtime is needed for every build; --no-voice builds a zip without them.

What `build` refuses (and nothing is written):
  - a Python zip whose SHA-256 isn't the one given, or that isn't an embeddable package for the expected version
  - a wheel that isn't for Windows 64-bit and this Python, a source package, two versions of one package, a wheel
    whose files don't match its own RECORD hashes, or a wheel with a path that leaves its folder
  - a package the app needs (directly or through another package) that has no wheel in the folder
  - a package with no license information, or a GPL-family license, unless named with --allow-license
  - an app folder without its built dashboard, or with anything that looks like a Claude API key
  - a zip that would miss a file a clean Windows PC needs (REQUIRED_IN_ZIP, a file of the app's code, or a
    file in the source that the code names but the zip leaves out; NOT_SHIPPED_ON_PURPOSE lists the few
    left out on purpose)
  - an existing output file (it never overwrites)

What goes in the zip, under one top folder:
  the rendered installer, the app's code and built dashboard (tests, .env, .venv and node_modules left out),
  runtime/python (Python with the packages inside it), licenses/ (every license text found, and a table),
  BUILD-INFO.json, and MANIFEST.sha256 (every shipped app and runtime file with its SHA-256, which the installer
  checks before the first start).

Wheels:  python build_release.py requirements APP > app-requirements.txt
         python -m pip download --only-binary=:all: --platform win_amd64 --python-version 3.14
         --implementation cp --abi cp314 --abi abi3 --abi none -d WHEELS -r app-requirements.txt
         The list comes from pyproject.toml, which is what the build checks the wheels against. The repository's
         requirements.txt is a shorter developer list (no qrcode, and no tzdata, which Windows needs), so a folder
         filled from it stops the build with "no wheel for ...". With --stt-model or --mic-models, add
         --extra stt or --extra mic to the first line; add --extra voice-natural unless the build has --no-voice.
APP is a clean `git archive` of the repository with the built hud/dist copied in, never a working folder.

Standard library only.
"""
from __future__ import annotations

import argparse
import ast
import base64
import csv
import hashlib
import io
import itertools
import json
import os
import posixpath
import re
import shutil
import sys
import tempfile
import zipfile

import tomllib

# BEGIN LIVE_NAMES: the app's own folder names, as the installer's common.ps1 has them.
APP_MODULE = "basil"
DASHBOARD_DIR = "hud"
# END LIVE_NAMES

PY_TAG = "314"                                  # the Python the app is tested on
APP_DIRS = [APP_MODULE, DASHBOARD_DIR + "/dist", "config", "data", "samples", "voices", "scripts", "beta", "LICENSES"]
APP_FILES = ["pyproject.toml", ".env.example", "README.md", "start.ps1", "LICENSE", "NOTICE.md", "docs/PRIVACY.md",
             "SECURITY.md", "CHANGELOG.md", "docs/ADDING-A-SERVICE.md",
             "docs/HOSTING.md", "docs/PHONE.md", "docs/LINUX.md"]
SKIP_PARTS = {"__pycache__", ".git", ".venv", "node_modules", "tests", ".pytest_cache", ".mypy_cache", ".ruff_cache",
              "supertonic"}  # voices/supertonic is the user's own download (Open RAIL-M), never shipped
SKIP_NAMES = {".env", ".DS_Store", "Thumbs.db",
              # the owner's own work notes: personal names and paths, never in a release (tests/test_public_clean.py)
              "BACKLOG.md", "CHANGELOG_AUTO.md", "RESEARCH_LOG.md", "overnight_prompt.md",
              # the release scan's made-up examples, one shaped like a key: a build tool's file, not part of the app
              "release_scan_allow.txt"}
# some modules stay in the private build and never ship; the app starts without them. Which ones is listed in
# scripts/private_modules.py, which is itself left out of the export (an export has none to leave out).
def _private_modules():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "private_modules.py")
    if not os.path.isfile(path):
        return (), ()
    ns: dict = {}
    with open(path, encoding="utf-8") as f:
        exec(compile(f.read(), path, "exec"), ns)
    return tuple(ns["HIDDEN_MODULES"]), tuple(ns["OWNER_MODULES"])


PRIVATE_MODULES, OWNER_MODULES = _private_modules()
# the optional private words module marks the private build; the overnight builder's prompt names the owner and his
# PC folders; none of these ever shipped publicly
SKIP_FILES = ({f"{APP_MODULE}/cos/{m}.py" for m in PRIVATE_MODULES + OWNER_MODULES}
              | {f"{APP_MODULE}/cos/_private.py", f"{APP_MODULE}/_private_local.py", f"{APP_MODULE}/_private_routes.py", "scripts/private_modules.py", "scripts/public_export.py",
                 "scripts/overnight_prompt.md"})
MANIFEST = "MANIFEST.sha256"
MANIFEST_PREFIXES = ("runtime/", APP_MODULE + "/", DASHBOARD_DIR + "/dist/", "installer/")
KEY_PATTERN = re.compile(rb"sk-ant-[A-Za-z0-9_\-]{20,}")
COPYLEFT = re.compile(r"\b(A?GPL|LGPL|GNU (?:Affero |Lesser )?General Public)", re.I)
LICENSE_FILE = re.compile(r"^(LICEN[CS]E|COPYING|NOTICE|AUTHORS)", re.I)
FIXED_TIME = (1980, 1, 1, 0, 0, 0)
# Windows (Explorer's Extract All, and Python without long paths on) stops at 259 characters for a full path.
# Keeping the deepest path inside the zip under this leaves about 90 for the folder the user extracts it in.
MAX_PATH = 259
PATH_BUDGET = 170


class BuildError(Exception):
    pass


# ------------------------------------------------------------------------------------------------ small helpers
def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def norm(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def safe_member(name):
    """A zip member path that stays inside its folder."""
    if not name or name.startswith(("/", "\\")) or "\\" in name or re.match(r"^[A-Za-z]:", name):
        return False
    parts = name.split("/")
    return ".." not in parts and "" not in parts[:-1]


def core_requirements(app, extra=None):
    with open(os.path.join(app, "pyproject.toml"), "rb") as f:
        project = tomllib.load(f)["project"]
    extras = [extra] if isinstance(extra, str) else list(extra or [])
    return list(project.get("dependencies", [])) + [r for e in extras for r in project["optional-dependencies"][e]]


STT_EXTRA = "stt"  # the packages the built-in speech model runs on (pyproject.toml), checked like the app's own
MIC_EXTRA = "mic"  # with --mic-models: the hands-free mic's packages (sounddevice, vosk), checked the same way
VOICE_EXTRA = "voice-natural"  # the installer's natural voice step (voice-download) runs on onnxruntime; on unless --no-voice
MIC_FILES = ("silero_vad.onnx", "smart-turn-v3.2-cpu.onnx")  # the names the app looks for in runtime/mic


def stt_model(path, what="the speech model", flag="--stt-model"):
    """The --stt-model (or --mic-models) folder: the model's files, MODEL.json (name, source, revision, license) and
    its LICENSE text."""
    try:
        with open(os.path.join(path, "MODEL.json"), encoding="utf-8") as f:
            info = json.load(f)
    except (OSError, ValueError) as e:
        raise BuildError(f"{flag} needs a MODEL.json with name, source, revision and license ({e})")
    if not all(isinstance(info.get(k), str) and info[k] for k in ("name", "source", "revision", "license")):
        raise BuildError(f"{what}'s MODEL.json needs name, source, revision and license")
    if not os.path.isfile(os.path.join(path, "LICENSE")):
        raise BuildError(f"{what} folder needs its LICENSE text")
    if COPYLEFT.search(info["license"]):
        raise BuildError(f"{what} is under {info['license']}; not shipping it")
    # every model file pinned by SHA-256 in MODEL.json ({"sha256": {"<file>": "<hex>"}}), so the zip ships the
    # files that were checked, not whatever is in the folder on the day of the build
    pins = info.get("sha256")
    if not isinstance(pins, dict) or not pins:
        raise BuildError(f"{what}'s MODEL.json needs sha256: {{file: hex}} for each model file")
    present = {os.path.relpath(os.path.join(dp, f), path).replace(os.sep, "/")
               for dp, _, fn in os.walk(path) for f in fn} - {"MODEL.json", "LICENSE"}
    if unpinned := sorted(present - set(pins)):
        raise BuildError(f"{what} folder has {', '.join(unpinned)}, which MODEL.json's sha256 doesn't list")
    for name, want in sorted(pins.items()):
        if name not in present:
            raise BuildError(f"MODEL.json pins {name}, which {what} folder doesn't have")
        if not isinstance(want, str) or sha256_file(os.path.join(path, name)) != want.lower():
            raise BuildError(f"{what}'s {name} isn't the file MODEL.json pins (SHA-256 differs)")
    return info


def check_vc_runtime_source(folder):
    """Microsoft's terms let an app ship msvcp140*.dll from Visual Studio's Redist folder (Distributable Code); the
    copies in Windows' own System32 or SysWOW64 are the PC's, so a build never takes them from there."""
    parts = [p.lower() for p in re.split(r"[\\/]+", str(folder)) if p]
    if any(a == "windows" and b in ("system32", "syswow64") for a, b in itertools.pairwise(parts)):
        raise BuildError("--vc-runtime points at Windows' own copies; use the ones in Visual Studio's "
                         r"VC\Redist\MSVC\<version>\x64\Microsoft.VC14x.CRT folder")


REQ = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?\s*([^;]*)(?:;\s*(.*))?$")


def parse_req(text):
    m = REQ.match(text)
    if not m:
        raise BuildError(f"can't read the requirement {text!r}")
    extras = [e.strip() for e in (m.group(2) or "[]")[1:-1].split(",") if e.strip()]
    return norm(m.group(1)), extras, (m.group(4) or "").strip()


# ------------------------------------------------------------------------------------------------ markers
WIN = {"python_version": "3.14", "python_full_version": "3.14.0", "sys_platform": "win32", "platform_system": "Windows",
       "os_name": "nt", "platform_machine": "AMD64", "implementation_name": "cpython",
       "platform_python_implementation": "CPython", "implementation_version": "3.14.0", "platform_release": "",
       "platform_version": ""}
_MTOK = re.compile(r"\s*(\(|\)|and\b|or\b|not in\b|in\b|===|==|!=|<=|>=|~=|<|>|'[^']*'|\"[^\"]*\"|[A-Za-z_][A-Za-z0-9_.]*)")


def _vkey(v):
    return tuple(int(x) if x.isdigit() else 0 for x in re.findall(r"\d+", v)[:4])


def marker_true(marker, extra=None, env=WIN):
    """A small evaluator for the environment markers packages use. Unknown names count as an empty string."""
    if not marker:
        return True
    toks, pos = [], 0
    while pos < len(marker):
        m = _MTOK.match(marker, pos)
        if not m:
            raise BuildError(f"can't read the marker {marker!r}")
        toks.append(m.group(1))
        pos = m.end()
        while pos < len(marker) and marker[pos].isspace():
            pos += 1
    i = 0

    def value(t):
        if t[0] in "'\"":
            return t[1:-1]
        if t == "extra":
            return extra or ""
        return env.get(t, "")

    def compare():
        nonlocal i
        if toks[i] == "(":
            i += 1
            r = disj()
            i += 1
            return r
        left, op, right = toks[i], toks[i + 1], toks[i + 2]
        i += 3
        lv, rv = value(left), value(right)
        if left == "extra" or right == "extra":
            lv, rv = norm(lv), norm(rv)
        if op in ("in", "not in"):
            r = lv in rv
            return r if op == "in" else not r
        version_like = any(n in ("python_version", "python_full_version", "implementation_version")
                           for n in (left, right))
        a, b = (_vkey(lv), _vkey(rv)) if version_like else (lv, rv)
        if op == "~=":
            op = ">="
        return {"==": a == b, "===": lv == rv, "!=": a != b, "<": a < b, "<=": a <= b, ">": a > b,
                ">=": a >= b}[op]

    def conj():
        nonlocal i
        r = compare()
        while i < len(toks) and toks[i] == "and":
            i += 1
            r = compare() and r
        return r

    def disj():
        nonlocal i
        r = conj()
        while i < len(toks) and toks[i] == "or":
            i += 1
            r = conj() or r
        return r

    return disj()


# ------------------------------------------------------------------------------------------------ wheels
WHEEL_NAME = re.compile(r"^(?P<dist>[^-]+)-(?P<ver>[^-]+)(?:-(?P<build>\d[^-]*))?-(?P<py>[^-]+)-(?P<abi>[^-]+)-"
                        r"(?P<plat>[^-]+)\.whl$")


def wheel_fits(filename):
    m = WHEEL_NAME.match(filename)
    if not m:
        return False, "not a wheel name"
    pys, abis, plats = (set(m.group(k).split(".")) for k in ("py", "abi", "plat"))
    if not plats & {"win_amd64", "any"}:
        return False, "not for Windows 64-bit"
    if f"cp{PY_TAG}" in pys and abis & {f"cp{PY_TAG}", "abi3", "none"}:
        return True, ""
    minor = int(PY_TAG[1:])
    if "abi3" in abis and any(re.fullmatch(r"cp3(\d+)", p) and int(p[3:]) <= minor for p in pys):
        return True, ""
    if abis == {"none"} and (pys & {"py3", f"py3{PY_TAG[1:]}"}):
        return True, ""
    return False, f"not for this Python (tags {m.group('py')}-{m.group('abi')})"


def read_metadata(text):
    meta = {"requires": [], "classifiers": []}
    for line in text.split("\n\n", 1)[0].splitlines():
        if ": " not in line:
            continue
        k, v = line.split(": ", 1)
        if k == "Requires-Dist":
            meta["requires"].append(v.strip())
        elif k == "Classifier":
            meta["classifiers"].append(v.strip())
        elif k in ("Name", "Version", "License", "License-Expression"):
            meta.setdefault(k, v.strip())
        elif k == "License-File":
            meta.setdefault("License-File", []).append(v.strip())
    return meta


def check_wheel(path):
    """Opens a wheel, checks every file against its RECORD and returns what's needed to install it."""
    name = os.path.basename(path)
    with zipfile.ZipFile(path) as z:
        members = [i for i in z.infolist() if not i.is_dir()]
        for i in members:
            if not safe_member(i.filename):
                raise BuildError(f"{name}: the path {i.filename!r} leaves the package's folder")
        infos = [i.filename for i in members if re.match(r"^[^/]+\.dist-info/RECORD$", i.filename)]
        if len(infos) != 1:
            raise BuildError(f"{name}: no single .dist-info/RECORD")
        distinfo = infos[0].split("/")[0]
        record = {}
        for row in csv.reader(io.StringIO(z.read(infos[0]).decode("utf-8"))):
            if row:
                record[row[0]] = row[1] if len(row) > 1 else ""
        for i in members:
            fn = i.filename
            if fn == infos[0] or fn.endswith((".dist-info/RECORD.jws", ".dist-info/RECORD.p7s")):
                continue
            want = record.get(fn)
            if not want or not want.startswith("sha256="):
                raise BuildError(f"{name}: {fn} isn't in its RECORD with a SHA-256")
            got = base64.urlsafe_b64encode(hashlib.sha256(z.read(fn)).digest()).rstrip(b"=").decode()
            if got != want[len("sha256="):]:
                raise BuildError(f"{name}: {fn} doesn't match its RECORD hash")
        meta = read_metadata(z.read(distinfo + "/METADATA").decode("utf-8", "replace"))
    return {"file": name, "path": path, "distinfo": distinfo, "meta": meta,
            "dist": norm(meta.get("Name") or WHEEL_NAME.match(name).group("dist")),
            "version": meta.get("Version", "")}


def install_wheel(w, site):
    """Puts a checked wheel's files in site-packages, as pip would for a plain install. Returns skipped paths."""
    skipped = []
    data = re.sub(r"\.dist-info$", ".data", w["distinfo"])
    with zipfile.ZipFile(w["path"]) as z:
        for i in z.infolist():
            if i.is_dir():
                continue
            fn = i.filename
            if fn.startswith(data + "/"):
                rest = fn[len(data) + 1:]
                kind, _, sub = rest.partition("/")
                if kind not in ("purelib", "platlib"):
                    skipped.append(fn)
                    continue
                fn = sub
            dest = os.path.join(site, *fn.split("/"))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            if os.path.exists(dest):
                raise BuildError(f"{w['file']}: {fn} is also in another package")
            with z.open(i) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
    with open(os.path.join(site, w["distinfo"], "INSTALLER"), "w", encoding="utf-8") as f:
        f.write("build_release\n")
    return skipped


# Packages whose wheel metadata names no license, checked by hand; their text is in LICENSES/packages/<name>.
BY_HAND_LICENSES = {"vosk": "Apache-2.0"}


def license_of(meta, dist=None):
    expr = meta.get("License-Expression") or ""
    lic = meta.get("License") or ""
    if lic.strip().upper() in ("UNKNOWN", "NONE"):  # setuptools' placeholder, not a license
        lic = ""
    if len(lic) > 120 or "\n" in lic:            # some packages paste the whole text here
        lic = lic.splitlines()[0][:120] + " (full text in the package)"
    cls = [c.split(" :: ")[-1] for c in meta["classifiers"] if c.startswith("License ::")]
    return expr or lic or "; ".join(cls) or BY_HAND_LICENSES.get(dist or "", "")


def check_closure(wheels, roots):
    """Every package the app needs on Windows, directly or through another package, has a wheel."""
    by = {w["dist"]: w for w in wheels}
    need, seen, missing = [(r, []) for r in roots], set(), []
    while need:
        req, extras = need.pop()
        dist, req_extras, marker = parse_req(req)
        if not any(marker_true(marker, e) for e in (extras or [None])):
            continue
        key = (dist, tuple(sorted(req_extras)))
        if key in seen:
            continue
        seen.add(key)
        w = by.get(dist)
        if not w:
            missing.append(dist)
            continue
        for sub in w["meta"]["requires"]:
            _, _, m2 = parse_req(sub)
            for e in [None] + req_extras:
                if marker_true(m2, e):
                    need.append((sub, [e] if e else []))
                    break
    return sorted(set(missing)), {d for d, _ in seen}


# ------------------------------------------------------------------------------------------------ the build
def check_python_zip(path, want_sha):
    if not re.fullmatch(r"[0-9a-f]{64}", want_sha or ""):
        raise BuildError("--python-sha256 must be the 64-character SHA-256 of the Python zip")
    got = sha256_file(path)
    if got != want_sha:
        raise BuildError(f"the Python zip's SHA-256 is {got}, not the one given; not using it")
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        for n in names:
            if not safe_member(n):
                raise BuildError(f"the Python zip has an unsafe path {n!r}")
    need = {"python.exe", f"python3{PY_TAG[1:]}.dll", f"python3{PY_TAG[1:]}.zip", f"python3{PY_TAG[1:]}._pth",
            "LICENSE.txt"}
    if not need <= names:
        raise BuildError("this isn't Python's Windows embeddable package for 3." + PY_TAG[1:] +
                         f" (missing {sorted(need - names)})")
    return names


def pth_text():
    return "\r\n".join([f"python3{PY_TAG[1:]}.zip", ".", "Lib\\site-packages", "..\\..", "import site", ""])


def app_version(app):
    """VERSION from the app's release.py (read as text: the app is never imported here)."""
    path = os.path.join(app, APP_MODULE, "release.py")
    with open(path, encoding="utf-8") as f:
        m = re.search(r'^VERSION = "(\d+(?:\.\d+){1,3})"$', f.read(), re.M)
    if not m:
        raise BuildError(f"no VERSION in {path}")
    return m.group(1)


def read_site(path):
    """--site: {"url": "https://...", "key": "..."} for the site's backend (the public page's AMPLIFY_BACKEND_URL and
    its publishable key, which can only add rows). Kept outside the repository; copied in as basil/site.json."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            got = json.load(f)
    except (OSError, ValueError) as e:
        raise BuildError(f"--site {path}: {e}") from e
    url = str(got.get("url") or "").strip().rstrip("/") if isinstance(got, dict) else ""
    key = str(got.get("key") or "").strip() if isinstance(got, dict) else ""
    if not url.startswith("https://") or not key or "?" in url or "#" in url:
        raise BuildError("--site needs {\"url\": \"https://...\", \"key\": \"...\"}")
    if KEY_PATTERN.search(key.encode()) or key.startswith(("sb_secret_", "service_role")):
        raise BuildError("--site holds a secret key; use the publishable one the web page uses")
    return {"url": url, "key": key}


def stage_app(app, root):
    if not os.path.isfile(os.path.join(app, DASHBOARD_DIR, "dist", "index.html")):
        raise BuildError("the dashboard isn't built (no dist/index.html); build it once on the release machine first")
    if not os.path.isdir(os.path.join(app, APP_MODULE)):
        raise BuildError("the app folder doesn't have the app's code")
    copied = []
    for d in APP_DIRS:
        src = os.path.join(app, *d.split("/"))
        if not os.path.isdir(src):
            continue
        for dp, dn, fn in os.walk(src):
            dn[:] = sorted(x for x in dn if x not in SKIP_PARTS)
            for f in sorted(fn):
                if f in SKIP_NAMES or f.endswith((".pyc", ".pyo")):
                    continue
                rel = os.path.relpath(os.path.join(dp, f), app).replace(os.sep, "/")
                if rel in SKIP_FILES:
                    continue
                copied.append(rel)
    copied += [f for f in APP_FILES if os.path.isfile(os.path.join(app, f))]
    for rel in copied:
        src = os.path.join(app, *rel.split("/"))
        if os.path.islink(src):
            raise BuildError(f"{rel} is a link; not following it")
        with open(src, "rb") as f:
            if KEY_PATTERN.search(f.read()):
                raise BuildError(f"{rel} has something that looks like a Claude API key; not shipping it")
        dest = os.path.join(root, *rel.split("/"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copyfile(src, dest)
    return copied


def dashboard_licenses(app, out, extra_dir=None):
    """The dashboard's built code carries its runtime packages (for example React). Their license texts come from
    node_modules on the release machine, or from --dashboard-licenses."""
    dash = os.path.join(app, DASHBOARD_DIR)
    with open(os.path.join(dash, "package.json"), encoding="utf-8") as f:
        deps = list(json.load(f).get("dependencies", {}))
    found, todo, seen = [], list(deps), set()
    while todo:
        pkg = todo.pop()
        if pkg in seen:
            continue
        seen.add(pkg)
        bases = [os.path.join(dash, "node_modules", pkg)] + ([os.path.join(extra_dir, pkg)] if extra_dir else [])
        base = next((b for b in bases if os.path.isdir(b)), None)
        if not base:
            raise BuildError(f"no license text for the dashboard package {pkg}: run npm ci in the dashboard folder on "
                             "the release machine, or pass --dashboard-licenses")
        texts = [f for f in sorted(os.listdir(base)) if LICENSE_FILE.match(f)]
        if not texts:
            raise BuildError(f"the dashboard package {pkg} has no license file")
        lic, ver = "", ""
        pj = os.path.join(base, "package.json")
        if os.path.isfile(pj):
            with open(pj, encoding="utf-8") as f:
                j = json.load(f)
            lic, ver = str(j.get("license", "")), str(j.get("version", ""))
            todo += list(j.get("dependencies", {}))
        dest = os.path.join(out, "dashboard", pkg.replace("/", "__"))
        os.makedirs(dest, exist_ok=True)
        for t in texts:
            shutil.copyfile(os.path.join(base, t), os.path.join(dest, t))
        found.append({"name": pkg, "version": ver, "license": lic})
    return sorted(found, key=lambda x: x["name"])


def deepest_path(root, folder):
    """The longest path a file has inside the zip (folder\\...), with its length, as Windows will count it."""
    best = (0, "")
    for dp, dn, fn in os.walk(root):
        for f in fn:
            rel = folder + "\\" + os.path.relpath(os.path.join(dp, f), root).replace(os.sep, "\\")
            if len(rel) > best[0]:
                best = (len(rel), rel)
    return best


def write_zip(root, out, folder):
    files = []
    for dp, dn, fn in os.walk(root):
        dn.sort()
        for f in sorted(fn):
            files.append(os.path.relpath(os.path.join(dp, f), root).replace(os.sep, "/"))
    files.sort()
    with zipfile.ZipFile(out, "x", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for rel in files:
            info = zipfile.ZipInfo(folder + "/" + rel, FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            with open(os.path.join(root, *rel.split("/")), "rb") as f:
                z.writestr(info, f.read(), compresslevel=9)
    return len(files)


# ------------------------------------------------------------------- what a clean Windows PC needs from the zip
# Each entry: the path in the zip ({app} is the installer's $AppName), and what needs it. A build without one of them
# fails before the zip is written, so a missing file shows on the release machine and not on a user's PC.
REQUIRED_IN_ZIP = [
    ("Install {app}.cmd", "what the user double-clicks; it runs installer\\install.ps1"),
    ("installer/install.ps1", "Install {app}.cmd runs it"),
    ("installer/common.ps1", "install.ps1, launch.ps1, run-bundled.ps1 and uninstall.ps1 load it"),
    ("installer/launch.ps1", "the Start menu shortcut runs it; it also installs updates"),
    ("installer/run-bundled.ps1", "launch.ps1 starts the app with it when runtime\\python is there"),
    ("installer/run-server.ps1", "launch.ps1 starts the app with it otherwise"),
    ("installer/uninstall.ps1", "Uninstall {app}.cmd runs it"),
    ("installer/END-USER-TERMS.txt", "install.ps1 shows it and waits for agreement before the first change"),
    ("installer/Start {app}.cmd", "install.ps1 points the user to it when the shortcut doesn't work"),
    ("installer/Uninstall {app}.cmd", "how the user removes the app"),
    ("start.ps1", "install.ps1 and uninstall.ps1 refuse a folder without it"),
    ("pyproject.toml", "install.ps1 and uninstall.ps1 refuse a folder without it"),
    (".env.example", "the first start copies it to .env (run-bundled.ps1, common.ps1)"),
    ("SECURITY.md", "an update replaces it (common.ps1 Get-UpdateItems)"),
    ("config/ollama/tactwell-fast.Modelfile", "install.ps1 makes the fast local model from it"),
    (APP_MODULE + "/__init__.py", "the app itself"),
    (APP_MODULE + "/__main__.py", "python -m " + APP_MODULE + " starts the app"),
    (APP_MODULE + "/release.py", "the version the installer and updater read (common.ps1)"),
    (DASHBOARD_DIR + "/dist/index.html", "the app's screen"),
    ("runtime/python/python.exe", "run-bundled.ps1 starts the app with it"),
    ("runtime/python/python3" + PY_TAG[1:] + "._pth", "lets that Python find the app and its packages"),
    ("runtime/python/Lib/site-packages", "the app's packages"),
    ("licenses/THIRD-PARTY.md", "the license table for what the zip ships"),
    (MANIFEST, "the installer checks every shipped file against it before the first start"),
    ("BUILD-INFO.json", "what was built, for an update and for support"),
]
# With the natural voice (every zip unless --no-voice): its step runs python -m basil voice-download, which needs
# onnxruntime, and onnxruntime needs Microsoft's C++ runtime next to python.exe on a PC without the Redistributable.
REQUIRED_FOR_VOICE = [
    ("runtime/python/Lib/site-packages/onnxruntime/__init__.py", "the natural voice step runs on onnxruntime"),
    ("runtime/python/msvcp140.dll", "onnxruntime can't load without it on a clean PC"),
    ("runtime/python/msvcp140_1.dll", "onnxruntime can't load without it on a clean PC"),
]
# Shipped only with the package they come from (the package itself is checked by check_closure).
REQUIRED_WITH_PACKAGE = {
    "certifi": ("runtime/python/Lib/site-packages/certifi/cacert.pem",
                "install.ps1 points Python at it, so downloads work before Windows' own list is filled in"),
}
# Files the app's code names that stay out on purpose, with why. Anything else it names that is in the source but not
# in the zip fails the build.
NOT_SHIPPED_ON_PURPOSE = {
    DASHBOARD_DIR + "/package-lock.json": "the owner's npm advisory check; it is skipped quietly without it",
    "BACKLOG.md": "the owner's own work notes",
    "CHANGELOG_AUTO.md": "the owner's own work notes",
    "mobile": "the phone apps' source: no phone app is in this zip. The code's \"mobile\" is a phone number's label",
}


def app_name(root):
    """$AppName as installer/common.ps1 has it, or None when that file isn't there (reported as missing)."""
    path = os.path.join(root, "installer", "common.ps1")
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8-sig") as f:
        m = re.search(r"^\$AppName = '([^']+)'", f.read(), re.M)
    return m.group(1) if m else None


def _named_paths(tree, tops):
    """Paths in the app's folder that one Python file names in a string, or as a / chain of strings."""
    found = set()

    def add(text):
        parts = text.replace("\\", "/").strip("/").split("/")
        if parts and parts[0] in tops and all(p and p not in (".", "..") for p in parts) and " " not in text:
            found.add("/".join(parts))

    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value) < 200:
            add(node.value)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            seq = []
            stack = [node]
            while stack:  # left to right
                n = stack.pop()
                if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div):
                    stack += [n.right, n.left]
                else:
                    seq.append(n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else None)
            run = []
            for x in seq + [None]:
                if x is None:
                    if run:
                        add("/".join(run))
                    run = []
                else:
                    run.append(x)
    return found


def check_complete(root, app, packages=(), voice=False):
    """Fails the build (BuildError, one line per item) when the staged folder lacks a file a clean Windows PC needs:
    the REQUIRED_IN_ZIP list, a file of the app's code that the source has, or a file in the source that the code
    names but the zip leaves out; with voice, REQUIRED_FOR_VOICE too. Returns how many items it checked."""
    name = app_name(root)
    lost = []
    want = list(REQUIRED_IN_ZIP) + (REQUIRED_FOR_VOICE if voice else []) + [REQUIRED_WITH_PACKAGE[p] for p in sorted(set(packages)) if p in REQUIRED_WITH_PACKAGE]
    for rel, why in want:
        if "{app}" in rel:
            if not name:
                continue  # installer/common.ps1 is missing, which is reported below
            rel = rel.replace("{app}", name)
        if not os.path.exists(os.path.join(root, *rel.split("/"))):
            lost.append(f"{rel} ({why.replace('{app}', name or '')})")
    checked = len(want)
    src = os.path.join(app, APP_MODULE)
    tops = set(os.listdir(app))
    for dp, dn, fn in os.walk(src):
        dn[:] = sorted(x for x in dn if x not in SKIP_PARTS)
        for f in sorted(fn):
            rel = os.path.relpath(os.path.join(dp, f), app).replace(os.sep, "/")
            if f in SKIP_NAMES or f.endswith((".pyc", ".pyo")) or rel in SKIP_FILES:
                continue
            checked += 1
            if not os.path.isfile(os.path.join(root, *rel.split("/"))):
                lost.append(f"{rel} (part of the app's code)")
            if not f.endswith(".py"):
                continue
            with open(os.path.join(dp, f), encoding="utf-8") as fh:
                try:
                    tree = ast.parse(fh.read())
                except SyntaxError:
                    lost.append(f"{rel} (part of the app's code, and Python can't read it)")
                    continue
            for named in sorted(_named_paths(tree, tops)):
                if named in NOT_SHIPPED_ON_PURPOSE or named.split("/")[0] in ("tests", ".git"):
                    continue
                checked += 1
                if (os.path.exists(os.path.join(app, *named.split("/")))
                        and not os.path.exists(os.path.join(root, *named.split("/")))):
                    lost.append(f"{named} (named in {rel}, and the source has it)")
    if not name and os.path.isfile(os.path.join(root, "installer", "common.ps1")):
        lost.append("installer/common.ps1 has no $AppName line, so the installer's own file names can't be checked")
    if lost:
        raise BuildError("the zip would be missing what a new PC needs:\n  " + "\n  ".join(sorted(set(lost))))
    return checked


VC_RUNTIME = ("msvcp140.dll", "msvcp140_1.dll")  # onnxruntime needs these; Python's zip has only vcruntime140*.dll


def installer_files(app):
    """(source, path in the zip) for the installer the app folder carries: its one Install <name>.cmd and the files
    at the top of installer\\ (not installer\\mac, which is the Mac's own)."""
    cmds = sorted(f for f in os.listdir(app) if f.startswith("Install ") and f.endswith(".cmd"))
    if len(cmds) != 1:
        raise BuildError(f"the app folder needs one Install <name>.cmd at its top, not {cmds or 'none'}")
    inst = os.path.join(app, "installer")
    if not os.path.isdir(inst):
        raise BuildError("the app folder has no installer\\ folder")
    out = [(os.path.join(app, cmds[0]), cmds[0])]
    for f in sorted(os.listdir(inst)):
        if os.path.isfile(os.path.join(inst, f)) and f not in SKIP_NAMES:
            out.append((os.path.join(inst, f), "installer/" + f))
    return out


def build(app, python_zip, python_sha256, wheels_dir, installer, out, folder=None, allow_license=(),
          dashboard_extra=None, report=print, stt=None, vc_runtime=None, site_file=None, mic=None, voice=True):
    if os.path.exists(out):
        raise BuildError(f"{out} exists; not overwriting")
    allow = {norm(a) for a in allow_license}
    check_python_zip(python_zip, python_sha256)
    site_conf = read_site(site_file) if site_file else None
    stt_info = stt_model(stt) if stt else None
    mic_info = stt_model(mic, "the hands-free mic models", "--mic-models") if mic else None
    if mic and not stt:
        raise BuildError("--mic-models runs on the speech model's onnxruntime: pass --stt-model too")
    if mic and (lost := [n for n in MIC_FILES if n not in mic_info["sha256"]]):
        raise BuildError(f"--mic-models needs {', '.join(lost)} (the names the app looks for)")
    onnx = bool(stt or voice)
    if onnx and not (vc_runtime and all(os.path.isfile(os.path.join(vc_runtime, n)) for n in VC_RUNTIME)):
        # a PC without the Visual C++ Redistributable (Windows Sandbox, a new install) can't load onnxruntime
        raise BuildError(f"the {'speech model' if stt else 'natural voice'} runs on onnxruntime, which needs "
                         f"{' and '.join(VC_RUNTIME)}: pass --vc-runtime with a folder holding Microsoft's signed copies"
                         + ("" if stt else " (or --no-voice for a zip without it)"))
    if onnx:
        check_vc_runtime_source(vc_runtime)

    files = sorted(os.listdir(wheels_dir))
    sdists = [f for f in files if f.endswith((".tar.gz", ".zip", ".tar.bz2"))]
    if sdists:
        raise BuildError(f"source packages need building, which this release avoids: {sdists[:3]}. Download with "
                         "--only-binary=:all:")
    wheels = []
    for f in files:
        if not f.endswith(".whl"):
            continue
        ok, why = wheel_fits(f)
        if not ok:
            raise BuildError(f"{f}: {why}")
        wheels.append(check_wheel(os.path.join(wheels_dir, f)))
    dists = [w["dist"] for w in wheels]
    dupes = sorted({d for d in dists if dists.count(d) > 1})
    if dupes:
        raise BuildError(f"more than one version of {dupes}")
    roots = core_requirements(app, [e for e, on in ((STT_EXTRA, stt), (MIC_EXTRA, mic), (VOICE_EXTRA, voice)) if on])
    missing, needed = check_closure(wheels, roots)
    if missing:
        raise BuildError(f"no wheel for {missing}, which the app needs on Windows")
    unused = sorted(set(dists) - needed)

    lic_rows = []
    for w in wheels:
        lic = license_of(w["meta"], w["dist"])
        if not lic and w["dist"] not in allow:
            raise BuildError(f"{w['file']} has no license information; check it by hand and pass --allow-license "
                             f"{w['dist']} if it's fine to ship")
        if COPYLEFT.search(lic) and w["dist"] not in allow:
            raise BuildError(f"{w['file']} is under {lic}; review it and pass --allow-license {w['dist']} to ship it")
        lic_rows.append({"name": w["dist"], "version": w["version"], "license": lic or "(allowed by hand)"})

    with tempfile.TemporaryDirectory() as tmp:
        root = os.path.join(tmp, "r")
        os.makedirs(root)
        app_files = stage_app(app, root)
        if site_conf:  # in the app's folder, so the manifest covers it and an update brings it along
            with open(os.path.join(root, APP_MODULE, "site.json"), "w", encoding="utf-8", newline="\n") as f:
                json.dump(site_conf, f)
                f.write("\n")
            app_files.append(f"{APP_MODULE}/site.json")
        if installer is None:
            pairs = installer_files(app)
        else:
            if not os.path.isdir(os.path.join(installer, "installer")):
                raise BuildError("--installer must be a folder written by render.py (with installer\\ inside)")
            if any(os.path.exists(os.path.join(installer, n)) for n in (APP_MODULE, ".git", ".env", "tests")):
                # a whole app folder would ship its tests, its .git and its .env with no key check
                raise BuildError("--installer names a whole app folder; leave --installer out to use the app's own")
            pairs = []
            for dp, dn, fn in os.walk(installer):
                for f in fn:
                    pairs.append((os.path.join(dp, f), os.path.relpath(os.path.join(dp, f), installer)))
        for src, rel in pairs:
            dest = os.path.join(root, *rel.replace(os.sep, "/").split("/"))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copyfile(src, dest)

        rt = os.path.join(root, "runtime", "python")
        os.makedirs(rt)
        with zipfile.ZipFile(python_zip) as z:
            z.extractall(rt)
        with open(os.path.join(rt, f"python3{PY_TAG[1:]}._pth"), "w", encoding="ascii", newline="") as f:
            f.write(pth_text())
        site = os.path.join(rt, "Lib", "site-packages")
        os.makedirs(site)
        skipped = []
        for w in wheels:
            skipped += install_wheel(w, site)
        if stt:  # next to the Python: an update replaces runtime\ whole, and the manifest lists it
            shutil.copytree(stt, os.path.join(root, "runtime", "stt", os.path.basename(os.path.normpath(stt))))
        if onnx:
            for n in VC_RUNTIME:  # next to python.exe, where Windows looks first for an extension's DLLs
                if os.path.exists(os.path.join(rt, n)):
                    raise BuildError(f"the Python zip already has {n}; drop --vc-runtime")
                shutil.copyfile(os.path.join(vc_runtime, n), os.path.join(rt, n))
        if mic:  # runtime/mic/<file>: basil/config.py finds them there (mic_default)
            shutil.copytree(mic, os.path.join(root, "runtime", "mic"))

        lic_dir = os.path.join(root, "licenses")
        os.makedirs(os.path.join(lic_dir, "python"))
        shutil.copyfile(os.path.join(rt, "LICENSE.txt"), os.path.join(lic_dir, "python", "LICENSE.txt"))
        no_text = []
        for w in wheels:
            d = os.path.join(site, w["distinfo"])
            dest = os.path.join(lic_dir, "packages", w["dist"])
            # some keep the texts in the package's own folder instead (onnxruntime: LICENSE, ThirdPartyNotices.txt)
            with zipfile.ZipFile(w["path"]) as z:
                tops = [n.split("/") for n in z.namelist() if n.count("/") == 1 and not n.split("/")[0].endswith(
                    (".dist-info", ".data")) and re.match(LICENSE_FILE.pattern + "|ThirdPartyNotices", n.split("/")[1],
                                                         re.I)]
            # and a package that ships none gets its text by hand, in the app's LICENSES/packages/<name>
            by_hand = os.path.join(app, "LICENSES", "packages", w["dist"])
            if not tops and not os.path.isdir(by_hand) and not any(
                    LICENSE_FILE.match(f) or os.path.basename(dp) == "licenses" for dp, _, fn in os.walk(d) for f in fn):
                no_text.append(w["dist"])
            for dp, dn, fn in os.walk(d):
                for f in fn:
                    rel = os.path.relpath(os.path.join(dp, f), d)
                    if LICENSE_FILE.match(f) or rel.split(os.sep)[0] == "licenses":
                        os.makedirs(os.path.dirname(os.path.join(dest, rel)), exist_ok=True)
                        shutil.copyfile(os.path.join(dp, f), os.path.join(dest, rel))
            for top, f in tops:
                os.makedirs(dest, exist_ok=True)
                shutil.copyfile(os.path.join(site, top, f), os.path.join(dest, f))
            if os.path.isdir(by_hand):
                shutil.copytree(by_hand, dest, dirs_exist_ok=True)
        dash = dashboard_licenses(app, lic_dir, dashboard_extra)
        with open(os.path.join(lic_dir, "THIRD-PARTY.md"), "w", encoding="utf-8", newline="\n") as f:
            f.write("# What this release ships, and under which licenses\n\n")
            f.write("Python 3." + PY_TAG[1:] + " (Windows embeddable package): PSF License; its LICENSE.txt, in "
                    "python/, also lists the parts it includes.\n\n| Python package | Version | License |\n"
                    "| --- | --- | --- |\n")
            for r in sorted(lic_rows, key=lambda r: r["name"]):
                f.write(f"| {r['name']} | {r['version']} | {r['license']} |\n")
            f.write("\n| Dashboard package | Version | License |\n| --- | --- | --- |\n")
            for r in dash:
                f.write(f"| {r['name']} | {r['version']} | {r['license']} |\n")
            if stt_info:
                f.write("\n| Speech model (`runtime/stt`) | Revision | License |\n| --- | --- | --- |\n"
                        f"| {stt_info['name']} ({stt_info['source']}) | {stt_info['revision'][:12]} | "
                        f"{stt_info['license']} |\n")
                f.write(f"\nMicrosoft Visual C++ runtime ({', '.join(VC_RUNTIME)}, in runtime/python, for "
                        "onnxruntime): Microsoft Distributable Code, like the vcruntime140 files Python ships.\n")
            if mic_info:
                f.write("\n| Hands-free mic models (`runtime/mic`) | Revision | License |\n| --- | --- | --- |\n"
                        f"| {mic_info['name']} ({mic_info['source']}) | {mic_info['revision'][:12]} | "
                        f"{mic_info['license']} |\n")
            f.write("\nThe license texts each package ships are in packages/ and dashboard/"
                    + (", the speech model's next to it in runtime/stt" if stt_info else "")
                    + (", the mic models' in runtime/mic" if mic_info else "") + ".\n")
            if no_text:
                f.write("\nThese packages ship no license text of their own; add it by hand before release: "
                        + ", ".join(sorted(no_text)) + "\n")

        lines = []
        for dp, dn, fn in os.walk(root):
            dn.sort()
            for fname in sorted(fn):
                rel = os.path.relpath(os.path.join(dp, fname), root).replace(os.sep, "/")
                if rel.startswith(MANIFEST_PREFIXES):
                    lines.append(f"{sha256_file(os.path.join(dp, fname))}  {rel}")
        with open(os.path.join(root, MANIFEST), "w", encoding="ascii", newline="\n") as f:
            f.write("\n".join(sorted(lines, key=lambda s: s[66:])) + "\n")

        info = {"version": app_version(app), "python": "3." + PY_TAG[1:] + " embeddable", "python_zip_sha256": python_sha256,
                "packages": sorted(lic_rows, key=lambda r: r["name"]), "dashboard_packages": dash,
                "not_installed_from_wheels": skipped, "wheels_not_needed": unused,
                "no_license_text": sorted(no_text), "app_files": len(app_files), "stt_model": stt_info,
                "mic_models": mic_info,
                "vc_runtime": {n: sha256_file(os.path.join(rt, n)) for n in VC_RUNTIME} if onnx else {}}
        with open(os.path.join(root, "BUILD-INFO.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(info, f, indent=1, sort_keys=True)

        unpacked = sum(os.path.getsize(os.path.join(dp, f)) for dp, _, fn in os.walk(root) for f in fn)
        sizes = {}
        for w in wheels:
            sizes[w["dist"]] = os.path.getsize(w["path"])
        checked = check_complete(root, app, [w["dist"] for w in wheels], voice=voice)
        deep_len, deep_rel = deepest_path(root, folder or "release")
        count = write_zip(root, out, folder or "release")

    size = os.path.getsize(out)
    report("site: " + (f"{site_conf['url']} (in-app feedback and the daily install count)" if site_conf else
                       "none, so this zip sends no install count and its feedback box points at GitHub issues"))
    report(f"wrote {out}: {size:,} bytes ({size / 1e6:.1f} MB), {count} files, {unpacked / 1e6:.1f} MB unpacked")
    report(f"  complete: {checked} needed files and folders checked, none missing")
    report(f"  Python zip {os.path.getsize(python_zip) / 1e6:.1f} MB; {len(wheels)} packages; "
           f"{len(app_files)} app files; {len(lines)} files in the manifest")
    for d, s in sorted(sizes.items(), key=lambda x: -x[1])[:8]:
        report(f"  largest wheels: {d} {s / 1e6:.1f} MB")
    report(f"  deepest path: {deep_len} characters ({deep_rel}), so the folder it's extracted in can be up to "
           f"{MAX_PATH - deep_len - 1} characters")
    if deep_len > PATH_BUDGET:
        report(f"  CHECK: the deepest path is over {PATH_BUDGET} characters; a deep Desktop or OneDrive folder can't hold it")
    if unused:
        report(f"  wheels in the folder the app doesn't need on Windows (shipped anyway): {unused}")
    if no_text:
        report(f"  CHECK: no license text inside {sorted(no_text)}; add it by hand before release")
    if skipped:
        report(f"  files from wheels not installed (scripts, headers, data): {len(skipped)}")
    return {"size": size, "files": count, "unpacked": unpacked, "packages": len(wheels), "unused": unused,
            "skipped": skipped, "no_license_text": sorted(no_text), "sha256": sha256_file(out),
            "deepest_path": deep_len}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build the one-zip release. Downloads nothing.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("requirements")
    r.add_argument("app")
    r.add_argument("--extra", action="append", default=[], help="add a pyproject extra's packages (stt, mic, voice-natural)")
    b = sub.add_parser("build")
    b.add_argument("--app", required=True)
    b.add_argument("--python-zip", required=True)
    b.add_argument("--python-sha256", required=True)
    b.add_argument("--wheels", required=True)
    b.add_argument("--installer", help="a rendered installer folder; without it, the app folder's own installer")
    b.add_argument("--out", required=True)
    b.add_argument("--folder")
    b.add_argument("--allow-license", action="append", default=[])
    b.add_argument("--dashboard-licenses")
    b.add_argument("--stt-model", help="a speech model folder (with MODEL.json and LICENSE) to ship in runtime\\stt")
    b.add_argument("--site", help="a JSON file {url, key}: the site backend for in-app feedback and the install count")
    b.add_argument("--mic-models", help="with --stt-model: a folder with silero_vad.onnx, smart-turn-v3.2-cpu.onnx, "
                   "MODEL.json and LICENSE, shipped in runtime\\mic with the mic packages (sounddevice, vosk)")
    b.add_argument("--vc-runtime", help="a folder with Microsoft's msvcp140.dll and msvcp140_1.dll (onnxruntime needs them)")
    b.add_argument("--no-voice", action="store_true", help="a zip without the natural voice's onnxruntime")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "requirements":
            for req in core_requirements(a.app, a.extra):
                print(req)
            return 0
        build(a.app, a.python_zip, a.python_sha256.lower(), a.wheels, a.installer, a.out, a.folder,
              a.allow_license, a.dashboard_licenses, stt=a.stt_model, vc_runtime=a.vc_runtime, site_file=a.site,
              mic=a.mic_models, voice=not a.no_voice)
        return 0
    except (BuildError, OSError, zipfile.BadZipFile, KeyError) as e:
        print(f"not built: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
