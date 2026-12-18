"""D11-29's static checks, carried over to backup2.ps1 and restore2.ps1, plus the layout checks. Reads them as text (no PowerShell on this machine) and checks them against the twin."""
import ast
import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import backup_model2 as bm  # noqa: E402


def read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return f.read()


def code_only(ps):
    ps = re.sub(r"<#.*?#>", "", ps, flags=re.S)
    ps = re.sub(r"'[^'\n]*'", "''", ps)
    ps = re.sub(r'"[^"\n]*"', '""', ps)
    return "\n".join(line.split("#", 1)[0] for line in ps.splitlines())


def as_ps(msg):
    n = [0]

    def sub(_m):
        n[0] += 1
        return "{%d}" % (n[0] - 1)
    return re.sub(r"%[sd]", sub, msg)


SCRIPTS = ("backup2.ps1", "restore2.ps1")


class Syntax(unittest.TestCase):
    def test_powershell_51_syntax(self):
        for name in SCRIPTS:
            code = code_only(read(name))
            for bad in (" ?? ", "?.", "&&", "||", "-Parallel", "?:", "::new("):
                self.assertNotIn(bad, code, (name, bad))
            for o, c in ("{}", "()", "[]"):
                self.assertEqual(code.count(o), code.count(c), (name, o))

    def test_dot_source_guard_and_seams(self):
        for name, pre in (("backup2.ps1", "Bk"), ("restore2.ps1", "Rs")):
            ps = read(name)
            self.assertIn("if ($MyInvocation.InvocationName -ne '.')", ps)
            for seam in ("Show-%sLine", "Get-%sStamp", "Test-%sAppRunning"):
                self.assertIn("function " + seam % pre, ps)


class Safety(unittest.TestCase):
    def test_refuses_while_running_before_anything_else(self):
        for name, fn, first in (("backup2.ps1", "function Invoke-BkBackup", "Get-BkVersion"),
                                ("restore2.ps1", "function Invoke-RsRestore", "Test-Path")):
            body = read(name)[read(name).index(fn):]
            self.assertLess(body.index("AppRunning"), body.index(first), name)
            self.assertEqual(re.findall(r"https?://[^\s\"']+", read(name)), ["http://127.0.0.1:{0}/health"])

    def test_deletes_nothing_and_changes_nothing_else(self):
        for name in SCRIPTS:
            low = code_only(read(name)).lower()
            for bad in ("remove-item", "-recurse", "::delete(", "set-service", "stop-process", "executionpolicy",
                        "mppreference", "invoke-expression", "invoke-webrequest", "send-mailmessage",
                        "start-process", "registry", "compress-archive", "expand-archive", "extracttodirectory"):
                self.assertNotIn(bad, low, (name, bad))

    def test_never_overwrites(self):
        b = read("backup2.ps1")
        self.assertIn("[System.IO.FileMode]::CreateNew", b)
        self.assertNotIn("FileMode]::Create)", b)
        r = read("restore2.ps1")
        self.assertIn("[System.IO.FileMode]::CreateNew", r)
        # The only replace is .env, after the merge that keeps every value already set.
        self.assertEqual(r.count("[System.IO.File]::Replace("), 1)
        body = r[r.index("if ($rel -ceq '.env') {"):]
        self.assertLess(body.index("Merge-RsEnv"), body.index("[System.IO.File]::Replace("))

    def test_all_checks_come_before_the_first_write(self):
        r = read("restore2.ps1")
        body = r[r.index("function Invoke-RsRestore"):]
        first_write = body.index("WriteAllBytes")
        for check in ("Get-RsSha ([System.IO.File]::ReadAllBytes($ZipPath))", "Read-RsBackup", "Test-RsAllowed",
                      "Get-RsVersion", "-not $AllowMismatch", "Test-RsLinkOnPath", "$clash.Count -gt 0"):
            self.assertLess(body.index(check), first_write, check)

    def test_version_flag_is_the_only_way_past_a_mismatch(self):
        r = read("restore2.ps1")
        self.assertIn("[switch]$AllowVersionMismatch", r)
        self.assertIn("if ($from -cne $here) {\n        if (-not $AllowMismatch) {", r)
        self.assertNotIn("[switch]$Force", r)

    def test_path_checks_match_twin(self):
        for name, pre in (("backup2.ps1", "Bk"), ("restore2.ps1", "Rs")):
            ps = read(name)
            for frag in ("StartsWith('/')", "Contains('\\')", "Contains(':')", "-contains '..'", "-contains '.'",
                         "-contains ''", "duplicate category", "unsafe path in backup map: "):
                self.assertIn(frag, ps, (name, frag))
            self.assertEqual(ps.count("[System.IO.FileAttributes]::ReparsePoint"), 2 if pre == "Bk" else 1, name)
        r = read("restore2.ps1")
        self.assertIn("StartsWith('files/', [System.StringComparison]::Ordinal)", r)
        self.assertIn("([string]$p) + '/'", r)

    def test_env_rules_match_twin(self):
        b, r = read("backup2.ps1"), read("restore2.ps1")
        pat = bm.ENV_LINE.pattern
        self.assertIn("'%s'" % pat, b)
        self.assertIn("'%s'" % pat, r)
        self.assertIn("-match $SecretNames", b)
        self.assertIn("if (-not $WithKeys)", b.replace("$f.Rel -eq '.env' -and ", ""))
        self.assertIn("if ($have.Contains($k) -and [string]$have[$k] -ne '') { continue }", r)
        self.assertIn("if ($v -eq '') { continue }", r)


