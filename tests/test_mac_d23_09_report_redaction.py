"""The Mac test report must not keep a person's name. A name with an accent can reach a log in another form than
the one the self-test knows: decomposed (as some Mac file names are), escaped by JSON (\\u00eb) or by a URL (%C3%AB).
Those forms kept the part after the space. Invented names only. Runs anywhere."""
import json
import sys
import unicodedata
import unittest
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "installer" / "mac"))
import selftest  # noqa: E402

HOME = "/Users/example"  # a Mac account folder; the accented full name is below


class ReportRedaction(unittest.TestCase):
    def words(self):
        return {HOME: "<home>", "Zoë Example": "<name>", "Zoë": "<name>", "Example": "<name>",
                "Zoë’s MacBook Air": "<computer>"}

    def test_every_form_of_the_name_is_removed(self):
        forms = {
            "as typed": "hello Zoë, " + HOME + "/Desktop/report.txt",
            "decomposed": unicodedata.normalize("NFD", "hello Zoë"),
            "JSON": json.dumps({"owner": "Zoë"}),
            "JSON, decomposed": json.dumps({"owner": unicodedata.normalize("NFD", "Zoë")}),
            "URL": "/api/x?name=" + urllib.parse.quote("Zoë"),
            "computer, JSON": json.dumps({"host": "Zoë’s MacBook Air"}),
        }
        for name, line in forms.items():
            out = selftest.redact(line, self.words())
            for part in ("Zo", "Example", "MacBook"):
                self.assertNotIn(part, out, f"{name}: {out}")

    def test_ordinary_words_are_kept(self):
        out = selftest.redact("PASS  Server starts: the page loads", self.words())
        self.assertEqual(out, "PASS  Server starts: the page loads")


if __name__ == "__main__":
    unittest.main()
