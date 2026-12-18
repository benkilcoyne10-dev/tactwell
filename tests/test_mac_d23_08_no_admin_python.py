"""The Mac test zip sends a Mac without Python to python.org. That installer needs an administrator's name and
password, and the scripts did not say so or what to do without one. Stand-in tools on Linux; not a Mac."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mac_pretend as mp  # noqa: E402


@mp.linux_only
class NoAdminPython(unittest.TestCase):
    def run_script(self, name):
        with tempfile.TemporaryDirectory() as t:
            package = Path(t) / "Tactwell-Mac 2"  # Finder's name for a second copy: a space
            package.mkdir()
            for f in ("Install Tactwell.command", "Test Tactwell.command", "selftest.py"):
                shutil.copyfile(mp.MAC / f, package / f)
            home = Path(t) / mp.HOME_NAME
            (home / "Desktop").mkdir(parents=True)
            tools = Path(t) / "bin"
            tools.mkdir()
            (tools / "open").write_text('#!/bin/bash\nexit 0\n', encoding="utf-8", newline="\n")
            (tools / "open").chmod(0o755)
            env = mp.clean_env({"PATH": f"{tools}{os.pathsep}{os.environ.get('PATH', '')}", "HOME": str(home),
                                "TACTWELL_PYTHON": "/no/such/python", "TACTWELL_TEST_ONLY": "1"})
            done = subprocess.run(["bash", str(package / name)], input=b"\n", capture_output=True, env=env, timeout=60)
            return done.returncode, mp.text(done)

    def test_install_says_an_administrator_is_needed_and_what_else_works(self):
        code, said = self.run_script("Install Tactwell.command")
        self.assertEqual(code, 2)
        self.assertIn("does not have one yet", said)
        self.assertIn("administrator", said)
        self.assertIn("one-line install", said)

    def test_test_says_it_too(self):
        code, said = self.run_script("Test Tactwell.command")
        self.assertEqual(code, 2)
        self.assertIn("administrator", said)
        self.assertIn("one-line install", said)

    def test_read_me_says_it(self):
        self.assertIn("administrator", (mp.MAC / "READ ME FIRST.txt").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
