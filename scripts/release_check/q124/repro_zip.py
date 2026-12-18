"""Build a release zip that comes out byte for byte the same from the same files, and compare two zips.

    python repro_zip.py build <folder> <out.zip> [--prefix NAME] [--with-tests] [--exclude PATTERN]... [--store]
                              [--epoch 2026-01-01]
    python repro_zip.py verify <zip>
    python repro_zip.py compare <a.zip> <b.zip>

build: files in name order, one fixed date, fixed permissions, no folder entries, and a MANIFEST.json inside
(each file's path, size and SHA-256). It leaves out caches, editor and system files, and tests/ folders unless
--with-tests (test fixtures look like secrets to the release check). It refuses links, names Windows can't
hold or that differ only in case, and an existing out.zip. Next to the zip it writes out.zip.sha256. Then it
runs the release zip check (package 140) and exits 1 if anything must come out.
Same Python and zlib give the same bytes; --store (no compression) gives the same bytes on any machine.

verify: the MANIFEST and the .sha256 file match the zip. compare: what was added, removed or changed between two
zips, by content, and whether their bytes are identical. Exit 0 same, 1 different or failing, 2 can't read.
"""
import argparse
import fnmatch
import hashlib
import io
import json
import os
import re
import stat
import sys
import unicodedata
import zipfile
from datetime import date

import zip_check as ZC

TOOL = "repro_zip 1"
MANIFEST = "MANIFEST.json"
SKIP_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".git", ".hg", ".svn", ".idea", ".vscode",
             "node_modules", ".venv", "venv", ".tox"}
SKIP_FILES = ("*.pyc", "*.pyo", ".DS_Store", "Thumbs.db", "desktop.ini", "*~", "*.swp", "*.tmp", ".coverage")
WIN_BAD = re.compile(r'[<>:"\\|?*\x00-\x1f]|[. ]$')
WIN_RESERVED = re.compile(r"(?i)^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$")
FILE_MODE = (stat.S_IFREG | 0o644) << 16


class Refused(Exception):
    pass


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def collect(src, with_tests=False, exclude=()):
    """-> (files [(archive name, path)], left_out [names]). Raises Refused."""
    src = os.path.abspath(src)
    if not os.path.isdir(src):
        raise Refused(f"{src} is not a folder")
    files, left, lower = [], [], {}
    for dp, dn, fn in os.walk(src, followlinks=False):
        rel_dir = os.path.relpath(dp, src).replace(os.sep, "/")
        rel_dir = "" if rel_dir == "." else rel_dir + "/"
        keep = []
        for d in sorted(dn):
            p = os.path.join(dp, d)
            if os.path.islink(p):
                raise Refused(f"{rel_dir}{d} is a link; links aren't put in a release")
            if d in SKIP_DIRS or (d == "tests" and not with_tests) or \
                    any(fnmatch.fnmatch(rel_dir + d, pat) for pat in exclude):
                left.append(rel_dir + d + "/")
            else:
                keep.append(d)
        dn[:] = keep
        for f in sorted(fn):
            p = os.path.join(dp, f)
            name = unicodedata.normalize("NFC", rel_dir + f)
            if os.path.islink(p):
                raise Refused(f"{name} is a link; links aren't put in a release")
            if any(fnmatch.fnmatch(f, pat) for pat in SKIP_FILES) or any(fnmatch.fnmatch(name, pat) for pat in exclude):
                left.append(name)
                continue
            if not stat.S_ISREG(os.stat(p).st_mode):
                raise Refused(f"{name} is not a plain file")
            if name == MANIFEST:
                raise Refused(f"{MANIFEST} is written by the build; remove it from the folder")
            for part in name.split("/"):
                if WIN_BAD.search(part) or WIN_RESERVED.match(part):
                    raise Refused(f"{name}: Windows can't hold the name '{part}'")
            key = name.lower()
            if key in lower:
                raise Refused(f"{name} and {lower[key]} differ only in case; Windows would keep one")
            lower[key] = name
            files.append((name, p))
    if not files:
        raise Refused("nothing to put in the zip")
    files.sort(key=lambda x: x[0].encode("utf-8"))
    return files, sorted(left)


