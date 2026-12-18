"""start.sh used plain python3. On a Mac that is Apple's Python 3.9 (or only a prompt to install developer tools),
older than the 3.10 Tactwell needs: pip failed, and the .venv it left kept failing after a newer Python was
installed. Stand-in Pythons on Linux, in a folder with a space and an accent; not a Mac."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mac_pretend as mp  # noqa: E402


@mp.linux_only
class StartShPython(unittest.TestCase):
    def test_only_an_old_python_is_said_plainly_and_no_venv_is_made(self):
        with tempfile.TemporaryDirectory() as t:
            box = mp.PretendDevBox(Path(t), {"python3": "3.9"})
            done = box.run()
            self.assertEqual(done.returncode, 1)
            self.assertIn("needs Python 3.10 or newer", mp.text(done))
            self.assertFalse((box.dir / ".venv").exists())

    def test_a_newer_python_is_picked_over_python3(self):
        with tempfile.TemporaryDirectory() as t:
            box = mp.PretendDevBox(Path(t), {"python3": "3.9", "python3.12": "3.12"})
            done = box.run()
            self.assertEqual(done.returncode, 0, mp.text(done))
            self.assertIn("basil serve ran with Python 3.12", mp.text(done))

    def test_an_old_venv_left_behind_is_named(self):
        with tempfile.TemporaryDirectory() as t:
            box = mp.PretendDevBox(Path(t), {"python3": "3.9", "python3.12": "3.12"})
            venv = box.dir / ".venv" / "bin"
            venv.mkdir(parents=True)
            (venv / "python").write_text(mp.fake_python("3.9"), encoding="utf-8", newline="\n")
            (venv / "python").chmod(0o755)
            (venv / "activate").write_text(f'PATH="{venv}:$PATH"\n', encoding="utf-8")
            done = box.run()
            self.assertEqual(done.returncode, 1)
            self.assertIn("Delete the .venv folder", mp.text(done))


if __name__ == "__main__":
    unittest.main()
