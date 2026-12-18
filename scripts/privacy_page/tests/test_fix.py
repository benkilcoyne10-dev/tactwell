import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import layout_check as lc  # noqa: E402

FIX = os.path.join(HERE, "fix")
CARRIED = os.path.join(HERE, "tests", "carried")
PAGE_MAP = os.path.join(FIX, "privacy-page", "data", "data-map.json")
DELETE_MAP = os.path.join(FIX, "delete", "data-map.json")
OLD_MAP = os.path.join(CARRIED, "privacy-page", "old-data-map.json")


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class EveryPathIsInTheLayout(unittest.TestCase):
    def test_page_map(self):
        self.assertEqual(lc.problems(PAGE_MAP), [])

    def test_delete_map(self):
        self.assertEqual(lc.problems(DELETE_MAP), [])

    def test_check_md(self):
        self.assertEqual(lc.problems(os.path.join(FIX, "privacy-page", "CHECK.md")), [])

    def test_privacy_data_map_md(self):
        self.assertEqual(lc.problems(os.path.join(FIX, "delete", "PRIVACY-DATA-MAP.md")), [])

    def test_both_maps_are_the_same(self):
        with open(PAGE_MAP, encoding="utf-8") as a, open(DELETE_MAP, encoding="utf-8") as b:
            self.assertEqual(json.load(a), json.load(b))

    def test_old_map_fails(self):
        probs = lc.problems(OLD_MAP)
        self.assertTrue(any("missing data/chat" in p for p in probs), probs)
        self.assertTrue(any("missing .env" in p for p in probs), probs)

    def test_path_outside_layout_fails(self):
        with tempfile.TemporaryDirectory() as d:
            m = json.load(open(PAGE_MAP, encoding="utf-8"))
            m["categories"][0]["paths"].append("userdata/chat")
            m["categories"][1]["paths"].append("app/memory")
            p = os.path.join(d, "m.json")
            json.dump(m, open(p, "w", encoding="utf-8"))
            probs = lc.problems(p)
            self.assertTrue(any("userdata/chat is not in" in x for x in probs))
            self.assertTrue(any("app/memory is not in" in x for x in probs))

    def test_cli(self):
        r = subprocess.run([sys.executable, "-B", os.path.join(HERE, "layout_check.py"), PAGE_MAP, OLD_MAP],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        r = subprocess.run([sys.executable, "-B", os.path.join(HERE, "layout_check.py"), PAGE_MAP, DELETE_MAP],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)


class PrivacyPage(unittest.TestCase):
    """Run the corrected privacy.py with the unchanged page.json from D12-18."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        shutil.copytree(os.path.join(FIX, "privacy-page"), os.path.join(self.d, "p"))
        shutil.copy(os.path.join(CARRIED, "privacy-page", "page.json"), os.path.join(self.d, "p", "page.json"))
        self.mod = load_module("privacy_fixed", os.path.join(self.d, "p", "privacy.py"))

    def tearDown(self):
        shutil.rmtree(self.d)

    def test_rules_pass(self):
        self.assertEqual(self.mod.check(self.mod.load()), [])

    def test_rendered_files_current(self):
        self.assertEqual(self.mod.main(["render", "--check"]), 0)

    def test_page_shows_no_paths_and_no_old_wording(self):
        text = open(os.path.join(self.d, "p", "PRIVACY.md"), encoding="utf-8").read()
        self.assertIsNone(re.search(r"app[/\\]data|data[/\\]\w|voices[/\\]|\.env", text))
        self.assertNotIn("the app's folder", text)
        self.assertIn("the folder the app is installed in", text)

    def test_check_md_has_no_disagreement_note(self):
        text = open(os.path.join(self.d, "p", "CHECK.md"), encoding="utf-8").read()
        self.assertNotIn("disagree", text)
        self.assertIn("D12-2", text)


class DeleteScript(unittest.TestCase):
    """The unchanged D10-18 delete code, run with the old and the new map on synthetic installs."""

    def setUp(self):
        self.dm = load_module("delete_model", os.path.join(CARRIED, "delete", "delete_model.py"))
        self.root = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.root)

    def make(self, files):
        for rel in files:
            p = os.path.join(self.root, *rel.split("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8") as f:
                f.write("x")

    def exists(self, rel):
        return os.path.exists(os.path.join(self.root, *rel.split("/")))

    NEW = ["app/main.py", "data/chat/a.jsonl", "data/memory/m.json", "data/logs/app.log", "data/status.json",
           "voices/profile.bin", "data/settings.json", ".env", "app.previous/main.py"]
    OLD = ["app/main.py", "app/data/chat/a.jsonl", "app/voices/profile.bin", "app/.env"]

    def run_delete(self, map_path, settings=False):
        cats = self.dm.select(self.dm.load_map(map_path), include_settings=settings)
        return self.dm.run(self.root, cats, delete=True, ask=lambda _: "DELETE", say=lambda *_: None,
                           stamp="test")

    def test_old_map_finds_nothing_after_safe_update(self):
        self.make(self.NEW)
        cats = self.dm.select(self.dm.load_map(OLD_MAP))
        self.assertEqual(self.dm.plan(self.root, cats), [])        # the bug D12-2 found

    def test_new_map_removes_new_layout(self):
        self.make(self.NEW)
        code, _ = self.run_delete(DELETE_MAP)
        self.assertEqual(code, 0)
        for rel in ("data/chat", "data/memory", "data/logs", "data/status.json", "voices"):
            self.assertFalse(self.exists(rel), rel)
        for rel in ("app/main.py", "app.previous/main.py", "data/settings.json", ".env"):
            self.assertTrue(self.exists(rel), rel)

    def test_new_map_removes_old_layout(self):
        self.make(self.OLD)
        self.run_delete(DELETE_MAP)
        self.assertFalse(self.exists("app/data/chat"))
        self.assertFalse(self.exists("app/voices"))
        self.assertTrue(self.exists("app/.env"))
        self.assertTrue(self.exists("app/main.py"))

    def test_settings_only_when_asked(self):
        self.make(self.NEW)
        self.run_delete(DELETE_MAP, settings=True)
        self.assertFalse(self.exists("data/settings.json"))
        self.assertFalse(self.exists(".env"))
        self.assertTrue(self.exists("app/main.py"))

    def test_mixed_removes_both(self):
        self.make(self.NEW + self.OLD[1:])
        self.run_delete(DELETE_MAP)
        self.assertFalse(self.exists("data/chat"))
        self.assertFalse(self.exists("app/data/chat"))


if __name__ == "__main__":
    unittest.main()
