"""Constant-memory check: the same week padded to different sizes, each read in a fresh process.

    python memcheck.py 20 500        builds 20 MB and 500 MB exports, prints peak memory for each

Peak memory is the child process's maximum resident size (resource.getrusage; Linux and macOS only).
It passes when the bigger file's peak is within --slack-mb of the smaller one's and both give the right days.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CHILD = r"""
import json, resource, sys
sys.path.insert(0, sys.argv[1])
import normalize
rows, report = normalize.load("apple", [sys.argv[2]])
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
if sys.platform == "darwin":
    peak //= 1024
print(json.dumps({"peak_kb": peak, "rows": rows, "records": report["records"]}))
"""


def measure(mb, folder):
    import make_same
    import xcheck
    sub = os.path.join(folder, "pad%d" % mb)
    truth = make_same.build(sub, pad_mb=mb)
    path = os.path.join(sub, "apple_export.xml")
    size = os.path.getsize(path)
    t0 = time.time()
    out = subprocess.run([sys.executable, "-B", "-c", CHILD, HERE, path], capture_output=True, text=True, check=True)
    res = json.loads(out.stdout)
    res.update(mb=round(size / 1024 / 1024), seconds=round(time.time() - t0, 1), right=not xcheck.diff(dict(truth, apple=res["rows"]), truth))
    os.remove(path)
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("sizes", nargs="+", type=int)
    ap.add_argument("--slack-mb", type=int, default=25)
    a = ap.parse_args(argv)
    sys.path.insert(0, HERE)
    with tempfile.TemporaryDirectory(prefix="memcheck-") as tmp:
        results = [measure(mb, tmp) for mb in a.sizes]
    for r in results:
        print("%5d MB file: %8d records, peak %4d MB, %6.1f s, right days: %s"
              % (r["mb"], r["records"], r["peak_kb"] // 1024, r["seconds"], r["right"]))
    base = results[0]["peak_kb"]
    ok = all(r["right"] for r in results) and all(r["peak_kb"] - base <= a.slack_mb * 1024 for r in results)
    print("constant memory: %s" % ("yes" if ok else "NO"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
