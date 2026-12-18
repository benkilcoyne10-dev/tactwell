"""The one data layout (LAYOUT.md), as code. Standard library only.

detect(root)            "new", "old", "mixed" or "none"
real(rel, layout)       the path on disk of a user path written in the new layout
user_paths(root, cats)  [(category, rel, real_rel)] for the layout this install uses
leftovers(root)         user data found inside version folders other than app (old updates left it there)
log_places(root)        every place logs can be, by layout, that exists
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
LAYOUT_FILE = os.path.join(HERE, "layout.json")

NEW, OLD, MIXED, NONE = "new", "old", "mixed", "none"


def load(path=LAYOUT_FILE):
    with open(path, encoding="utf-8") as f:
        lay = json.load(f)
    for c in lay["categories"]:
        for p in c["paths"]:
            if p.startswith("/") or "\\" in p or ".." in p.split("/") or p.split("/")[0] not in lay["user_roots"]:
                raise ValueError("path outside the user roots in layout: " + p)
    return lay


def _exists(root, rel):
    return os.path.lexists(os.path.join(root, *rel.split("/")))


def detect(root, lay=None):
    """new: user data beside the version folders. old: user data inside app (no safe update yet).
    mixed: both, so it is not clear which copy the app reads. none: no user data yet."""
    lay = lay or load()
    new = any(_exists(root, r) for r in lay["user_roots"])
    old = any(_exists(root, lay["legacy_prefix"] + r) for r in lay["user_roots"])
    if new and old:
        return MIXED
    return NEW if new else OLD if old else NONE


def real(rel, layout, lay=None):
    lay = lay or load()
    return (lay["legacy_prefix"] + rel) if layout == OLD else rel


def user_paths(root, cats=None, lay=None):
    lay = lay or load()
    layout = detect(root, lay)
    out = []
    for c in lay["categories"]:
        if cats is not None and c["id"] not in cats:
            continue
        for p in c["paths"]:
            out.append((c["id"], p, real(p, layout, lay)))
    return out


def leftovers(root, lay=None):
    """User data inside version folders other than app: app.previous/data and the like."""
    lay = lay or load()
    found = []
    for v in lay["version_folders"]:
        if v == "app":
            continue
        for r in lay["user_roots"]:
            rel = v + "/" + r
            if _exists(root, rel):
                found.append(rel)
    return found


def log_places(root, lay=None):
    """Every log path, in either layout and in old version folders, that exists here."""
    lay = lay or load()
    logs = next(c["paths"] for c in lay["categories"] if c["id"] == "logs")
    cands = []
    for p in logs:
        cands.append(p)
        for v in lay["version_folders"]:
            cands.append(v + "/" + p)
    return [p for p in cands if _exists(root, p)]
