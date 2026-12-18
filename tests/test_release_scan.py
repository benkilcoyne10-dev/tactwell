"""Tests for release_scan.py. Every planted secret is built from pieces at run time, so this package itself
scans clean, and every value is made up."""
import io
import os
import re
import shutil
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import release_scan as R  # noqa: E402

J = "".join
PLANTED = {
    "private key": J(["-----BEGIN ", "OPENSSH PRIVATE", " KEY-----"]),
    "API key": J(["sk-", "ant-", "api03-", "Zq7Lm2Xc9Vb4Nn8Kk1Jj5Hh0"]),
    "AWS key": J(["AKIA", "Z7Q2W8E4R6T1Y3U5"]),
    "GitHub token": J(["ghp_", "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"]),
    "Slack token": J(["xoxb-", "1234567890-abcdefghij"]),
    "JWT": J(["eyJ", "hbGciOiJIUzI1NiJ9", ".eyJ", "zdWIiOiIxMjM0NTYifQ", ".", "c2lnbmF0dXJlLXg5"]),
    "secret value": J(["api_key = '", "q8W3e7R2t6Y1", "'"]),
    "email": J(["sam.rivera", "@", "mailbox-demo.net"]),
    "phone": J(["(715) ", "382-", "4471"]),
    "street address": J(["4127 ", "Birchwood ", "Ave"]),
    "home path": J(["C:\\", "Users\\", "srivera\\", "AppData"]),
}


class Tmp(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.rel = os.path.join(self.d, "release")
        os.makedirs(self.rel)

    def put(self, name, data):
        p = os.path.join(self.rel, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb" if isinstance(data, bytes) else "w", **({} if isinstance(data, bytes) else
                                                                     {"encoding": "utf-8"})) as f:
            f.write(data)
        return p

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = R.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def zip_of(self, files, name="release.zip"):
        p = os.path.join(self.d, name)
        with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
            for n, data in files.items():
                z.writestr(n, data)
        return p


class Finds(Tmp):
    def test_each_kind_found_in_a_folder_and_never_printed(self):
        for kind, value in PLANTED.items():
            with self.subTest(kind=kind):
                shutil.rmtree(self.rel)
                os.makedirs(self.rel)
                self.put("README.md", "# Notes\n\nfine line\n")
                self.put("src/app.py", f"x = 1\n# {value}\n")
                code, out, _ = self.cli(self.rel)
                self.assertEqual(code, 1, out)
                self.assertIn(f"{os.path.join('src', 'app.py')}:2: {kind}", out)
                core = re.sub(r"^(api_key = ')|'$", "", value)
                self.assertNotIn(core, out)
                self.assertNotIn(core[2:-2], out)

    def test_same_in_a_zip_and_a_zip_inside_it(self):
        inner = io.BytesIO()
        with zipfile.ZipFile(inner, "w") as z:
            z.writestr("deep/config.txt", PLANTED["AWS key"] + "\n")
        p = self.zip_of({"app/a.py": "ok\n", "app/vendor.zip": inner.getvalue(),
                         "app/b.txt": "line\n" + PLANTED["email"] + "\n"})
        code, out, _ = self.cli(p)
        self.assertEqual(code, 1)
        self.assertIn("app/b.txt:2: email", out)
        self.assertIn("app/vendor.zip!deep/config.txt:1: AWS key", out)

    def test_utf16_text_scanned(self):
        self.put("notes.txt", ("hello\n" + PLANTED["email"] + "\n").encode("utf-16"))
        self.assertIn("notes.txt:2: email", self.cli(self.rel)[1])

    def test_file_kinds_by_name_and_content(self):
        self.put(".env", "A=1\n")
        self.put(".env.example", "KEY=\n")
        self.put("data/app.db", b"x")
        self.put("data/cache.bin", b"SQLite format 3\0" + b"\0" * 100)
        self.put("keys/id_ed25519", b"x")
        self.put("keys/id_ed25519.pub", b"ssh-ed25519 AAAA")
        self.put(".npmrc", "registry=x\n")
        self.put(".bash_history", "ls\n")
        os.makedirs(os.path.join(self.rel, ".git", "objects"))
        self.put(".git/HEAD", "ref: x\n")
        code, out, _ = self.cli(self.rel)
        self.assertEqual(code, 1)
        for want in (".env:0: env file", "app.db:0: database file", "cache.bin:0: database file",
                     "id_ed25519:0: key file", ".npmrc:0: credentials file", ".bash_history:0: history file",
                     ".git:0: git folder"):
            self.assertIn(want, out)
        self.assertNotIn(".env.example", out)
        self.assertNotIn("id_ed25519.pub", out)
        self.assertNotIn("HEAD", out)                       # the .git folder is reported once, not walked

    def test_recorded_bench_replies_are_a_hit_by_name(self):
        self.put("evals/voice_bench/after-run.json", "{}")
        self.put("evals/voice_bench/README.md", "how to run it\n")
        code, out, _ = self.cli(self.rel)
        self.assertEqual(code, 1)
        self.assertIn("after-run.json:0: recorded bench replies", out)
        self.assertNotIn("README.md", out)

    def test_links_reported(self):
        target = self.put("real.txt", "fine\n")
        try:
            os.symlink(target, os.path.join(self.rel, "link.txt"))
        except (OSError, NotImplementedError):
            self.skipTest("links not available here")
        self.assertIn("link.txt:0: link", self.cli(self.rel)[1])