class SameAsTwin(unittest.TestCase):
    def test_messages_match(self):
        b, r = read("backup2.ps1"), read("restore2.ps1")
        for msg in (bm.MSG_NO_VERSION, bm.MSG_NOTHING, bm.MSG_EXISTS, bm.MSG_SAVED, bm.MSG_SUMFILE, bm.MSG_LEFT_OUT,
                    bm.MSG_KEYS_IN, bm.MSG_SKIP_LINK, bm.MSG_UNREADABLE, bm.MSG_RUNNING_B):
            self.assertIn(as_ps(msg), b, msg)
        for msg in (bm.MSG_RUNNING_R, bm.MSG_NO_ZIP, bm.MSG_NO_SUM, bm.MSG_SUM_BAD, bm.MSG_DAMAGED, bm.MSG_UNSAFE,
                    bm.MSG_NOT_INSTALL, bm.MSG_MISMATCH, bm.MSG_MISMATCH_OK, bm.MSG_NOT_FRESH, bm.MSG_RESTORED,
                    bm.MSG_ENV_SET, bm.MSG_ENV_LEFT, bm.MSG_REPORT):
            self.assertIn(as_ps(msg), r, msg)
        for frag in ("restored file  {0}  {1} bytes", "same     file  {0}", "FAILED   file  {0}  ({1})",
                     "restore-report-{0}.txt", "Restore report {0}", "From version {0} into version {1}",
                     "restored file  {0}  (merged)"):
            self.assertIn(frag, r, frag)
        twin = read("backup_model2.py")
        for frag in ("restored file  %s  %d bytes", "same     file  %s", "FAILED   file  %s  (%s)",
                     "restore-report-%s.txt", "Restore report %s", "From version %s into version %s",
                     "restored file  %s  (merged)", "user-data-backup-%s.zip"):
            self.assertIn(frag, twin, frag)
        self.assertIn("'user-data-backup-{0}.zip'", b)

    def test_exit_codes_match_twin(self):
        b, r = read("backup2.ps1"), read("restore2.ps1")
        self.assertEqual((bm.B_OK, bm.B_UNREADABLE, bm.B_RUNNING, bm.B_BAD_MAP, bm.B_NOTHING, bm.B_EXISTS, bm.B_MIXED),
                         (0, 1, 2, 4, 5, 6, 7))
        self.assertEqual((bm.R_OK, bm.R_FAILED, bm.R_RUNNING, bm.R_VERSION, bm.R_DAMAGED, bm.R_NOT_FRESH, bm.R_MISSING,
                          bm.R_MIXED), (0, 1, 2, 3, 4, 5, 6, 7))
        for code in ("return 0", "return 1", "return 2", "return 4", "return 5", "return 6", "return 7", "exit 4"):
            self.assertIn(code, b, code)
        for code in ("return 0", "return 1", "return 2", "return 3", "return 4", "return 5", "return 6", "return 7",
                     "exit 6"):
            self.assertIn(code, r, code)
        b_doc = re.search(r"Exit codes:(.*?)#>", b, re.S).group(1)
        r_doc = re.search(r"Exit codes:(.*?)#>", r, re.S).group(1)
        for n in "0124567":
            self.assertIn(n + " ", b_doc)
        for n in "01234567":
            self.assertIn(n + " ", r_doc)

    def test_manifest_fields_match(self):
        b = read("backup2.ps1")
        for key in ("format = 1", "kind = 'user-data-backup'", "app_version =", "created =", "categories =",
                    "keys_included =", "left_out =", "files =", "path = $_.Rel", "category = $_.Cat",
                    "size = $_.Bytes.Length", "sha256 = (Get-BkSha"):
            self.assertIn(key, b, key)
        self.assertIn("-Depth 6", b)
        self.assertIn("'manifest.json'", b)
        self.assertIn("('files/' + $_.Rel)", b)
        self.assertEqual((bm.FORMAT, bm.KIND, bm.MANIFEST, bm.PREFIX), (1, "user-data-backup", "manifest.json", "files/"))


