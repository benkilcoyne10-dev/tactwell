import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import releasecheck as RC  # noqa: E402


def fake_key():
    # built at run time so this test file itself doesn't look like it holds a key
    return "sk-" + "ant-" + "api03-" + "Q7" * 45


def make_source(root):
    os.makedirs(os.path.join(root, "app", "static"))
    files = {"app/__init__.py": "VERSION = '0.1.0'\n", "app/main.py": "def main():\n    return 0\n",
             "app/static/style.css": "body { margin: 0; }\n", "README.md": "# Demo release\n\nRun it.\n",
             "requirements.lock": "# nothing pinned in the demo\n"}
    for rel, text in files.items():
        with open(os.path.join(root, rel), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    return root


class ReleaseCheck(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.src = make_source(os.path.join(self.t, "src"))
        self.zip = os.path.join(self.t, "app-0.1.0.zip")
        RC.RZ.build(self.src, self.zip, prefix="app-0.1.0")

    def tearDown(self):
        shutil.rmtree(self.t)

    def test_clean_zip_is_ok(self):
        code, line = RC.check(self.zip)
        self.assertEqual(code, 0, line)
        self.assertTrue(line.startswith("ok: app-0.1.0.zip, 6 files"), line)

    def test_clean_zip_rebuilds_to_same_bytes(self):
        code, line = RC.check(self.zip, source=self.src)
        self.assertEqual(code, 0, line)
        self.assertIn("rebuilds to the same bytes", line)

    def test_stored_zip_rebuilds_too(self):
        z2 = os.path.join(self.t, "stored.zip")
        RC.RZ.build(self.src, z2, store=True)
        self.assertEqual(RC.check(z2, source=self.src)[0], 0)

    def test_planted_secret(self):
        with open(os.path.join(self.src, "app", "settings.py"), "w") as f:
            f.write("API_KEY = '%s'\n" % fake_key())
        z = os.path.join(self.t, "leaky.zip")
        RC.RZ.build(self.src, z, prefix="app-0.1.0")
        code, line = RC.check(z)
        self.assertEqual(code, 1, line)
        self.assertTrue(line.startswith("problem: leaky.zip: app-0.1.0/app/settings.py:1:"), line)
        self.assertIn("key", line.lower())
        self.assertNotIn(fake_key(), line)
        self.assertNotIn("Q7Q7Q7", line)

    def test_planted_env_file_and_count(self):
        with open(os.path.join(self.src, ".env"), "w") as f:
            f.write("TOKEN=%s\n" % fake_key())
        z = os.path.join(self.t, "env.zip")
        RC.RZ.build(self.src, z)
        code, line = RC.check(z)
        self.assertEqual(code, 1)
        self.assertIn("more)", line)

    def test_manifest_mismatch(self):
        with zipfile.ZipFile(self.zip, "a") as z:
            z.writestr("app-0.1.0/extra.txt", "sneaked in\n")
        code, line = RC.check(self.zip)
        self.assertEqual(code, 1)
        self.assertIn("extra.txt is in the zip but not the manifest", line)

    def test_missing_checksum_file(self):
        os.remove(self.zip + ".sha256")
        code, line = RC.check(self.zip)
        self.assertEqual(code, 1)
        self.assertIn("app-0.1.0.zip.sha256 is missing", line)

    def test_source_changed_since_build(self):
        with open(os.path.join(self.src, "app", "main.py"), "a") as f:
            f.write("# changed after the build\n")
        code, line = RC.check(self.zip, source=self.src)
        self.assertEqual(code, 1)
        self.assertIn("doesn't rebuild to the same bytes", line)
        self.assertIn("changed: app-0.1.0/app/main.py", line)

    def test_cant_check(self):
        notzip = os.path.join(self.t, "x.zip")
        with open(notzip, "w") as f:
            f.write("not a zip")
        self.assertEqual(RC.check(notzip)[0], 2)
        self.assertEqual(RC.check(os.path.join(self.t, "missing.zip"))[0], 2)
        empty = os.path.join(self.t, "empty.zip")
        with zipfile.ZipFile(empty, "w"):
            pass
        code, line = RC.check(empty)
        self.assertEqual(code, 2, line)

    def test_always_one_line_from_the_command(self):
        for args, want in (([self.zip], 0), ([self.zip, "--source", self.src], 0),
                           ([os.path.join(self.t, "missing.zip")], 2)):
            out = subprocess.run([sys.executable, "-B", os.path.join(HERE, "releasecheck.py")] + args,
                                 capture_output=True, text=True, timeout=60)
            self.assertEqual(out.returncode, want, out.stdout + out.stderr)
            self.assertEqual(len(out.stdout.strip().splitlines()), 1, out.stdout)
            self.assertEqual(out.stderr, "")

    def test_nothing_written_beside_the_zip(self):
        before = sorted(os.listdir(self.t))
        RC.check(self.zip, source=self.src)
        self.assertEqual(sorted(os.listdir(self.t)), before)

    def test_allow_list_for_sandbox_account(self):
        # Q106 flags the Windows Sandbox account name that Q140's zip_check allows; --allow clears it
        with open(os.path.join(self.src, "app", "paths.py"), "w") as f:
            f.write('OK = ["C:\\\\Users\\\\" + "WDAGUtilityAccount"]\n'.replace('" + "', ""))
        z = os.path.join(self.t, "sandbox.zip")
        RC.RZ.build(self.src, z)
        self.assertEqual(RC.check(z)[0], 1)
        self.assertEqual(RC.check(z, allow=os.path.join(HERE, "allow-example.txt"))[0], 0)

    def test_copies_unchanged(self):
        want = {"q106/release_scan.py": "7503c93f0ec71f44b61013a070fc93592c4e2a1654d31437f8d08d5278eea4f5",
                "q124/release_scan.py": "06fd6ba629efb569868ecae14813036221deed065e85e2841b2b91f87d137359",
                "q124/repro_zip.py": "1456ab0219f8d1c806c1ca62137f3336e3ba238de5ae20168bb78b089d0fdbe6",
                "q124/zip_check.py": "e7550164c7ce24b20eeff3df524a33a9ea9b1b595c10be6769b7697beefe2c91"}
        for f, h in want.items():
            with open(os.path.join(HERE, f), "rb") as fh:
                self.assertEqual(hashlib.sha256(fh.read()).hexdigest(), h, f)


if __name__ == "__main__":
    unittest.main()
