"""Python twin of delete_my_data.ps1, so the rules can be tested here (no PowerShell on this machine).

Same data map, same steps: list what would go (dry run, the default), refuse while the app is running, ask for
the typed word DELETE, remove files then empty folders, never follow a link out of the install folder,
and write a report with relative paths only. Standard library only.
"""
import json
import os
import stat
import time

CONFIRM_WORD = "DELETE"
EXIT_OK, EXIT_FAILED, EXIT_RUNNING, EXIT_CANCELLED, EXIT_BAD_MAP = 0, 1, 2, 3, 4


def load_map(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    seen = set()
    for c in data["categories"]:
        if c["id"] in seen:
            raise ValueError("duplicate category " + c["id"])
        seen.add(c["id"])
        for p in c["paths"]:
            parts = p.split("/")
            if p.startswith(("/", "\\")) or ":" in p or ".." in parts or "" in parts or "\\" in p:
                raise ValueError("unsafe path in data map: " + p)
    return data["categories"]


def select(categories, only=(), include_settings=False):
    ids = {c["id"] for c in categories}
    unknown = [o for o in only if o not in ids]
    if unknown:
        raise ValueError("unknown category: " + ", ".join(unknown))
    if only:
        return [c for c in categories if c["id"] in only]
    return [c for c in categories if c["default"] or (include_settings and c["id"] == "settings")]


def _is_link(path):
    try:
        st = os.lstat(path)
    except OSError:
        return False
    # a Windows junction or symlink is a reparse point; here a symlink stands in for both
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)


def _link_on_path(root, rel):
    cur = root
    for part in rel.split("/"):
        cur = os.path.join(cur, part)
        if _is_link(cur):
            return True
    return False


def plan(root, categories):
    """Everything that would be removed, files before the folders that hold them."""
    root = os.path.abspath(root)
    items = []
    for c in categories:
        for rel in c["paths"]:
            full = os.path.join(root, *rel.split("/"))
            if not os.path.lexists(full):
                continue
            if _link_on_path(root, rel):
                items.append({"kind": "link", "rel": rel, "bytes": 0, "cat": c["id"]})
                continue
            if os.path.isfile(full):
                items.append({"kind": "file", "rel": rel, "bytes": os.path.getsize(full), "cat": c["id"]})
            else:
                _walk(full, rel, c["id"], items)
    return items


def _walk(full, rel, cat, items):
    for name in sorted(os.listdir(full)):
        p, r = os.path.join(full, name), rel + "/" + name
        if _is_link(p):
            items.append({"kind": "link", "rel": r, "bytes": 0, "cat": cat})
        elif os.path.isdir(p):
            _walk(p, r, cat, items)
        else:
            items.append({"kind": "file", "rel": r, "bytes": os.path.getsize(p), "cat": cat})
    items.append({"kind": "folder", "rel": rel, "bytes": 0, "cat": cat})


def summary(items):
    files = [i for i in items if i["kind"] == "file"]
    return len(files), sum(i["bytes"] for i in files)


def run(root, categories, delete=False, ask=None, app_running=None, say=print, stamp=None):
    """Returns (exit_code, report_lines). Removes nothing unless delete is True and the answer is DELETE."""
    root = os.path.abspath(root)
    if app_running and app_running():
        say("The app is running. Close it first, then run this again. Nothing was removed.")
        return EXIT_RUNNING, []
    items = plan(root, categories)
    n, size = summary(items)
    for i in items:
        if i["kind"] != "folder":
            say("%-6s %-14s %s" % ("skip" if i["kind"] == "link" else "file", i["cat"], i["rel"]))
    if not delete:
        say("Dry run: %d file(s), %d bytes would be removed. Run again with -Delete to remove them." % (n, size))
        return EXIT_OK, []
    if not items:
        say("Nothing to remove.")
        return EXIT_OK, []
    answer = ask("Type %s to remove %d file(s), %d bytes. Anything else cancels: " % (CONFIRM_WORD, n, size))
    if answer != CONFIRM_WORD:
        say("Cancelled. Nothing was removed.")
        return EXIT_CANCELLED, []
    report, failed = [], 0
    for i in items:
        full = os.path.join(root, *i["rel"].split("/"))
        if i["kind"] == "link":
            report.append("skipped  link    %s  (a link; not followed, not removed)" % i["rel"])
            continue
        try:
            if i["kind"] == "file":
                os.remove(full)
            else:
                os.rmdir(full)        # only ever an empty folder
            report.append("removed  %-6s  %s%s" % (i["kind"], i["rel"],
                                                   "  %d bytes" % i["bytes"] if i["kind"] == "file" else ""))
        except OSError as e:
            failed += 1
            report.append("FAILED   %-6s  %s  (%s)" % (i["kind"], i["rel"], e.strerror or "error"))
    stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
    head = ["Delete report %s" % stamp, "Categories: " + ", ".join(c["id"] for c in categories),
            "Removed %d of %d file(s); %d failed." % (n - sum(1 for r in report if r.startswith("FAILED   file")),
                                                     n, failed), ""]
    lines = head + report
    with open(os.path.join(root, "delete-report-%s.txt" % stamp), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    say(lines[2])
    return (EXIT_FAILED if failed else EXIT_OK), lines