class Layout(unittest.TestCase):
    def test_layout_functions_in_both_scripts(self):
        for name, pre in (("backup2.ps1", "Bk"), ("restore2.ps1", "Rs")):
            ps = read(name)
            for fn in ("Get-%sLayout", "Get-%sOnDisk", "Get-%sLayoutWords"):
                self.assertIn("function " + fn % pre, ps, (name, fn))
            for frag in ("path outside the user data in backup map: ", "unsafe user root in backup map: ",
                         "unsafe legacy prefix in backup map: ", "$Map.legacy_prefix", "$Map.user_roots"):
                self.assertIn(frag, ps, (name, frag))
            for kind, words in bm.LAYOUT_WORDS.items():
                if kind != bm.NONE:
                    self.assertIn("'%s' { return '%s' }" % (kind, words), ps)
            self.assertIn("default { return '%s' }" % bm.LAYOUT_WORDS[bm.NONE], ps)

    def test_mixed_stops_before_any_read_or_write(self):
        b = read("backup2.ps1")
        body = b[b.index("function Invoke-BkBackup"):]
        self.assertLess(body.index("'mixed'"), body.index("Get-BkFiles"))
        self.assertLess(body.index("return 7"), body.index("New-Item"))
        r = read("restore2.ps1")
        body = r[r.index("function Invoke-RsRestore"):]
        self.assertLess(body.index("'mixed'"), body.index("WriteAllBytes"))
        self.assertLess(body.index("return 7"), body.index("$clash"))

    def test_mixed_and_layout_messages_match_twin(self):
        mixed = bm.MSG_MIXED.replace("%s", "{0}", 1).replace("%s", "{1}", 1)
        for name, verb in (("backup2.ps1", "'saved'"), ("restore2.ps1", "'restored'")):
            ps = read(name)
            self.assertIn('"%s"' % mixed, ps, name)
            self.assertIn(verb, ps, name)
            self.assertIn("'Layout: {0}'", ps, name)
        self.assertEqual(bm.MSG_LAYOUT, "Layout: %s")

    def test_disk_path_used_for_every_file_touch(self):
        r = read("restore2.ps1")
        body = r[r.index("function Invoke-RsRestore"):]
        self.assertEqual(body.count("$disk = Get-RsOnDisk $rel $target $Map"), 2)
        self.assertNotIn("Join-Path $Root ($rel -replace", body)
        b = read("backup2.ps1")
        self.assertIn("$disk = Get-BkOnDisk ([string]$rel) $Kind $Map", b)
        self.assertIn("layout = $lay.Kind", b)


class Package(unittest.TestCase):
    def test_map_names_the_four_kinds(self):
        m = json.loads(read("backup-map2.json"))
        self.assertEqual([c["id"] for c in m["categories"]], ["settings", "memory", "reminders", "voices"])
        self.assertIn("LAYOUT.md", m["about"])
        self.assertEqual((m["user_roots"], m["legacy_prefix"]), (["data", "voices", ".env"], "app/"))

    def test_name_once_old_names_only_in_block_stdlib_only(self):
        old = re.compile(r"\b(" + r"ba" + r"sil|" + r"h" + r"ud)\b|" + r"BA" + r"SIL_|" + r"87" + r"65|X-" + r"Ba"
                         + r"sil", re.I)
        live = re.compile(r"BEGIN LIVE_NAMES.*?END LIVE_NAMES", re.S)
        counts = {}
        for dp, dn, fn in os.walk(ROOT):
            dn[:] = [x for x in dn if x != "__pycache__"]
            for f in fn:
                if not f.endswith((".py", ".md", ".txt", ".json", ".ps1", ".yml", ".sh")):
                    continue
                with open(os.path.join(dp, f), encoding="utf-8") as fh:
                    text = fh.read()
                n = text.count("Tact" + "well")
                self.assertLessEqual(n, 1, f)
                counts[f] = n
                self.assertIsNone(old.search(live.sub("", text)), f)
                if f.endswith(".py"):
                    for node in ast.walk(ast.parse(text)):
                        if isinstance(node, (ast.Import, ast.ImportFrom)):
                            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module]
                            for name in mods:
                                if name in ("backup_model2", "redact2", "redact68", "layout", "logscan", "logscan2"):
                                    continue
                                self.assertIn((name or "").split(".")[0], sys.stdlib_module_names, f)
        for f in ("backup2.ps1", "restore2.ps1", "backup_model2.py"):
            self.assertEqual(counts[f], 1, f)


if __name__ == "__main__":
    unittest.main()
