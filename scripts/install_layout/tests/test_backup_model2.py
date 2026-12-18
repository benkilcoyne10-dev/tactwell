"""Runs the Python twin of backup2.ps1 / restore2.ps1 (D11-29 tests, carried over) on real files in temp folders."""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile


def _can_symlink():
    # Windows needs Developer Mode or admin for os.symlink; skip there rather than error.
    import tempfile as _t
    with _t.TemporaryDirectory() as d:
        try:
            os.symlink(d, os.path.join(d, "probe"))
            return True
        except (OSError, NotImplementedError, AttributeError):
            return False


CAN_SYMLINK = _can_symlink()

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import backup_model2 as bm  # noqa: E402

MAP = os.path.join(ROOT, "backup-map2.json")
KEY_VALUE = "abc" + "123" * 4          # synthetic, built at run time
VOICE = bytes(range(256)) * 4


def write(root, rel, data):
    p = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))


def read(root, rel):
    with open(os.path.join(root, *rel.split("/")), "rb") as f:
        return f.read()


def fake_install(root, version="0.2.0", data=True):
    write(root, "app/VERSION", version + "\n")
    write(root, "app/main.py", "print('code, never backed up')\n")
    if not data:
        return
    write(root, ".env", "# settings\nMODEL=llama3.2\nCLOUD_API_" + "KEY=" + KEY_VALUE + "\nDAILY_CAP=2\n")
    write(root, "data/settings.json", '{"wake": "hey", "theme": "dark"}')
    write(root, "data/memory/m1.json", '{"note": "likes tea"}')
    write(root, "data/memory/sub/m2.json", '{"note": "dog is called Pixel"}')
    write(root, "data/reminders/r.json", '[{"at": "2026-12-11T09:00", "text": "water plants"}]')
    write(root, "voices/profile.bin", VOICE)
    write(root, "data/logs/app.log", "not user data in the map\n")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bk-")
        self.old = os.path.join(self.tmp, "old")
        self.new = os.path.join(self.tmp, "new")
        self.out = os.path.join(self.tmp, "out")
        fake_install(self.old)
        fake_install(self.new, data=False)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self, **kw):
        code, lines = bm.backup(self.old, self.out, MAP, stamp="20261210-090000", **kw)
        return code, lines, os.path.join(self.out, "user-data-backup-20261210-090000.zip")

    def files_in(self, root):
        found = []
        for dp, dn, fn in os.walk(root):
            for f in fn:
                found.append(os.path.relpath(os.path.join(dp, f), root).replace(os.sep, "/"))
        return sorted(found)

    def reseal(self, zpath):
        """Rewrites the .sha256 file so only the inside checks can catch a change."""
        with open(zpath, "rb") as f:
            s = bm.sha(f.read())
        with open(zpath + ".sha256", "w") as f:
            f.write("%s  %s\n" % (s, os.path.basename(zpath)))

    def craft(self, entries, manifest_files=None, version="0.2.0"):
        """A zip written by hand, to test what restore refuses."""
        zpath = os.path.join(self.out, "crafted.zip")
        os.makedirs(self.out, exist_ok=True)
        if manifest_files is None:
            manifest_files = [{"path": n[len("files/"):], "category": "memory", "size": len(d), "sha256": bm.sha(d)}
                              for n, d in entries if n.startswith("files/")]
        m = {"format": 1, "kind": "user-data-backup", "app_version": version, "created": "x", "categories": [],
             "keys_included": False, "left_out": [], "files": manifest_files}
        with zipfile.ZipFile(zpath, "w") as z:
            z.writestr("manifest.json", json.dumps(m))
            for n, d in entries:
                z.writestr(n, d)
        self.reseal(zpath)
        return zpath


