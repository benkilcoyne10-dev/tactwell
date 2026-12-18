"""One-command release check: one line out, "ok" or the first problem. Standard library only.

    python releasecheck.py dist/app-0.1.0.zip
    python releasecheck.py dist/app-0.1.0.zip --source build/app      # also: does it rebuild to the same bytes?

Checks, in this order (stops at the first that fails):
  1. it is a readable zip
  2. Q106 release scan: no secrets or personal data (keys, emails, phones, addresses, home paths, .env ...)
  3. Q124 manifest: MANIFEST.json matches every file, and the .sha256 file beside the zip matches the zip
  4. with --source: Q124 rebuilds the folder with the same settings and the bytes are identical

Exit code: 0 ok, 1 a problem, 2 the check couldn't run. Nothing is unpacked to disk and nothing leaves the PC.
The Q106 and Q124 tools are copied unchanged into q106/ and q124/.
"""
import argparse
import importlib.util
import json
import os
import sys
import tempfile
import zipfile
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))


def _load(name, path, extra_path=None):
    if extra_path:
        sys.path.insert(0, extra_path)
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        if extra_path:
            sys.path.remove(extra_path)
    return mod


# Q124 first: its zip_check imports its own release_scan by that plain name.
RZ = _load("repro_zip", os.path.join(HERE, "q124", "repro_zip.py"), os.path.join(HERE, "q124"))
RS106 = _load("q106_release_scan", os.path.join(HERE, "q106", "release_scan.py"))


class CantCheck(Exception):
    pass


def _settings_from_zip(path):
    """The build settings Q124 used, read back from the zip: prefix, date and compression."""
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        man = [n for n in names if n == RZ.MANIFEST or (n.endswith("/" + RZ.MANIFEST) and n.count("/") == 1)]
        if len(man) != 1:
            raise CantCheck("no single %s to read the build settings from" % RZ.MANIFEST)
        info = json.loads(z.read(man[0]).decode("utf-8"))
        store = all(i.compress_type == zipfile.ZIP_STORED for i in z.infolist())
        with_tests = any("/tests/" in "/" + n for n in names)
    prefix = man[0][:-len(RZ.MANIFEST)].rstrip("/")
    return {"prefix": prefix, "epoch": date.fromisoformat(info.get("date", "2026-01-01")), "store": store,
            "with_tests": with_tests}


def check(path, source=None, deny=None, allow=None):
    """-> (exit_code, one_line)."""
    name = os.path.basename(path)
    if not os.path.isfile(path):
        return 2, "can't check: %s not found" % name
    if not zipfile.is_zipfile(path):
        return 2, "can't check: %s is not a zip" % name
    try:
        with zipfile.ZipFile(path) as z:
            bad = z.testzip()
            nfiles = sum(1 for i in z.infolist() if not i.is_dir())
        if bad:
            return 1, "problem: %s: %s is damaged inside the zip" % (name, bad)
    except (zipfile.BadZipFile, OSError, RuntimeError, EOFError) as e:
        return 2, "can't check: %s can't be read (%s)" % (name, type(e).__name__)

    # 2. secrets and personal data (Q106)
    try:
        deny_words = RS106.load_words(deny)
        allow_words = [w for w, _ in RS106.load_words(allow)]
        scanner = RS106.Scanner(deny_words, allow_words, deny)
        hits = scanner.run(path)
    except (RS106.ScanError, OSError) as e:
        return 2, "can't check: release scan couldn't run (%s)" % e
    if hits:
        where, line, kind, shown = hits[0]
        more = " (+%d more)" % (len(hits) - 1) if len(hits) > 1 else ""
        return 1, "problem: %s: %s:%s: %s: %s%s" % (name, where, line, kind, shown, more)

    # 3. manifest and checksum (Q124)
    try:
        probs = RZ.verify(path)
    except RZ.Refused as e:
        return 2, "can't check: %s" % e
    if probs:
        more = " (+%d more)" % (len(probs) - 1) if len(probs) > 1 else ""
        return 1, "problem: %s: %s%s" % (name, probs[0], more)

    # 4. rebuild and compare (Q124)
    rebuilt = ""
    if source:
        try:
            st = _settings_from_zip(path)
            with tempfile.TemporaryDirectory() as t:
                out = os.path.join(t, name)
                RZ.build(source, out, with_tests=st["with_tests"], store=st["store"], epoch=st["epoch"],
                         prefix=st["prefix"])
                res = RZ.compare(path, out)
        except (RZ.Refused, CantCheck, ValueError, OSError) as e:
            return 2, "can't check: rebuild failed (%s)" % e
        if not res["identical_bytes"]:
            if res["same_content"]:
                why = "same files but different bytes (headers or compression)"
            else:
                first = (["added " + n for n in res["added"]] + ["missing " + n for n in res["removed"]] +
                         ["changed " + c["path"] for c in res["changed"]])[0]
                why = "the source differs: " + first.replace("added", "only in the rebuild:").replace(
                    "missing", "only in the zip:").replace("changed", "changed:")
            return 1, "problem: %s doesn't rebuild to the same bytes; %s" % (name, why)
        rebuilt = ", rebuilds to the same bytes"
    return 0, "ok: %s, %d files, no secrets found, manifest and checksum match%s" % (name, nfiles, rebuilt)


def main(argv=None):
    p = argparse.ArgumentParser(description="One-line release check: ok or the first problem.")
    p.add_argument("zip")
    p.add_argument("--source", help="the folder the zip was built from, to check it rebuilds to the same bytes")
    p.add_argument("--deny", help="your private deny-word list (keep it outside the release)")
    p.add_argument("--allow", help="exact strings that are fine to ship, one per line")
    a = p.parse_args(argv)
    code, line = check(a.zip, a.source, a.deny, a.allow)
    print(line)
    return code


if __name__ == "__main__":
    sys.exit(main())