class NotRead(Tmp):
    def test_what_was_not_opened_is_named_and_never_called_clean(self):
        deep = b"x = 1\n"
        for i in range(3):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("a.txt" if i == 0 else "in.zip", deep)
            deep = buf.getvalue()
        self.put("deep.zip", deep)
        self.put("data.gz", b"\x1f\x8b\x08\x00\x00\x00")
        code, out, _ = self.cli(self.rel)
        self.assertEqual(code, 0, out)
        self.assertIn("nested too deep", out)
        self.assertIn("data.gz: binary, contents not read", out)
        self.assertNotIn(", clean", out)


class DenyWords(Tmp):
    def test_deny_words_matched_whole_and_masked(self):
        deny = os.path.join(self.d, "deny.txt")
        with open(deny, "w", encoding="utf-8") as f:
            f.write("# my private list\nRivera\nBirch Hollow Farm\n")
        self.put("a.md", "Thanks to the rivera family.\nArriverai is a word part, not a hit.\n")
        self.put("rivera-notes.txt", "fine\n")
        self.put("b.md", "Stay at birch hollow farm.\n")
        code, out, _ = self.cli(self.rel, "--deny", deny)
        self.assertEqual(code, 1)
        self.assertIn("a.md:1: deny word: *** (6 chars)", out)
        self.assertNotIn("a.md:2", out)
        self.assertIn("b.md:1: deny word", out)
        self.assertIn("rivera-notes.txt:0: deny word in file name", out)
        self.assertNotIn("Rivera", out.replace("rivera-notes.txt", ""))

    def test_deny_file_inside_the_release_is_a_hit(self):
        deny = self.put("private/deny.txt", "Zorblax\n")
        self.put("a.md", "clean\n")
        code, out, err = self.cli(self.rel, "--deny", deny)
        self.assertEqual(code, 1)
        self.assertIn("deny file shipped", out)
        self.assertIn("inside the folder", err)


class NotHits(Tmp):
    def test_made_up_and_generic_values_pass(self):
        self.put("docs.md", "\n".join([
            "Write to help@example.com or noreply@demo.test.",
            "Call 555-0142 or (715) 555-0199.",
            "Install to /home/user/app or C:\\Users\\<user>\\AppData or %USERPROFILE%.",
            "password = 'changeme'", "token: '${TOKEN}'", "api_key = 'your-key-here'",
            "Version 1.2.3, released 2026-12-03, build 20261203.", "Room 12 has 3 lights.",
        ]) + "\n")
        code, out, _ = self.cli(self.rel)
        self.assertEqual(code, 0, out)
        self.assertIn("clean", out)

    def test_allow_file(self):
        self.put("a.md", "Contact " + PLANTED["email"] + "\n")
        allow = os.path.join(self.d, "allow.txt")
        with open(allow, "w", encoding="utf-8") as f:
            f.write(PLANTED["email"] + "\n")
        self.assertEqual(self.cli(self.rel, "--allow", allow)[0], 0)

    def test_routes_and_urls_are_not_home_folders_or_secrets(self):
        self.put("app.ts", 'fetch("/api/home/layout"); // see hud/research/home/notes.md\n'
                           'TOKEN = "https://accounts.example-auth.net/api/token"\n')
        self.assertEqual(self.cli(self.rel)[0], 0)
        self.put("run.md", "Logs are in " + J(["/home/", "srivera", "/app"]) + "\n")
        code, out, _ = self.cli(self.rel)
        self.assertEqual(code, 1)
        self.assertIn("run.md:1: home path", out)

    def test_license_texts_keep_their_author_emails_but_nothing_else(self):
        self.put("LICENSES/some-lib.txt", "Copyright Sam <" + PLANTED["email"] + ">\n")
        self.put("NOTICE.md", "Thanks to " + PLANTED["email"] + "\n")
        self.assertEqual(self.cli(self.rel)[0], 0)
        self.put("LICENSES/other.txt", PLANTED["API key"] + "\n")
        self.put("basil/license.py", "OWNER = '" + PLANTED["email"] + "'\n")
        code, out, _ = self.cli(self.rel)
        self.assertIn(f"{os.path.join('LICENSES', 'other.txt')}:1: API key", out)
        self.assertIn(f"{os.path.join('basil', 'license.py')}:1: email", out)

    def test_the_allow_file_beside_the_script_is_read_by_default_and_holds_only_made_up_values(self):
        self.assertTrue(os.path.exists(R.DEFAULT_ALLOW))
        with open(R.DEFAULT_ALLOW, encoding="utf-8") as f:
            words = [w.strip() for w in f if w.strip() and not w.startswith("#")]
        self.put("a.md", "Meet at " + words[0] + "\n")
        self.assertEqual(self.cli(self.rel)[0], 0)
        for w in words:                                  # nothing on the list is itself a planted-style real value
            self.assertNotIn(w, PLANTED.values())


class Errors(Tmp):
    def test_cannot_scan_is_exit_2_never_clean(self):
        self.assertEqual(self.cli(os.path.join(self.d, "missing"))[0], 2)
        self.assertEqual(self.cli(self.rel)[0], 2)          # empty release: nothing scanned is not "clean"
        bad = os.path.join(self.d, "x.zip")
        with open(bad, "wb") as f:
            f.write(b"PK\x03\x04 broken")
        self.assertEqual(self.cli(bad)[0], 2)

    def test_mask(self):
        self.assertEqual(R.mask("abcdef123456"), "a***6 (12 chars)")
        self.assertEqual(R.mask("abc"), "*** (3 chars)")