class Backup(Base):
    def test_one_zip_with_manifest_and_checksum(self):
        code, lines, z = self.make(created="2026-12-10T15:00:00Z")
        self.assertEqual(code, bm.B_OK, lines)
        self.assertTrue(os.path.isfile(z + ".sha256"))
        with open(z + ".sha256") as f:
            hexsum, name = f.read().split()
        self.assertEqual(name, os.path.basename(z))
        self.assertEqual(hexsum, bm.sha(read(self.out, os.path.basename(z))))
        with zipfile.ZipFile(z) as zf:
            names = zf.namelist()
            m = json.loads(zf.read("manifest.json"))
        self.assertEqual(names[0], "manifest.json")
        self.assertTrue(all(n == "manifest.json" or n.startswith("files/") for n in names))
        self.assertFalse(any("\\" in n for n in names))
        self.assertEqual(m["format"], 1)
        self.assertEqual(m["app_version"], "0.2.0")
        self.assertEqual(m["created"], "2026-12-10T15:00:00Z")
        self.assertEqual(m["categories"], ["settings", "memory", "reminders", "voices"])
        paths = [f["path"] for f in m["files"]]
        self.assertEqual(paths, [".env", "data/memory/m1.json", "data/memory/sub/m2.json", "data/reminders/r.json",
                                 "data/settings.json", "voices/profile.bin"])
        self.assertEqual({f["category"] for f in m["files"]}, {"settings", "memory", "reminders", "voices"})
        self.assertNotIn("app/main.py", paths)
        self.assertNotIn("data/logs/app.log", paths)

    def test_key_values_left_out_by_default(self):
        code, lines, z = self.make()
        with zipfile.ZipFile(z) as zf:
            env = zf.read("files/.env").decode()
            m = json.loads(zf.read("manifest.json"))
        self.assertNotIn(KEY_VALUE, env)
        self.assertIn("CLOUD_API_" + "KEY=\n", env)
        self.assertIn("MODEL=llama3.2", env)
        self.assertEqual(m["left_out"], ["CLOUD_API_" + "KEY"])
        self.assertFalse(m["keys_included"])
        self.assertIn(bm.MSG_LEFT_OUT % ("CLOUD_API_" + "KEY"), lines)
        self.assertNotIn(KEY_VALUE, read(self.out, os.path.basename(z)).decode("latin-1"))

    def test_include_keys_keeps_them_and_warns(self):
        code, lines, z = self.make(include_keys=True)
        with zipfile.ZipFile(z) as zf:
            self.assertIn(KEY_VALUE, zf.read("files/.env").decode())
            self.assertTrue(json.loads(zf.read("manifest.json"))["keys_included"])
        self.assertIn(bm.MSG_KEYS_IN, lines)

    def test_never_overwrites(self):
        self.make()
        z = os.path.join(self.out, "user-data-backup-20261210-090000.zip")
        before = read(self.out, os.path.basename(z))
        code, lines, _ = self.make()
        self.assertEqual(code, bm.B_EXISTS)
        self.assertEqual(before, read(self.out, os.path.basename(z)))
        self.assertNotIn("user-data-backup-20261210-090000.zip.partial", os.listdir(self.out))

    def test_refuses_while_running_and_saves_nothing(self):
        code, lines, _ = self.make(running=True)
        self.assertEqual(code, bm.B_RUNNING)
        self.assertFalse(os.path.exists(self.out))

    def test_no_version_and_nothing_to_back_up(self):
        os.remove(os.path.join(self.old, "app", "VERSION"))
        self.assertEqual(self.make()[0], bm.B_BAD_MAP)
        code, lines = bm.backup(self.new, self.out, MAP)
        self.assertEqual(code, bm.B_NOTHING)
        self.assertEqual(lines[-1], bm.MSG_NOTHING)

    @unittest.skipUnless(CAN_SYMLINK, "symlinks not allowed here")
    def test_links_are_skipped_not_followed(self):
        outside = os.path.join(self.tmp, "outside")
        write(outside, "secret.txt", "outside the install")
        os.symlink(outside, os.path.join(self.old, "data", "memory", "elsewhere"))
        os.symlink(os.path.join(outside, "secret.txt"), os.path.join(self.old, "data", "reminders", "s.txt"))
        code, lines, z = self.make()
        self.assertEqual(code, bm.B_OK)
        self.assertIn(bm.MSG_SKIP_LINK % "data/memory/elsewhere", lines)
        self.assertIn(bm.MSG_SKIP_LINK % "data/reminders/s.txt", lines)
        with zipfile.ZipFile(z) as zf:
            self.assertFalse(any("secret" in n or "elsewhere" in n or "s.txt" in n for n in zf.namelist()))


