"""D12-2: the D11-29 twin changed to follow LAYOUT.md. Python twin of backup2.ps1 and restore2.ps1, so the rules can be tested on real files here
(there is no PowerShell on the machine that wrote this). Standard library only.

Layout (LAYOUT.md): user data sits beside the version folders (data, voices, .env). An install that has not had a
safe update yet still has it inside app (app/data, app/voices, app/.env). Paths in the map and in the zip are
always written the new way; on disk they are read from, and restored to, the layout this install uses. If user
data is in both places, both scripts stop and change nothing (exit 7).

backup():  one zip of user data (the categories in backup-map2.json) with manifest.json inside and a
           <zip>.sha256 file beside it. Key values in .env are left out unless include_keys.
restore(): checks the checksum file, the manifest and every file's sha256, refuses unsafe paths, refuses a
           different app version unless allow_version_mismatch, refuses to overwrite different user data,
           then writes the files and merges .env (fills only names that are missing or empty).
Both return (exit_code, lines_shown).
"""
import datetime
import hashlib
import json
import os
import re
import stat
import zipfile

# BEGIN NAME
APP_NAME = "Tactwell"
# END NAME

FORMAT = 1
KIND = "user-data-backup"
MANIFEST = "manifest.json"
PREFIX = "files/"

B_OK, B_UNREADABLE, B_RUNNING, B_BAD_MAP, B_NOTHING, B_EXISTS, B_MIXED = 0, 1, 2, 4, 5, 6, 7
R_OK, R_FAILED, R_RUNNING, R_VERSION, R_DAMAGED, R_NOT_FRESH, R_MISSING, R_MIXED = 0, 1, 2, 3, 4, 5, 6, 7
NEW, OLD, MIXED, NONE = "new", "old", "mixed", "none"

MSG_RUNNING_B = "%s is running. Close it first, then run this again. Nothing was saved."
MSG_NO_VERSION = "Can't tell the app version: app/VERSION is missing. Nothing was saved."
MSG_NOTHING = "Nothing to back up: no settings, memory, reminders or voices were found."
MSG_EXISTS = "%s already exists. Nothing was overwritten."
MSG_SAVED = "Saved %d file(s), %d bytes, to %s"
MSG_SUMFILE = "Checksum file: %s"
MSG_LEFT_OUT = "Left out the values of: %s. Add them again after restoring, or back up with -IncludeKeys."
MSG_KEYS_IN = "This backup holds your keys. Keep it somewhere private."
MSG_SKIP_LINK = "skip   link   %s"
MSG_UNREADABLE = "skip   error  %s"

MSG_RUNNING_R = "%s is running. Close it first, then run this again. Nothing was restored."
MSG_NO_ZIP = "Backup not found: %s"
MSG_NO_SUM = "Checksum file not found: %s. Keep it next to the zip. Nothing was restored."
MSG_SUM_BAD = "The zip does not match its checksum file. It may be damaged. Nothing was restored."
MSG_DAMAGED = "The backup is damaged or not one of ours (%s). Nothing was restored."
MSG_UNSAFE = "The backup holds an unsafe path (%s). Nothing was restored."
MSG_NOT_INSTALL = "No app/VERSION here, so this does not look like an install folder. Nothing was restored."
MSG_MISMATCH = ("This backup is from version %s, but this install is version %s. Nothing was restored. "
                "To restore anyway, run again with -AllowVersionMismatch.")
MSG_MISMATCH_OK = "Version %s backup going into version %s, because you asked (-AllowVersionMismatch)."
MSG_NOT_FRESH = "This install already has different user data (%s). Restore only into a fresh install. Nothing was restored."
MSG_RESTORED = "Restored %d file(s); %d already matched; %d failed."
MSG_ENV_SET = ".env: set %s"
MSG_ENV_LEFT = "These keys were not in the backup; add them again in settings: %s"
MSG_REPORT = "Report: %s"
MSG_LAYOUT = "Layout: %s"
LAYOUT_WORDS = {NEW: "user data beside app", OLD: "user data inside app (no safe update yet)", NONE: "no user data yet"}
MSG_MIXED = ("User data is in two places: beside app and inside app (%s). It isn't clear which copy the app uses, "
             "so nothing was %s. Don't delete either copy. Make a diagnostics bundle and ask for help.")

