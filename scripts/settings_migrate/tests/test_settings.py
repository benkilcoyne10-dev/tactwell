import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import settings_migrate as S  # noqa: E402

V1 = {"wake_word": "hey basil", "speech_speed": 120, "voice": "basil-calm", "confirm_timers": False,
      "theme": "dark", "plugin_notes": {"weather": {"units": "F", "added_later": True}}}


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.path = os.path.join(self.t, "settings.json")

    def tearDown(self):
        shutil.rmtree(self.t)

    def put(self, obj_or_text):
        text = obj_or_text if isinstance(obj_or_text, (str, bytes)) else json.dumps(obj_or_text, indent=2)
        with open(self.path, "wb") as f:
            f.write(text if isinstance(text, bytes) else text.encode("utf-8"))
        with open(self.path, "rb") as f:
            return f.read()

    def load(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def files(self):
        return sorted(os.listdir(self.t))


class Steps(Base):
    def test_each_step(self):
        self.assertEqual(S.v1_to_v2({"wake_word": " ok basil "})["wake_words"], ["ok basil"])
        self.assertEqual(S.v1_to_v2({})["wake_words"], ["hey basil"])
        self.assertEqual(S.v2_to_v3({"speech_speed": 150, "voice": "x"})["voice"], {"name": "x", "rate": 1.5})
        self.assertEqual(S.v2_to_v3({})["voice"], {"rate": 1.0})
        v4 = S.v3_to_v4({"confirm_timers": True})["permissions"]
        self.assertFalse(v4["act_without_asking"]["timer"])
        self.assertTrue(v4["act_without_asking"]["light"])
        self.assertEqual(v4["profile"], "custom")
        v4 = S.v3_to_v4({})["permissions"]
        self.assertEqual(v4["profile"], "minimal")
        self.assertTrue(all(v4["act_without_asking"].values()))
        for k in ("confirm_money", "confirm_messages_and_calls", "confirm_after_reading_outside_text",
                  "block_locks", "block_garage", "block_alarm", "block_cameras"):
            self.assertIs(v4[k], True)

    def test_v4_matches_the_minimal_policy_shape(self):
        # same keys as permissions/policy.py's DEFAULTS, so its load_settings would read every one
        perms = S.plan(dict(V1), 1)[0]["permissions"]
        want = {"profile", "act_without_asking", "confirm_messages_and_calls", "confirm_money",
                "confirm_after_reading_outside_text", "block_locks", "block_garage", "block_alarm", "block_cameras"}
        self.assertEqual(set(perms), want)
        self.assertEqual(set(perms["act_without_asking"]), set(S.ACT_ROWS))

    def test_a_step_never_drops_keys(self):
        new, done = S.plan(dict(V1), 1)
        self.assertEqual([d[:2] for d in done], [(1, 2), (2, 3), (3, 4)])
        self.assertEqual(new["theme"], "dark")
        self.assertEqual(new["plugin_notes"], V1["plugin_notes"])
        with_extra = S.plan({"version": 3, "permissions": {"later": 1, "act_without_asking": {"vacuum": False}}}, 3)[0]
        self.assertEqual(with_extra["permissions"]["later"], 1)
        self.assertIs(with_extra["permissions"]["act_without_asking"]["vacuum"], False)


class Files(Base):
    def test_full_migration_with_backup_first(self):
        before = self.put(V1)
        r = S.migrate_file(self.path)
        self.assertEqual((r["from"], r["to"]), (1, 4))
        with open(r["backup"], "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertTrue(r["backup"].endswith("settings.json.v1.bak"))
        new = self.load()
        self.assertEqual(new["version"], 4)
        self.assertEqual(new["wake_words"], ["hey basil"])
        self.assertEqual(new["voice"], {"name": "basil-calm", "rate": 1.2})
        self.assertNotIn("wake_word", new)
        self.assertEqual(self.files(), ["settings.json", "settings.json.v1.bak"])  # no temp file left

    def test_again_does_nothing(self):
        self.put(V1)
        S.migrate_file(self.path)
        with open(self.path, "rb") as f:
            once = f.read()
        r = S.migrate_file(self.path)
        self.assertFalse(r["changed"])
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), once)
        self.assertEqual(len(glob.glob(self.path + ".*")), 1)

    def test_backup_never_overwritten(self):
        self.put(V1)
        with open(self.path + ".v1.bak", "w") as f:
            f.write("older backup")
        r = S.migrate_file(self.path)
        self.assertTrue(r["backup"].endswith(".v1.bak.2"))
        with open(self.path + ".v1.bak") as f:
            self.assertEqual(f.read(), "older backup")

    def test_stop_at_a_version_and_go_on_later(self):
        self.put(V1)
        S.migrate_file(self.path, target=2)
        self.assertEqual(self.load()["version"], 2)
        r = S.migrate_file(self.path)
        self.assertEqual((r["from"], r["to"]), (2, 4))
        self.assertTrue(r["backup"].endswith(".v2.bak"))

    def test_dry_run_writes_nothing(self):
        before = self.put(V1)
        r = S.migrate_file(self.path, dry_run=True)
        self.assertEqual(len(r["steps"]), 3)
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(self.files(), ["settings.json"])

    def test_bom_and_unicode_kept(self):
        self.put(b"\xef\xbb\xbf" + json.dumps({"wake_word": "hé basil", "note": "日本"}, ensure_ascii=False).encode())
        S.migrate_file(self.path)
        new = self.load()
        self.assertEqual((new["wake_words"], new["note"]), (["hé basil"], "日本"))