def _info(name, epoch, method):
    zi = zipfile.ZipInfo(name, date_time=(epoch.year, epoch.month, epoch.day, 0, 0, 0))
    zi.compress_type = method
    zi.create_system = 3
    zi.create_version = 20
    zi.extract_version = 20
    zi.external_attr = FILE_MODE
    zi.flag_bits = 0x800 if any(ord(c) > 127 for c in name) else 0    # UTF-8 names flagged as such
    return zi


def build(src, out, with_tests=False, exclude=(), store=False, epoch=date(2026, 1, 1), prefix=""):
    """-> dict with sha256, manifest, left_out. Raises Refused; never overwrites."""
    if os.path.exists(out):
        raise Refused(f"{out} already exists; pick a new name")
    if os.path.abspath(out).startswith(os.path.abspath(src) + os.sep):
        raise Refused("the zip can't be written inside the folder it packs")
    if prefix and not re.fullmatch(r"[A-Za-z0-9._-]+", prefix.strip("/")):
        raise Refused("the prefix must be a plain folder name")
    prefix = prefix.strip("/") + "/" if prefix else ""
    files, left = collect(src, with_tests, exclude)
    method = zipfile.ZIP_STORED if store else zipfile.ZIP_DEFLATED
    entries = []
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", method, compresslevel=None if store else 9) as z:
        for name, path in files:
            with open(path, "rb") as f:
                data = f.read()
            entries.append({"path": prefix + name, "size": len(data), "sha256": sha256_bytes(data)})
            z.writestr(_info(prefix + name, epoch, method), data, compresslevel=None if store else 9)
        manifest = {"tool": TOOL, "date": epoch.isoformat(), "files": entries,
                    "total_bytes": sum(e["size"] for e in entries)}
        z.writestr(_info(prefix + MANIFEST, epoch, method), json.dumps(manifest, indent=1, sort_keys=True) + "\n",
                   compresslevel=None if store else 9)
    data = buf.getvalue()
    with open(out, "xb") as f:
        f.write(data)
    sha = sha256_bytes(data)
    with open(out + ".sha256", "w", encoding="ascii", newline="\n") as f:
        f.write(f"{sha}  {os.path.basename(out)}\n")
    return {"zip": out, "sha256": sha, "files": len(entries), "left_out": left, "manifest": manifest}


def read_zip(path):
    """-> {name: (sha256, size, info)}. Raises Refused when the zip can't be read."""
    if not zipfile.is_zipfile(path):
        raise Refused(f"{path} is not a zip")
    out = {}
    try:
        with zipfile.ZipFile(path) as z:
            for i in z.infolist():
                if i.is_dir():
                    continue
                with z.open(i) as f:
                    h, n = hashlib.sha256(), 0
                    for chunk in iter(lambda: f.read(1 << 20), b""):
                        h.update(chunk)
                        n += len(chunk)
                out[i.filename] = (h.hexdigest(), n, i)
    except (zipfile.BadZipFile, RuntimeError, OSError, EOFError) as e:
        raise Refused(f"{path} can't be read ({e})")
    return out


def verify(path):
    """-> list of problems; empty means the manifest and checksum file match."""
    problems = []
    entries = read_zip(path)
    with zipfile.ZipFile(path) as z:
        mans = [n for n in z.namelist() if n == MANIFEST or n.endswith("/" + MANIFEST) and n.count("/") == 1]
        if len(mans) != 1:
            return [f"no {MANIFEST} inside" if not mans else f"more than one {MANIFEST}"]
        man_name = mans[0]
        try:
            man = json.loads(z.read(man_name).decode("utf-8"))
        except ValueError:
            return [f"{MANIFEST} isn't readable"]
    listed = {e["path"]: e for e in man.get("files", [])}
    for name, (sha, size, _) in entries.items():
        if name == man_name:
            continue
        e = listed.get(name)
        if e is None:
            problems.append(f"{name} is in the zip but not the manifest")
        elif e["sha256"] != sha or e["size"] != size:
            problems.append(f"{name} differs from the manifest")
    for name in listed:
        if name not in entries:
            problems.append(f"{name} is in the manifest but not the zip")
    side = path + ".sha256"
    if os.path.exists(side):
        with open(side, encoding="ascii") as f:
            want = f.read().split()[0].lower()
        if want != sha256_file(path):
            problems.append(f"{os.path.basename(side)} doesn't match the zip")
    else:
        problems.append(f"{os.path.basename(side)} is missing")
    return problems