ENV_LINE = re.compile(r"^\s*(export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")


# ---- map --------------------------------------------------------------------------------------------------------
def safe_rel(p):
    parts = p.split("/")
    return not (p.startswith("/") or "\\" in p or ":" in p or ".." in parts or "." in parts or "" in parts)


def load_map(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    seen = set()
    for c in data["categories"]:
        if c["id"] in seen:
            raise ValueError("duplicate category " + c["id"])
        seen.add(c["id"])
        for p in c["paths"]:
            if not safe_rel(p):
                raise ValueError("unsafe path in backup map: " + p)
            if p.split("/")[0] not in data["user_roots"]:
                raise ValueError("path outside the user data in backup map: " + p)
    for u in data["user_roots"]:
        if not safe_rel(u) or "/" in u:
            raise ValueError("unsafe user root in backup map: " + u)
    lp = data["legacy_prefix"]
    if not (lp.endswith("/") and safe_rel(lp[:-1])):
        raise ValueError("unsafe legacy prefix in backup map: " + lp)
    if not safe_rel(data["version_file"]):
        raise ValueError("unsafe path in backup map: " + data["version_file"])
    return data


def allowed(rel, bmap):
    for c in bmap["categories"]:
        for p in c["paths"]:
            if rel == p or rel.startswith(p + "/"):
                return c["id"]
    return None


def sha(data):
    return hashlib.sha256(data).hexdigest()


def is_link(path):
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)


def link_on_path(root, rel):
    cur = root
    for part in rel.split("/"):
        cur = os.path.join(cur, part)
        if is_link(cur):
            return True
    return False


def detect_layout(root, bmap):
    """new, old, mixed or none, by which user roots exist beside app and inside app."""
    def there(rel):
        return os.path.lexists(os.path.join(root, *rel.split("/")))
    new = any(there(r) for r in bmap["user_roots"])
    old = [bmap["legacy_prefix"] + r for r in bmap["user_roots"] if there(bmap["legacy_prefix"] + r)]
    if new and old:
        return MIXED, old
    return (NEW if new else OLD if old else NONE), old


def on_disk(rel, layout, bmap):
    """Where a map path (written the new way) is on disk for this layout."""
    return bmap["legacy_prefix"] + rel if layout == OLD else rel


def read_version(root, bmap):
    p = os.path.join(root, *bmap["version_file"].split("/"))
    if not os.path.isfile(p) or is_link(p):
        return None
    with open(p, encoding="utf-8-sig") as f:
        v = f.read().strip()
    return v or None


# ---- .env -------------------------------------------------------------------------------------------------------
def newline_of(text):
    return "\r\n" if "\r\n" in text else "\n"


def blank_keys(text, secret_names):
    """Returns (new_text, names_left_out). Lines whose name looks secret lose their value."""
    pat = re.compile(secret_names, re.I)
    nl = newline_of(text)
    out, left = [], []
    for line in re.split(r"\r?\n", text):
        m = ENV_LINE.match(line)
        if m and pat.search(m.group(2)) and m.group(3).strip() != "":
            out.append((m.group(1) or "") + m.group(2) + "=")
            left.append(m.group(2))
        else:
            out.append(line)
    return nl.join(out), left


def env_values(text):
    vals = {}
    for line in re.split(r"\r?\n", text):
        m = ENV_LINE.match(line)
        if m:
            vals[m.group(2)] = m.group(3).strip()
    return vals


