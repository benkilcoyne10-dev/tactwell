"""D12-2: the one layout, and the backup, restore, log scan and delete map that follow it."""
import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import backup_model2 as bm  # noqa: E402
import layout  # noqa: E402
import logscan2  # noqa: E402

MAP = os.path.join(ROOT, "backup-map2.json")
KEY_VALUE = "abc" + "123" * 4                     # synthetic, built at run time
MAIL = "someone" + "@" + "example.com"             # synthetic, built at run time


def write(root, rel, data):
    p = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))


def exists(root, rel):
    return os.path.lexists(os.path.join(root, *rel.split("/")))


def read(root, rel):
    with open(os.path.join(root, *rel.split("/")), "rb") as f:
        return f.read()


USER = {"data/settings.json": '{"theme": "dark"}', "data/memory/m1.json": '{"note": "likes tea"}',
        "data/reminders/r1.json": '{"at": "07:30"}', "voices/profile.bin": bytes(range(64))}


def install(root, kind, version="0.2.0"):
    write(root, "app/VERSION", version + "\n")
    write(root, "app/main.py", "print('code')\n")
    pre = "app/" if kind == "old" else ""
    if kind in ("new", "old"):
        for rel, data in USER.items():
            write(root, pre + rel, data)
        write(root, pre + ".env", "MODEL=small\nCLOUD_API_" + "KEY=" + KEY_VALUE + "\n")
    if kind == "mixed":
        install(root, "new", version)
        write(root, "app/data/memory/m1.json", '{"note": "an older copy"}')


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def root(self, name, kind):
        r = os.path.join(self.tmp, name)
        install(r, kind)
        return r


class Detect(Base):
    def test_four_layouts(self):
        for kind in ("new", "old", "mixed", "none"):
            self.assertEqual(layout.detect(self.root(kind, kind)), kind)

    def test_env_alone_counts(self):
        r = self.root("e", "none")
        write(r, ".env", "MODEL=small\n")
        self.assertEqual(layout.detect(r), layout.NEW)
        r2 = self.root("e2", "none")
        write(r2, "app/.env", "MODEL=small\n")
        self.assertEqual(layout.detect(r2), layout.OLD)

    def test_real_paths(self):
        self.assertEqual(layout.real("data/memory", layout.OLD), "app/data/memory")
        self.assertEqual(layout.real("data/memory", layout.NEW), "data/memory")
        self.assertEqual(layout.real(".env", layout.NONE), ".env")
        r = self.root("o", "old")
        got = {rel: disk for _c, rel, disk in layout.user_paths(r, ["voices"])}
        self.assertEqual(got, {"voices": "app/voices"})

    def test_leftovers_and_log_places(self):
        r = self.root("n", "new")
        write(r, "data/logs/app.log", "ok\n")
        write(r, "app.previous/data/logs/app.log", "ok\n")
        write(r, "app.failed/voices/x.bin", b"\x00")
        self.assertEqual(layout.leftovers(r), ["app.previous/data", "app.failed/voices"])
        self.assertEqual(layout.log_places(r), ["data/logs", "app.previous/data/logs"])

    def test_layout_file_is_safe(self):
        lay = layout.load()
        self.assertEqual(lay["user_roots"], ["data", "voices", ".env"])
        bad = os.path.join(self.tmp, "bad.json")
        with open(bad, "w") as f:
            json.dump(dict(lay, categories=[{"id": "x", "paths": ["app/code"]}]), f)
        with self.assertRaises(ValueError):
            layout.load(bad)


class Agree(unittest.TestCase):
    """The backup map, the delete map and layout.json must say the same thing."""

    def test_backup_map_paths_are_layout_paths(self):
        lay = layout.load()
        every = {p for c in lay["categories"] for p in c["paths"]}
        with open(MAP) as f:
            m = json.load(f)
        for c in m["categories"]:
            for p in c["paths"]:
                self.assertIn(p, every, p)
        self.assertEqual((m["user_roots"], m["legacy_prefix"], m["version_file"]),
                         (lay["user_roots"], lay["legacy_prefix"], lay["version_file"]))

    def test_delete_map_covers_both_layouts(self):
        lay = layout.load()
        with open(os.path.join(ROOT, "privacy-data-map2.json")) as f:
            m = json.load(f)
        paths = {p for c in m["categories"] for p in c["paths"]}
        for c in lay["categories"]:
            for p in c["paths"]:
                self.assertIn(p, paths, p)
                self.assertIn("app/" + p, paths, p)
        for v in lay["version_folders"]:
            if v != "app":
                for r in ("data", "voices", ".env"):
                    self.assertIn(v + "/" + r, paths)
        settings = next(c for c in m["categories"] if c["id"] == "settings")
        self.assertFalse(settings["default"])
        self.assertIn(".env", settings["paths"])
        for c in m["categories"]:
            if c["id"] != "settings":
                self.assertFalse(any(p.endswith(".env") or p.endswith("settings.json") for p in c["paths"]), c["id"])