class BadFiles(Base):
    def check_untouched(self, content, words):
        before = self.put(content)
        mtime = os.stat(self.path).st_mtime_ns
        with self.assertRaises(S.MigrationError) as cm:
            S.migrate_file(self.path)
        msg = str(cm.exception)
        for w in words:
            self.assertIn(w, msg)
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(os.stat(self.path).st_mtime_ns, mtime)
        return msg

    def test_not_json(self):
        self.check_untouched('{"wake_word": "hey",\n  oops', ["isn't valid settings", "line 2", "left as it is"])
        self.assertEqual(self.files(), ["settings.json"])  # no backup for a bad file

    def test_not_an_object(self):
        self.check_untouched("[1, 2]", ["settings section"])

    def test_bad_versions(self):
        for v in ('"2"', "0", "true", "2.5", "-1"):
            self.check_untouched('{"version": %s}' % v, ["whole number"])
        self.check_untouched('{"version": 9}', ["newer Basil", "version 9"])

    def test_not_text(self):
        self.check_untouched(b"\xff\xfe\x00{", ["readable text"])

    def test_a_failing_step_changes_nothing(self):
        msg = self.check_untouched({"version": 2, "speech_speed": "fast"}, ["version 2 to 3", "speech_speed",
                                                                             "Nothing was changed"])
        self.assertNotIn("Traceback", msg)
        self.assertEqual(self.files(), ["settings.json"])  # the plan runs before the backup

    def test_missing_and_bad_target(self):
        with self.assertRaises(S.MigrationError):
            S.migrate_file(os.path.join(self.t, "nope.json"))
        self.put({"version": 3})
        with self.assertRaises(S.MigrationError):
            S.migrate_file(self.path, target=2)
        with self.assertRaises(S.MigrationError):
            S.migrate_file(self.path, target=7)

    def test_save_failure_leaves_old_file_and_backup(self):
        before = self.put(V1)
        real = S._write_new

        def boom(*a, **k):
            raise OSError("disk full")
        S._write_new = boom
        try:
            with self.assertRaises(S.MigrationError) as cm:
                S.migrate_file(self.path)
        finally:
            S._write_new = real
        self.assertIn("backup is at settings.json.v1.bak", str(cm.exception))
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), before)


class Command(Base):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-B", os.path.join(HERE, "settings_migrate.py"), self.path] + list(args),
                              capture_output=True, text=True, timeout=60)

    def test_cli(self):
        self.put(V1)
        out = self.run_cli("--dry-run")
        self.assertEqual(out.returncode, 0)
        self.assertIn("Dry run", out.stdout)
        out = self.run_cli()
        self.assertIn("Backup: settings.json.v1.bak", out.stdout)
        self.assertIn("already at version 4", self.run_cli().stdout)
        self.put("not json")
        out = self.run_cli()
        self.assertEqual(out.returncode, 1)
        self.assertEqual(out.stderr, "")

    def test_example_file(self):
        shutil.copy(os.path.join(HERE, "examples", "settings-v1.json"), self.path)
        S.migrate_file(self.path)
        self.assertEqual(self.load()["version"], 4)


if __name__ == "__main__":
    unittest.main()