def _is_manifest(n):
    return n == MANIFEST or (n.endswith("/" + MANIFEST) and n.count("/") == 1)


def compare(a, b):
    """-> dict: identical_bytes, added, removed, changed, metadata (same content, different headers)."""
    ea = {n: v for n, v in read_zip(a).items() if not _is_manifest(n)}
    eb = {n: v for n, v in read_zip(b).items() if not _is_manifest(n)}
    res = {"identical_bytes": sha256_file(a) == sha256_file(b),
           "added": sorted(set(eb) - set(ea)), "removed": sorted(set(ea) - set(eb)),
           "changed": [], "metadata": [], "order_differs": [n for n in ea if n in eb] != [n for n in eb if n in ea]}
    for n in sorted(set(ea) & set(eb)):
        (sa, za, ia), (sb, zb, ib) = ea[n], eb[n]
        if sa != sb:
            res["changed"].append({"path": n, "size_a": za, "size_b": zb})
            continue
        diffs = [k for k in ("date_time", "external_attr", "compress_type", "create_system")
                 if getattr(ia, k) != getattr(ib, k)]
        if diffs:
            res["metadata"].append({"path": n, "fields": diffs})
    res["same_content"] = not (res["added"] or res["removed"] or res["changed"])
    return res


def render_compare(res, a, b):
    out = []
    if res["identical_bytes"]:
        out.append("identical: the two zips are the same bytes")
        return "\n".join(out)
    for k, label in (("added", "only in " + os.path.basename(b)), ("removed", "only in " + os.path.basename(a))):
        for n in res[k]:
            out.append(f"  {label}: {n}")
    for c in res["changed"]:
        out.append(f"  changed: {c['path']} ({c['size_a']} -> {c['size_b']} bytes)")
    for m in res["metadata"]:
        out.append(f"  same content, different {', '.join(m['fields'])}: {m['path']}")
    if res["order_differs"]:
        out.append("  same files in a different order")
    out.append("same content, different bytes (headers or compression)" if res["same_content"]
               else f"different: {len(res['added'])} added, {len(res['removed'])} removed, "
                    f"{len(res['changed'])} changed")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="repro_zip.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("folder")
    b.add_argument("out")
    b.add_argument("--with-tests", action="store_true")
    b.add_argument("--exclude", action="append", default=[])
    b.add_argument("--prefix", default="", help="put everything under this folder name inside the zip")
    b.add_argument("--store", action="store_true", help="no compression: the same bytes on any machine")
    b.add_argument("--epoch", type=date.fromisoformat,
                   default=date.fromisoformat(os.environ.get("RELEASE_DATE", "2026-01-01")))
    v = sub.add_parser("verify")
    v.add_argument("zip")
    c = sub.add_parser("compare")
    c.add_argument("a")
    c.add_argument("b")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "build":
            r = build(a.folder, a.out, a.with_tests, a.exclude, a.store, a.epoch, a.prefix)
            print(f"{r['zip']}: {r['files']} files, sha256 {r['sha256']}")
            for n in r["left_out"]:
                print(f"  left out: {n}")
            chk = ZC.check(r["zip"])
            print(ZC.render(chk, quiet=True))
            return 1 if chk["findings"] else 0
        if a.cmd == "verify":
            problems = verify(a.zip)
            for p in problems:
                print("  " + p)
            print("verified: the manifest and checksum match" if not problems else f"{len(problems)} problem(s)")
            return 1 if problems else 0
        res = compare(a.a, a.b)
        print(render_compare(res, a.a, a.b))
        return 0 if res["identical_bytes"] else 1
    except (Refused, ZC.RS.ScanError, OSError) as e:
        print(f"refused: {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