def merge_env(target_text, backup_text):
    """Fills names that are missing or empty in the target. Never changes a value the target already has.
    Returns (new_text, names_set)."""
    nl = newline_of(target_text) if target_text else newline_of(backup_text)
    have = env_values(target_text)
    want = [(k, v) for k, v in env_values(backup_text).items() if v != ""]
    lines = re.split(r"\r?\n", target_text) if target_text else []
    if lines and lines[-1] == "":
        lines.pop()
    done = []
    for k, v in want:
        if have.get(k, "") != "":
            continue
        for i, line in enumerate(lines):
            m = ENV_LINE.match(line)
            if m and m.group(2) == k:
                lines[i] = (m.group(1) or "") + k + "=" + v
                break
        else:
            lines.append(k + "=" + v)
        done.append(k)
    return nl.join(lines) + nl, done


# ---- backup -----------------------------------------------------------------------------------------------------
def collect(root, bmap, layout=NEW):
    """Returns (files, links, errors): files are (rel, category, fullpath) sorted by rel. rel is always the
    new-layout path; fullpath is where it is on disk for this layout."""
    files, links, errors = [], [], []
    for c in bmap["categories"]:
        for rel in c["paths"]:
            disk = on_disk(rel, layout, bmap)
            full = os.path.join(root, *disk.split("/"))
            if not os.path.lexists(full):
                continue
            if link_on_path(root, disk):
                links.append(disk)
                continue
            if os.path.isdir(full):
                for dp, dn, fn in os.walk(full):
                    for d in sorted(dn):
                        if is_link(os.path.join(dp, d)):
                            links.append(os.path.relpath(os.path.join(dp, d), root).replace(os.sep, "/"))
                    dn[:] = sorted(d for d in dn if not is_link(os.path.join(dp, d)))
                    for f in sorted(fn):
                        p = os.path.join(dp, f)
                        r = os.path.relpath(p, root).replace(os.sep, "/")
                        if is_link(p):
                            links.append(r)
                        else:
                            files.append((rel + r[len(disk):], c["id"], p))
            else:
                files.append((rel, c["id"], full))
    files.sort()
    return files, sorted(links), errors