class BackupRestore(Base):
    def backup(self, root, name="b"):
        out = os.path.join(self.tmp, name)
        code, lines = bm.backup(root, out, MAP)
        z = os.path.join(out, "user-data-backup-20261210-000000.zip")
        return code, lines, z

    def manifest(self, z):
        with zipfile.ZipFile(z) as f:
            return json.loads(f.read("manifest.json")), sorted(n for n in f.namelist() if n != "manifest.json")

    def test_old_layout_backup_writes_new_paths(self):
        r = self.root("old", "old")
        code, lines, z = self.backup(r)
        self.assertEqual(code, bm.B_OK, lines)
        self.assertIn("Layout: user data inside app (no safe update yet)", lines)
        m, names = self.manifest(z)
        self.assertEqual(m["layout"], "old")
        self.assertEqual(names, ["files/.env", "files/data/memory/m1.json", "files/data/reminders/r1.json",
                                 "files/data/settings.json", "files/voices/profile.bin"])
        with open(z, "rb") as f:
            self.assertNotIn(KEY_VALUE.encode(), f.read())

    def test_old_backup_into_new_install(self):
        code, _l, z = self.backup(self.root("old", "old"))
        target = self.root("fresh", "none")
        code, lines = bm.restore(z, target, MAP)
        self.assertEqual(code, bm.R_OK, lines)
        for rel, data in USER.items():
            self.assertEqual(read(target, rel), data if isinstance(data, bytes) else data.encode(), rel)
        self.assertFalse(exists(target, "app/data"))
        self.assertIn("Layout: user data beside app", lines)

    def test_new_backup_into_old_install(self):
        code, _l, z = self.backup(self.root("new", "new"))
        target = self.root("t", "none")
        write(target, "app/.env", "THEME=dark\n")             # an old-layout install, before any data
        code, lines = bm.restore(z, target, MAP)
        self.assertEqual(code, bm.R_OK, lines)
        self.assertEqual(read(target, "app/data/memory/m1.json"), USER["data/memory/m1.json"].encode())
        self.assertEqual(read(target, "app/voices/profile.bin"), USER["voices/profile.bin"])
        self.assertFalse(exists(target, "data"))
        self.assertFalse(exists(target, "voices"))
        with open(lines[-1].split("Report: ", 1)[1], encoding="utf-8") as f:
            report = f.read()
        self.assertIn("restored file  app/data/memory/m1.json", report)
        self.assertIn("restored file  app/.env  (merged)", report)
        self.assertIn("Layout: user data inside app (no safe update yet)", report)
        self.assertEqual(read(target, "app/.env").decode(), "THEME=dark\nMODEL=small\n")

    def test_round_trip_same_layout(self):
        for kind in ("new", "old"):
            code, _l, z = self.backup(self.root("src-" + kind, kind), "b-" + kind)
            target = self.root("dst-" + kind, "none")
            if kind == "old":
                os.makedirs(os.path.join(target, "app", "data"))
            code, lines = bm.restore(z, target, MAP)
            self.assertEqual(code, bm.R_OK, (kind, lines))
            pre = "app/" if kind == "old" else ""
            self.assertEqual(read(target, pre + "data/reminders/r1.json"), USER["data/reminders/r1.json"].encode())

    def test_mixed_backup_saves_nothing(self):
        r = self.root("mix", "mixed")
        code, lines, z = self.backup(r)
        self.assertEqual(code, bm.B_MIXED)
        self.assertEqual(lines, [bm.MSG_MIXED % ("app/data", "saved")])
        self.assertFalse(os.path.exists(os.path.dirname(z)))

    def test_mixed_restore_writes_nothing(self):
        code, _l, z = self.backup(self.root("new", "new"))
        target = self.root("mix", "mixed")
        before = sorted(os.path.relpath(os.path.join(dp, f), target) for dp, _d, fs in os.walk(target) for f in fs)
        code, lines = bm.restore(z, target, MAP)
        self.assertEqual(code, bm.R_MIXED)
        self.assertIn("nothing was restored", lines[0])
        after = sorted(os.path.relpath(os.path.join(dp, f), target) for dp, _d, fs in os.walk(target) for f in fs)
        self.assertEqual(before, after)

    def test_old_layout_clash_names_the_real_path(self):
        code, _l, z = self.backup(self.root("new", "new"))
        target = self.root("t", "none")
        write(target, "app/data/memory/m1.json", '{"note": "different"}')
        code, lines = bm.restore(z, target, MAP)
        self.assertEqual(code, bm.R_NOT_FRESH)
        self.assertEqual(lines, [bm.MSG_NOT_FRESH % "app/data/memory/m1.json"])

    def test_d11_29_backups_still_restore(self):
        """A zip without the new layout field, as the D11-29 backup.ps1 made it."""
        code, _l, z = self.backup(self.root("new", "new"))
        with zipfile.ZipFile(z) as f:
            parts = {n: f.read(n) for n in f.namelist()}
        m = json.loads(parts["manifest.json"])
        del m["layout"]
        parts["manifest.json"] = json.dumps(m).encode()
        old = os.path.join(self.tmp, "old-format.zip")
        with zipfile.ZipFile(old, "w") as f:
            for n, d in parts.items():
                f.writestr(n, d)
        with open(old, "rb") as f, open(old + ".sha256", "w") as s:
            s.write(hashlib.sha256(f.read()).hexdigest() + "  old-format.zip\n")
        code, lines = bm.restore(old, self.root("fresh", "none"), MAP)
        self.assertEqual(code, bm.R_OK, lines)

    def test_map_checks(self):
        with open(MAP) as f:
            m = json.load(f)
        for bad in (dict(m, legacy_prefix="../"), dict(m, legacy_prefix="app"), dict(m, user_roots=["data/x"]),
                    dict(m, categories=[{"id": "code", "what": "", "paths": ["app/main.py"]}])):
            p = os.path.join(self.tmp, "bad.json")
            with open(p, "w") as f:
                json.dump(bad, f)
            code, lines = bm.backup(self.root("x%d" % id(bad), "new"), os.path.join(self.tmp, "o"), p)
            self.assertEqual(code, bm.B_BAD_MAP, bad)