class Restore(Base):
    def test_round_trip_into_fresh_install(self):
        _, _, z = self.make()
        code, lines = bm.restore(z, self.new, MAP, stamp="20261210-091500")
        self.assertEqual(code, bm.R_OK, lines)
        for rel in ("data/settings.json", "data/memory/m1.json", "data/memory/sub/m2.json", "data/reminders/r.json",
                    "voices/profile.bin"):
            self.assertEqual(read(self.old, rel), read(self.new, rel), rel)
        env = read(self.new, ".env").decode()
        self.assertIn("MODEL=llama3.2", env)
        self.assertNotIn(KEY_VALUE, env)
        self.assertIn(bm.MSG_ENV_LEFT % ("CLOUD_API_" + "KEY"), lines)
        report = read(self.new, "restore-report-20261210-091500.txt").decode()
        self.assertIn("Restored 6 file(s); 0 already matched; 0 failed.", report)
        self.assertIn("restored file  voices/profile.bin  1024 bytes", report)
        self.assertNotIn(self.tmp, report)
        self.assertNotIn(KEY_VALUE, report)
        self.assertFalse([f for f in self.files_in(self.new) if f.endswith(".restore-tmp")])

    def test_version_mismatch_refused_unless_flag(self):
        _, _, z = self.make()
        write(self.new, "app/VERSION", "0.3.0\n")
        before = self.files_in(self.new)
        code, lines = bm.restore(z, self.new, MAP)
        self.assertEqual(code, bm.R_VERSION)
        self.assertEqual(lines, [bm.MSG_MISMATCH % ("0.2.0", "0.3.0")])
        self.assertEqual(before, self.files_in(self.new))
        code, lines = bm.restore(z, self.new, MAP, allow_version_mismatch=True)
        self.assertEqual(code, bm.R_OK, lines)
        self.assertIn(bm.MSG_MISMATCH_OK % ("0.2.0", "0.3.0"), lines)
        self.assertEqual(read(self.old, "voices/profile.bin"), read(self.new, "voices/profile.bin"))

    def test_checksum_file_must_match(self):
        _, _, z = self.make()
        with open(z, "ab") as f:
            f.write(b"x")
        code, lines = bm.restore(z, self.new, MAP)
        self.assertEqual((code, lines), (bm.R_DAMAGED, [bm.MSG_SUM_BAD]))

    def test_missing_files_and_not_an_install(self):
        _, _, z = self.make()
        self.assertEqual(bm.restore(z + "x", self.new, MAP)[0], bm.R_MISSING)
        os.rename(z + ".sha256", z + ".keep")
        self.assertEqual(bm.restore(z, self.new, MAP), (bm.R_MISSING, [bm.MSG_NO_SUM % (z + ".sha256")]))
        os.rename(z + ".keep", z + ".sha256")
        os.remove(os.path.join(self.new, "app", "VERSION"))
        self.assertEqual(bm.restore(z, self.new, MAP), (bm.R_MISSING, [bm.MSG_NOT_INSTALL]))

    def test_changed_file_inside_is_caught_even_with_a_new_checksum_file(self):
        _, _, z = self.make()
        with zipfile.ZipFile(z) as zf:
            items = [(n, zf.read(n)) for n in zf.namelist()]
        with zipfile.ZipFile(z, "w") as zf:
            for n, d in items:
                zf.writestr(n, d.replace(b"tea", b"TEA") if n.endswith("m1.json") else d)
        self.reseal(z)
        code, lines = bm.restore(z, self.new, MAP)
        self.assertEqual(code, bm.R_DAMAGED)
        self.assertEqual(lines, [bm.MSG_DAMAGED % "checksum mismatch: data/memory/m1.json"])
        self.assertFalse(os.path.exists(os.path.join(self.new, "data")))

    def test_unsafe_paths_refused(self):
        for bad in ("files/../evil.txt", "files//etc/x", "files/C:/x", "files/data\\memory\\x", "files/./x",
                    "other/x", "files/data/memory/"):
            z = self.craft([(bad, b"x")], manifest_files=[])
            code, lines = bm.restore(z, self.new, MAP)
            self.assertEqual(code, bm.R_DAMAGED, bad)
            if os.sep == "\\" and "\\" in bad:
                # Windows zipfile stores the name with "/" (files/data/memory/x), so the manifest check refuses it first.
                self.assertEqual(lines, [bm.MSG_DAMAGED % "manifest and zip disagree: data/memory/x"], bad)
                continue
            self.assertEqual(lines, [bm.MSG_UNSAFE % bad], bad)
        self.assertEqual(self.files_in(self.new), ["app/VERSION", "app/main.py"])

    def test_outside_the_map_refused(self):
        z = self.craft([("files/app/main.py", b"print('replaced')\n")])
        code, lines = bm.restore(z, self.new, MAP)
        self.assertEqual((code, lines), (bm.R_DAMAGED, [bm.MSG_UNSAFE % "app/main.py"]))
        self.assertEqual(read(self.new, "app/main.py"), b"print('code, never backed up')\n")

    def test_manifest_and_zip_must_agree(self):
        z = self.craft([("files/data/memory/a.json", b"{}")], manifest_files=[])
        self.assertEqual(bm.restore(z, self.new, MAP)[1], [bm.MSG_DAMAGED % "manifest and zip disagree: data/memory/a.json"])
        z = self.craft([("files/data/memory/a.json", b"{}")],
                       manifest_files=[{"path": "data/memory/a.json", "size": 99, "sha256": bm.sha(b"{}")}])
        self.assertEqual(bm.restore(z, self.new, MAP)[1], [bm.MSG_DAMAGED % "wrong size: data/memory/a.json"])
        z = self.craft([("files/data/memory/a.json", b"{}")],
                       manifest_files=[{"path": "data/memory/a.json", "size": 2, "sha256": bm.sha(b"{}")}] * 2)
        self.assertEqual(bm.restore(z, self.new, MAP)[1], [bm.MSG_DAMAGED % "listed twice: data/memory/a.json"])
        with open(os.path.join(self.out, "plain.zip"), "wb") as f:
            f.write(b"not a zip at all")
        self.reseal(os.path.join(self.out, "plain.zip"))
        self.assertEqual(bm.restore(os.path.join(self.out, "plain.zip"), self.new, MAP)[0], bm.R_DAMAGED)

    def test_refuses_to_overwrite_different_user_data(self):
        _, _, z = self.make()
        write(self.new, "data/memory/m1.json", '{"note": "already here"}')
        code, lines = bm.restore(z, self.new, MAP)
        self.assertEqual(code, bm.R_NOT_FRESH)
        self.assertEqual(lines, [bm.MSG_NOT_FRESH % "data/memory/m1.json"])
        self.assertEqual(read(self.new, "data/memory/m1.json"), b'{"note": "already here"}')
        self.assertFalse(os.path.exists(os.path.join(self.new, "voices")))

    def test_identical_file_counts_as_already_matched(self):
        _, _, z = self.make()
        write(self.new, "data/settings.json", read(self.old, "data/settings.json"))
        code, lines = bm.restore(z, self.new, MAP)
        self.assertEqual(code, bm.R_OK)
        self.assertIn("Restored 5 file(s); 1 already matched; 0 failed.", lines)

    def test_env_merge_fills_gaps_and_keeps_existing_values(self):
        _, _, z = self.make(include_keys=True)
        write(self.new, ".env", "MODEL=\r\nCLOUD_API_" + "KEY=mine\r\n")
        code, lines = bm.restore(z, self.new, MAP)
        self.assertEqual(code, bm.R_OK, lines)
        env = read(self.new, ".env").decode()
        self.assertEqual(env, "MODEL=llama3.2\r\nCLOUD_API_" + "KEY=mine\r\nDAILY_CAP=2\r\n")

    def test_refuses_while_running(self):
        _, _, z = self.make()
        self.assertEqual(bm.restore(z, self.new, MAP, running=True)[0], bm.R_RUNNING)
        self.assertEqual(self.files_in(self.new), ["app/VERSION", "app/main.py"])

    @unittest.skipUnless(CAN_SYMLINK, "symlinks not allowed here")
    def test_link_in_target_refused(self):
        _, _, z = self.make()
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        os.makedirs(os.path.join(self.new, "data"))
        os.symlink(outside, os.path.join(self.new, "data", "memory"))
        code, lines = bm.restore(z, self.new, MAP)
        self.assertEqual(code, bm.R_DAMAGED)
        self.assertEqual(os.listdir(outside), [])


