import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import crashes as C  # noqa: E402
import make_crashes as M  # noqa: E402

WIN = "C:" + "\\Users\\" + "qzx9"     # made-up folder names, built at run time
NIX = "/" + "home/" + "dev42"
MAC = "/" + "Users/" + "mbk7"
PRIVATE = ("qzx9", "dev42", "mbk7")


def tb(home, line=12, exc="KeyError: 'ten'", funcs=("handle", "run", "parse_duration")):
    files = ["app.py", "skills/timer.py", "skills/timer.py"]
    out = ["Traceback (most recent call last):"]
    for f, fn in zip(files, funcs):
        out.append('  File "%s/basil/%s", line %d, in %s' % (home, f, line, fn))
        out.append("    x = y")
    out.append(exc)
    return "\n".join(out)


class Grouping(unittest.TestCase):
    def report(self, text):
        r = C.Report()
        r.add_text(text)
        return r

    def test_line_numbers_and_values_dont_split_a_group(self):
        r = self.report("\n".join([tb(NIX, 10, "KeyError: 'ten'"), tb(NIX, 99, "KeyError: 'half'"),
                                   tb(WIN.replace("\\", "/"), 50, "KeyError: 'soon'")]))
        self.assertEqual(r.total, 3)
        self.assertEqual(len(r.groups), 1)
        self.assertEqual(r.top()[0]["count"], 3)

    def test_type_and_frames_do_split(self):
        r = self.report("\n".join([tb(NIX), tb(NIX, exc="ValueError: bad"),
                                   tb(NIX, funcs=("handle", "run", "other"))]))
        self.assertEqual(len(r.groups), 3)

    def test_only_last_three_frames_count(self):
        a = tb(NIX, funcs=("start", "run", "parse_duration"))
        b = tb(NIX, funcs=("handle", "run", "parse_duration"))
        self.assertEqual(len(self.report(a + "\n" + b).groups), 2)  # three frames here, so all count
        deep = 'Traceback (most recent call last):\n  File "/srv/a.py", line 1, in main\n' + "\n".join(
            tb(NIX).splitlines()[1:])
        self.assertEqual(len(self.report(deep + "\n" + tb(NIX)).groups), 1)

    def test_chained_exception_uses_the_last(self):
        text = (tb(NIX, exc="KeyError: 'x'") + "\n\nDuring handling of the above exception, another exception "
                "occurred:\n\n" + tb(NIX, exc="RuntimeError: timer failed", funcs=("handle", "run", "wrap")))
        r = self.report("2026-12-10T08:00:00Z ERROR\n" + text)
        self.assertEqual(r.total, 1)
        g = r.top()[0]
        self.assertEqual(g["type"], "RuntimeError")
        self.assertEqual(g["first"].isoformat(), "2026-12-10T08:00:00+00:00")

    def test_first_and_last_seen_and_order(self):
        text = "\n".join([
            "2026-12-02T09:00:00Z ERROR", tb(NIX),
            "2026-12-01 07:30:00 ERROR", tb(NIX),
            "2026-12-03T10:00:00+02:00 ERROR", tb(NIX),
            "2026-12-05T10:00:00Z ERROR", tb(NIX, exc="ValueError: a"),
            "2026-12-06T10:00:00Z ERROR", tb(NIX, exc="OSError: b"),
        ])
        top = self.report(text).top()
        self.assertEqual([g["type"] for g in top], ["KeyError", "OSError", "ValueError"])
        self.assertEqual(top[0]["first"].isoformat(), "2026-12-01T07:30:00+00:00")
        self.assertEqual(top[0]["last"].isoformat(), "2026-12-03T08:00:00+00:00")

    def test_top_five_from_the_example_log(self):
        r = self.report(M.make(200, seed=3))
        top = r.top()
        self.assertEqual(len(top), 5)
        counts = [g["count"] for g in top]
        self.assertEqual(counts, sorted(counts, reverse=True))
        self.assertEqual(r.total, 200)
        self.assertEqual(sum(g["count"] for g in r.groups.values()), 200)
        self.assertEqual(len(r.groups), 7)

    def test_jsonl_and_plain_give_the_same_groups(self):
        plain = self.report(M.make(60, seed=5))
        js = self.report(M.make(60, seed=5, jsonl=True))
        self.assertEqual({k: g["count"] for k, g in plain.groups.items()},
                         {k: g["count"] for k, g in js.groups.items()})
        self.assertEqual([g["last"] for g in plain.top()], [g["last"] for g in js.top()])

    def test_cut_off_traceback_is_counted_not_grouped(self):
        cut = "\n".join(tb(NIX).splitlines()[:-1])
        r = self.report(tb(NIX) + "\n" + cut)
        self.assertEqual((r.total, r.unparsed), (1, 1))
        self.assertIn("1 cut off or unreadable", r.as_text())

    def test_traceback_on_the_time_line_and_without_time(self):
        r = self.report("2026-12-09T01:02:03Z ERROR Traceback (most recent call last):\n"
                        + "\n".join(tb(NIX).splitlines()[1:]) + "\n" + tb(NIX))
        g = r.top()[0]
        self.assertEqual((g["count"], g["no_time"]), (2, 1))

    def test_empty(self):
        r = self.report("just a log line\n")
        self.assertEqual(r.as_json()["top"], [])
        self.assertIn("0 tracebacks", r.as_text())


class Masking(unittest.TestCase):
    def test_mask(self):
        self.assertEqual(C.mask(WIN + "\\AppData"), "C:\\Users\\<user>\\AppData")
        self.assertEqual(C.mask(NIX + "/x"), "/home/<user>/x")
        self.assertEqual(C.mask(MAC + "/x"), "/Users/<user>/x")
        self.assertEqual(C.mask("C:/Users/Public/x"), "C:/Users/Public/x")
        self.assertEqual(C.mask("/srv/basil/x"), "/srv/basil/x")

    def test_no_private_folder_in_any_output(self):
        r = C.Report()
        r.add_text(M.make(150, seed=9))
        r.add_text(M.make(50, seed=2, jsonl=True))
        r.add_text(tb(NIX, exc="FileNotFoundError: '%s/notes.txt'" % MAC))
        blob = r.as_text(50) + json.dumps(r.as_json(50))
        for name in PRIVATE:
            self.assertNotIn(name, blob)
        self.assertIn("<user>", blob)


class Command(unittest.TestCase):
    def test_cli_text_json_and_missing(self):
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, "crash.log")
            with open(p, "w") as f:
                f.write(M.make(40, seed=1))
            run = lambda *a: subprocess.run([sys.executable, "-B", os.path.join(HERE, "crashes.py")] + list(a),
                                            capture_output=True, text=True, timeout=60)
            out = run(p)
            self.assertEqual(out.returncode, 0)
            self.assertTrue(out.stdout.startswith("40 tracebacks in"))
            out = run(p, "--json", "--top", "2")
            self.assertEqual(len(json.loads(out.stdout)["top"]), 2)
            out = run(os.path.join(t, "nope.log"))
            self.assertEqual(out.returncode, 2)

    def test_generator_is_repeatable(self):
        self.assertEqual(M.make(30, 4), M.make(30, 4))
        self.assertNotEqual(M.make(30, 4), M.make(30, 5))

if __name__ == "__main__":
    unittest.main()
