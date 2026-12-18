"""install.sh checked the download with shasum only, a Perl script. If shasum does not run, the download was called
damaged. Now openssl is the second way, and if neither runs it says the check could not be made. Pretend Mac."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mac_pretend as mp  # noqa: E402


@mp.linux_only
class ChecksumTool(unittest.TestCase):
    def test_openssl_checks_it_when_shasum_does_not_run(self):
        with tempfile.TemporaryDirectory() as t:
            mac = mp.PretendMac(Path(t))
            try:
                done = mac.install(FAKE_SHASUM_BROKEN="1", TACTWELL_NO_OPEN="1")
                self.assertEqual(done.returncode, 0, mp.text(done))
            finally:
                mac.stop()

    def test_no_checker_is_not_called_a_damaged_download(self):
        with tempfile.TemporaryDirectory() as t:
            mac = mp.PretendMac(Path(t))
            done = mac.install(FAKE_SHASUM_BROKEN="1", FAKE_OPENSSL_BROKEN="1")
            self.assertEqual(done.returncode, 1)
            self.assertIn("could not check the download", mp.text(done))
            self.assertNotIn("damaged", mp.text(done))
            self.assertFalse((mac.root / "python").exists())

    def test_a_wrong_file_is_still_refused_by_the_second_checker(self):
        with tempfile.TemporaryDirectory() as t:
            mac = mp.PretendMac(Path(t))
            sh = mac.install_sh.read_text(encoding="utf-8")
            lines = [("SHA_ARM64=\"" + "0" * 64 + "\"") if s.startswith("SHA_ARM64=") else s for s in sh.split("\n")]
            mac.install_sh.write_text("\n".join(lines), encoding="utf-8", newline="\n")
            done = mac.install(FAKE_SHASUM_BROKEN="1")
            self.assertEqual(done.returncode, 1)
            self.assertIn("damaged or not the real Tactwell file", mp.text(done))


if __name__ == "__main__":
    unittest.main()