class Env(unittest.TestCase):
    def test_blanking_rules(self):
        with open(MAP, encoding="utf-8") as f:
            names = json.load(f)["secret_names"]
        text = ("# comment with KEY=keep\r\nexport GITHUB_TO" + "KEN=" + KEY_VALUE + "\r\nPORT=1\r\n"
                "EMPTY_SECRET=\r\nhf_password = " + KEY_VALUE + "\r\nMODEL=llama3.2")
        out, left = bm.blank_keys(text, names)
        self.assertEqual(out, "# comment with KEY=keep\r\nexport GITHUB_TO" + "KEN=\r\nPORT=1\r\nEMPTY_SECRET=\r\n"
                              "hf_password=\r\nMODEL=llama3.2")
        self.assertEqual(left, ["GITHUB_TO" + "KEN", "hf_password"])

    def test_merge_never_changes_a_set_value(self):
        new, done = bm.merge_env("A=1\nB=\n", "A=2\nB=3\nC=4\nD=\n")
        self.assertEqual((new, done), ("A=1\nB=3\nC=4\n", ["B", "C"]))


class Map(unittest.TestCase):
    def test_map_covers_the_four_kinds_and_is_safe(self):
        m = bm.load_map(MAP)
        self.assertEqual([c["id"] for c in m["categories"]], ["settings", "memory", "reminders", "voices"])
        self.assertEqual(m["version_file"], "app/VERSION")
        self.assertIsNone(bm.allowed("app/main.py", m))
        self.assertEqual(bm.allowed("data/memoryx/a", m), None)
        self.assertEqual(bm.allowed("data/memory/a", m), "memory")

    def test_unsafe_map_rejected(self):
        d = tempfile.mkdtemp()
        try:
            for bad in ("../x", "/abs", "C:/x", "a\\b", "a//b"):
                p = os.path.join(d, "m.json")
                with open(p, "w") as f:
                    json.dump({"version_file": "app/VERSION", "secret_names": "KEY",
                               "categories": [{"id": "x", "paths": [bad]}]}, f)
                with self.assertRaises(ValueError):
                    bm.load_map(p)
        finally:
            shutil.rmtree(d)


if __name__ == "__main__":
    unittest.main()