def backup(root, out_dir, map_path, include_keys=False, stamp="20261210-000000",
           created="2026-12-10T00:00:00Z", running=False):
    lines = []
    if running:
        return B_RUNNING, [MSG_RUNNING_B % APP_NAME]
    try:
        bmap = load_map(map_path)
    except (OSError, ValueError, KeyError) as e:
        return B_BAD_MAP, ["The backup map could not be used: %s. Nothing was saved." % e]
    version = read_version(root, bmap)
    if version is None:
        return B_BAD_MAP, [MSG_NO_VERSION]
    layout, old = detect_layout(root, bmap)
    if layout == MIXED:
        return B_MIXED, [MSG_MIXED % (", ".join(old), "saved")]
    lines.append(MSG_LAYOUT % LAYOUT_WORDS[layout])
    files, links, _ = collect(root, bmap, layout)
    for r in links:
        lines.append(MSG_SKIP_LINK % r)
    if not files:
        return B_NOTHING, lines + [MSG_NOTHING]
    os.makedirs(out_dir, exist_ok=True)
    name = "user-data-backup-%s.zip" % stamp
    zpath = os.path.join(out_dir, name)
    if os.path.lexists(zpath) or os.path.lexists(zpath + ".sha256"):
        return B_EXISTS, lines + [MSG_EXISTS % name]
    entries, left_out, unreadable, total = [], [], 0, 0
    for rel, cat, full in files:
        try:
            with open(full, "rb") as f:
                data = f.read()
        except OSError:
            unreadable += 1
            lines.append(MSG_UNREADABLE % rel)
            continue
        if rel == ".env" and not include_keys:
            text = data.decode("utf-8-sig")
            text, left = blank_keys(text, bmap["secret_names"])
            left_out += left
            data = text.encode("utf-8")
        entries.append((rel, cat, data))
        total += len(data)
    manifest = {
        "format": FORMAT,
        "kind": KIND,
        "app_version": version,
        "created": created,
        "categories": [c["id"] for c in bmap["categories"]],
        "layout": layout,
        "keys_included": bool(include_keys),
        "left_out": left_out,
        "files": [{"path": r, "category": c, "size": len(d), "sha256": sha(d)} for r, c, d in entries],
    }
    tmp = zpath + ".partial"
    with open(tmp, "xb") as fh, zipfile.ZipFile(fh, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(MANIFEST, json.dumps(manifest, indent=2))
        for r, _c, d in entries:
            z.writestr(PREFIX + r, d)
    os.rename(tmp, zpath)
    with open(zpath, "rb") as f:
        zsum = sha(f.read())
    with open(zpath + ".sha256", "x", encoding="ascii", newline="\n") as f:
        f.write("%s  %s\n" % (zsum, name))
    lines.append(MSG_SAVED % (len(entries), total, zpath))
    lines.append(MSG_SUMFILE % (zpath + ".sha256"))
    if left_out:
        lines.append(MSG_LEFT_OUT % ", ".join(left_out))
    if include_keys:
        lines.append(MSG_KEYS_IN)
    return (B_UNREADABLE if unreadable else B_OK), lines


# ---- restore ----------------------------------------------------------------------------------------------------
def read_manifest(z):
    """Checks the zip's layout and returns (manifest, {rel: bytes}) or raises ValueError(kind, detail)."""
    names = z.namelist()
    if MANIFEST not in names:
        raise ValueError("damaged", "no manifest.json")
    for n in names:
        if n == MANIFEST:
            continue
        if not n.startswith(PREFIX) or not safe_rel(n[len(PREFIX):]):
            raise ValueError("unsafe", n)
    try:
        m = json.loads(z.read(MANIFEST).decode("utf-8-sig"))
    except ValueError:
        raise ValueError("damaged", "manifest.json is not valid")
    if m.get("format") != FORMAT or m.get("kind") != KIND or not isinstance(m.get("files"), list):
        raise ValueError("damaged", "unknown manifest format")
    listed = {}
    for f in m["files"]:
        rel = f.get("path", "")
        if not isinstance(rel, str) or not safe_rel(rel):
            raise ValueError("unsafe", str(rel))
        if rel in listed:
            raise ValueError("damaged", "listed twice: " + rel)
        listed[rel] = f
    in_zip = {n[len(PREFIX):] for n in names if n != MANIFEST}
    if in_zip != set(listed):
        extra = sorted(in_zip ^ set(listed))
        raise ValueError("damaged", "manifest and zip disagree: " + extra[0])
    data = {}
    for rel, f in listed.items():
        info = z.getinfo(PREFIX + rel)
        if info.file_size != f.get("size"):
            raise ValueError("damaged", "wrong size: " + rel)
        d = z.read(PREFIX + rel)
        if sha(d) != f.get("sha256"):
            raise ValueError("damaged", "checksum mismatch: " + rel)
        data[rel] = d
    return m, data


def restore(zpath, root, map_path, allow_version_mismatch=False, stamp="20261210-000000", running=False):
    if running:
        return R_RUNNING, [MSG_RUNNING_R % APP_NAME]
    try:
        bmap = load_map(map_path)
    except (OSError, ValueError, KeyError) as e:
        return R_MISSING, ["The backup map could not be used: %s. Nothing was restored." % e]
    if not os.path.isfile(zpath):
        return R_MISSING, [MSG_NO_ZIP % zpath]
    sumfile = zpath + ".sha256"
    if not os.path.isfile(sumfile):
        return R_MISSING, [MSG_NO_SUM % sumfile]
    with open(sumfile, encoding="ascii", errors="replace") as f:
        want = (f.read().split() or [""])[0].lower()
    with open(zpath, "rb") as f:
        if sha(f.read()) != want:
            return R_DAMAGED, [MSG_SUM_BAD]
    try:
        with zipfile.ZipFile(zpath) as z:
            m, data = read_manifest(z)
    except zipfile.BadZipFile:
        return R_DAMAGED, [MSG_DAMAGED % "not a zip"]
    except ValueError as e:
        kind, detail = e.args
        return R_DAMAGED, [(MSG_UNSAFE if kind == "unsafe" else MSG_DAMAGED) % detail]
    for rel in data:
        if allowed(rel, bmap) is None:
            return R_DAMAGED, [MSG_UNSAFE % rel]
    here = read_version(root, bmap)
    if here is None:
        return R_MISSING, [MSG_NOT_INSTALL]
    layout, old = detect_layout(root, bmap)
    if layout == MIXED:
        return R_MIXED, [MSG_MIXED % (", ".join(old), "restored")]
    target = OLD if layout == OLD else NEW
    lines = []
    if str(m.get("app_version")) != here:
        if not allow_version_mismatch:
            return R_VERSION, [MSG_MISMATCH % (m.get("app_version"), here)]
        lines.append(MSG_MISMATCH_OK % (m.get("app_version"), here))
    # Fresh-install check, before anything is written.
    clash, same = [], set()
    for rel, d in sorted(data.items()):
        disk = on_disk(rel, target, bmap)
        full = os.path.join(root, *disk.split("/"))
        if link_on_path(root, disk):
            return R_DAMAGED, [MSG_UNSAFE % (rel + ": a link in the install folder")]
        if rel == ".env" or not os.path.lexists(full):
            continue
        with open(full, "rb") as f:
            if sha(f.read()) == sha(d):
                same.add(rel)
            else:
                clash.append(disk)
    if clash:
        shown = ", ".join(clash[:5]) + (" and %d more" % (len(clash) - 5) if len(clash) > 5 else "")
        return R_NOT_FRESH, lines + [MSG_NOT_FRESH % shown]
    report, restored, failed = [], 0, 0
    for rel, d in sorted(data.items()):
        disk = on_disk(rel, target, bmap)
        full = os.path.join(root, *disk.split("/"))
        try:
            if rel == ".env":
                old = ""
                if os.path.exists(full):
                    with open(full, "rb") as f:
                        old = f.read().decode("utf-8-sig")
                text = d.decode("utf-8-sig")
                if old:
                    new, names = merge_env(old, text)
                else:
                    new, names = text, [k for k, v in env_values(text).items() if v != ""]
                for n in names:
                    report.append(MSG_ENV_SET % n)
                if names or not old:
                    tmp = full + ".restore-tmp"
                    with open(tmp, "wb") as f:
                        f.write(new.encode("utf-8"))
                    os.replace(tmp, full)
                    restored += 1
                    report.append("restored file  %s  (merged)" % disk)
                continue
            if rel in same:
                report.append("same     file  %s" % disk)
                continue
            os.makedirs(os.path.dirname(full), exist_ok=True)
            tmp = full + ".restore-tmp"
            with open(tmp, "xb") as f:
                f.write(d)
            os.rename(tmp, full)
            restored += 1
            report.append("restored file  %s  %d bytes" % (disk, len(d)))
        except OSError as e:
            failed += 1
            report.append("FAILED   file  %s  (%s)" % (disk, type(e).__name__))
    if m.get("left_out"):
        lines.append(MSG_ENV_LEFT % ", ".join(m["left_out"]))
    head = ["Restore report %s" % stamp, "From version %s into version %s" % (m.get("app_version"), here),
            MSG_LAYOUT % LAYOUT_WORDS[target], MSG_RESTORED % (restored, len(same), failed), ""]
    out = os.path.join(root, "restore-report-%s.txt" % stamp)
    with open(out, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("\n".join(head + report + lines) + "\n")
    lines = lines + [head[2], head[3], MSG_REPORT % out]
    return (R_FAILED if failed else R_OK), lines


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
