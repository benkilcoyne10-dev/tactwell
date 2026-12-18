import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(os.path.dirname(HERE), "basil", "brain")  # Claude Duet D13-3
sys.path.insert(0, HERE)

import toolparse_cases as cases  # noqa: E402
from basil.brain import toolparse  # noqa: E402


def run(reply):
    return toolparse.parse(reply, cases.TOOLS)


class CaseTests(unittest.TestCase):
    def test_there_are_at_least_60_cases(self):
        self.assertGreaterEqual(len(cases.CASES), 60)
        self.assertEqual(len({c[0] for c in cases.CASES}), len(cases.CASES))

    def test_every_case(self):
        for cid, reply, calls, complete, reason in cases.CASES:
            with self.subTest(case=cid):
                r = run(reply)
                self.assertEqual([(c["name"], c["arguments"]) for c in r.calls], calls)
                self.assertEqual(r.complete, complete, r.rejected)
                if reason:
                    self.assertTrue(any(reason in x[0] for x in r.rejected), r.rejected)
                elif complete:
                    self.assertEqual(r.rejected, [])


class HalfCallTests(unittest.TestCase):
    def test_no_truncation_ever_returns_a_call_that_was_not_in_the_full_reply(self):
        checked = 0
        for cid, reply, calls, complete, reason in cases.CASES:
            if not calls or len(reply) > 2000:
                continue
            for cut in range(len(reply)):
                r = run(reply[:cut])
                for c in r.calls:
                    checked += 1
                    self.assertIn((c["name"], c["arguments"]), calls, "case %s cut at %d" % (cid, cut))
        self.assertGreater(checked, 100)

    def test_cut_inside_a_number_is_refused(self):
        r = run('<tool_call>{"name": "set_timer", "arguments": {"minutes": 2')
        self.assertEqual(r.calls, [])
        r = run('{"name": "set_timer", "parameters": {"minutes": 2')
        self.assertEqual(r.calls, [])
        r = run('[set_timer(minutes=2')
        self.assertEqual(r.calls, [])

    def test_calls_inside_thinking_are_never_returned(self):
        r = run('<think><tool_call>{"name": "set_timer", "arguments": {"minutes": 9}}</tool_call></think>Done.')
        self.assertEqual(r.calls, [])
        self.assertEqual(r.text, "Done.")


class SafetyTests(unittest.TestCase):
    def test_pythonic_values_are_never_evaluated(self):
        marker = os.path.join(tempfile.mkdtemp(), "ran")
        r = run('[get_weather(city=open(%r, "w").write("x"))]' % marker)
        self.assertEqual(r.calls, [])
        self.assertFalse(os.path.exists(marker))

    def test_tools_as_a_set_of_names(self):
        r = toolparse.parse('{"name": "ping", "parameters": {"x": 1}}', {"ping"})
        self.assertEqual(r.calls, [{"name": "ping", "arguments": {"x": 1}}])

    def test_non_text_reply(self):
        self.assertFalse(toolparse.parse(None, cases.TOOLS).complete)

    def test_huge_nesting_does_not_crash(self):
        r = run('{"name": "add_task", "parameters": {"title": "a", "tags": ' + "[" * 5000 + "]" * 5000 + "}}")
        self.assertEqual(r.calls, [])
        self.assertFalse(r.complete)

    def test_very_deep_nesting_is_refused_not_crashed(self):
        deep = "[" * 30000 + "]" * 30000
        for reply in ('{"name": "add_task", "parameters": ' + deep + "}", "<tool_call>" + deep + "</tool_call>"):
            r = run(reply)
            self.assertEqual(r.calls, [])
            self.assertTrue(any("deep" in x[0] for x in r.rejected), r.rejected)

    def test_depth_is_read_before_parsing_so_every_system_says_the_same(self):
        """macOS's parser gave up first and the reason was "malformed or cut-off JSON"; the bracket count runs first."""
        from unittest import mock

        from basil.brain import toolparse
        self.assertTrue(toolparse._too_deep("[" * 10 + "]" * 10))
        self.assertFalse(toolparse._too_deep("[" * 9 + "]" * 9 + "[[[[[[[[[["))  # stops where the value closes
        self.assertFalse(toolparse._too_deep('["' + "[" * 40 + '"]'))  # brackets inside a string don't count
        with mock.patch.object(toolparse.json, "loads", side_effect=AssertionError("parsed")):
            r = run('<tool_call>{"name": "add_task", "parameters": ' + "[" * 40 + "]" * 40 + "}</tool_call>")
        self.assertEqual(r.calls, [])
        self.assertEqual([x[0] for x in r.rejected], ["nested too deep"])

    def test_text_keeps_prose_and_drops_markup(self):
        r = run('<think>x</think>On it.<tool_call>{"name": "get_time", "arguments": {}}</tool_call>')
        self.assertEqual(r.text, "On it.")


class CliTests(unittest.TestCase):
    def test_cli_prints_json(self):
        d = tempfile.mkdtemp()
        tools = os.path.join(d, "tools.json")
        reply = os.path.join(d, "reply.txt")
        with open(tools, "w") as f:
            json.dump([{"name": "get_weather", "parameters": cases.TOOLS["get_weather"]}], f)
        with open(reply, "w") as f:
            f.write('[get_weather(city="Paris")]')
        out = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "toolparse.py"), tools, reply],
                             capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out)["calls"], [{"name": "get_weather", "arguments": {"city": "Paris"}}])


if __name__ == "__main__":
    unittest.main()