class LogScan(Base):
    def run_scan(self, root, *extra):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = logscan2.main(["--install", root] + list(extra))
        return code, out.getvalue()

    def test_clean_new_layout(self):
        r = self.root("n", "new")
        write(r, "data/logs/app.log", "started\nlistening\n")
        code, out = self.run_scan(r)
        self.assertEqual(code, 0, out)
        self.assertIn("Layout: new (user data beside app)", out)
        self.assertIn("Scanned: data/logs", out)

    def test_finds_private_data_in_old_layout_and_leftovers(self):
        r = self.root("o", "old")
        write(r, "app/data/logs/app.log", "started\n")
        write(r, "app.previous/data/logs/old.log", "mail sent to " + MAIL + "\n")
        code, out = self.run_scan(r)
        self.assertEqual(code, 1, out)
        self.assertIn("old.log:1:", out)
        self.assertNotIn(MAIL, out)
        self.assertIn("Scanned: app/data/logs, app.previous/data/logs", out)

    def test_status_file_is_scanned(self):
        r = self.root("n", "new")
        write(r, "data/status.json", '{"last_error": "token=' + KEY_VALUE + '"}\n')
        code, out = self.run_scan(r)
        self.assertEqual(code, 1, out)
        self.assertNotIn(KEY_VALUE, out)

    def test_mixed_warns_and_scans_both(self):
        r = self.root("m", "mixed")
        write(r, "data/logs/a.log", "ok\n")
        write(r, "app/data/logs/b.log", "ok\n")
        code, out = self.run_scan(r, "--json")
        self.assertEqual(code, 0)
        j = json.loads(out)
        self.assertEqual((j["layout"], j["places"]), ("mixed", ["data/logs", "app/data/logs"]))
        code, out = self.run_scan(r)
        self.assertIn(logscan2.MSG_MIXED, out)

    def test_no_logs_is_exit_2(self):
        self.assertEqual(self.run_scan(self.root("n", "new"))[0], 2)
        self.assertEqual(self.run_scan(os.path.join(self.tmp, "missing"))[0], 2)

    def test_old_scanner_files_unchanged(self):
        with open(os.path.join(ROOT, "redact68.py"), "rb") as f:
            got = hashlib.sha256(f.read()).hexdigest()
        with open(os.path.join(ROOT, "redact68.sha256")) as f:
            self.assertEqual(got, f.read().split()[0])


class Docs(unittest.TestCase):
    def test_layout_md_answers_the_question(self):
        with open(os.path.join(ROOT, "LAYOUT.md"), encoding="utf-8") as f:
            text = f.read()
        for frag in ("D10-14", "D10-18", "data\\", "voices\\", ".env", "app\\data", "mixed", "Not verified"):
            self.assertIn(frag, text, frag)


if __name__ == "__main__":
    unittest.main()
