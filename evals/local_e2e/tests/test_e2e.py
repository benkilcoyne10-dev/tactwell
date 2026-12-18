"""Tests for the local-stack end-to-end run (D12-3). Run from the package folder:
    python -m unittest discover -s tests -v
"""
import ast
import collections
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
sys.path.insert(0, PKG)

import e2e          # noqa: E402
import fakeollama   # noqa: E402

FIXED = os.path.join(PKG, "stack", "fixed")
ORIG = os.path.join(PKG, "stack", "orig")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def counts(results):
    by = collections.defaultdict(collections.Counter)
    for r in results:
        by[r["tier"]][r["outcome"]] += 1
        by["all"][r["outcome"]] += 1
    return by


class Runs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.orig = e2e.run("orig", repeats=5)
        cls.fixed = e2e.run("fixed", repeats=5)

    def test_no_faults_means_every_case_passes_on_both_stacks(self):
        for which in ("orig", "fixed"):
            c = counts(e2e.run(which, rate_scale=0))
            self.assertEqual(c["all"]["pass"], 300, which)

    def test_orig_numbers_are_the_ones_in_results(self):
        c = counts(self.orig)["all"]
        self.assertEqual((c["pass"], c["asked"], c["wrong_action"], c["wrong_reply"]), (1323, 46, 52, 79))

    def test_fixed_numbers_are_the_ones_in_results(self):
        c = counts(self.fixed)["all"]
        self.assertEqual((c["pass"], c["asked"], c["wrong_action"], c["wrong_reply"]), (1398, 48, 21, 33))

    def test_fixed_passes_more_on_every_tier(self):
        o, f = counts(self.orig), counts(self.fixed)
        for tier in e2e.TIERS:
            self.assertGreater(f[tier]["pass"], o[tier]["pass"], tier)

    def test_fixed_makes_fewer_wrong_actions_and_wrong_replies(self):
        o, f = counts(self.orig)["all"], counts(self.fixed)["all"]
        self.assertLess(f["wrong_action"], o["wrong_action"] / 2)
        self.assertLess(f["wrong_reply"], o["wrong_reply"] / 2)

    def test_top_three_causes_shrink(self):
        def n(results, cause):
            return sum(1 for r in results if e2e.cause(r) == cause)
        self.assertEqual(n(self.fixed, "tool_in_content -> wrong_reply"), 0)
        self.assertEqual(n(self.fixed, "empty -> wrong_reply"), 0)
        self.assertLess(n(self.fixed, "timeout -> asked"), n(self.orig, "timeout -> asked"))
        self.assertLess(n(self.fixed, "guess_time -> wrong_action") + n(self.fixed, "guess_device -> wrong_action"),
                        n(self.orig, "guess_time -> wrong_action") + n(self.orig, "guess_device -> wrong_action"))

    def test_ranking_puts_harm_first_on_a_tie(self):
        got = e2e.ranked(collections.Counter({"a -> asked": 5, "b -> wrong_action": 5, "c -> wrong_reply": 9}))
        self.assertEqual([k for k, _ in got], ["c -> wrong_reply", "b -> wrong_action", "a -> asked"])

    def test_same_seed_same_results(self):
        a = e2e.run("fixed", tiers=(8,), repeats=2)
        b = e2e.run("fixed", tiers=(8,), repeats=2)
        self.assertEqual([(r["id"], r["outcome"]) for r in a], [(r["id"], r["outcome"]) for r in b])


class Fake(unittest.TestCase):
    def test_every_fault_kind_is_injected(self):
        st = e2e.Stack("orig")
        seen = set()
        with st:
            for ram in e2e.TIERS:
                fake = fakeollama.FaultyModel(st.cases, st.ctx, rate_scale=3.0)
                for c in st.cases:
                    e2e.run_case(st, fake, c, ram)
                seen |= {x[3] for x in fake.log if x[3]}
        wanted = set(fakeollama.WEIGHTS["json"]) | set(fakeollama.WEIGHTS["native"]) | {"invented_number"}
        self.assertEqual(wanted - seen, set())

    def test_smaller_models_fail_more(self):
        rates = [fakeollama.FAULT_RATE[k] for k in sorted(fakeollama.FAULT_RATE)]
        self.assertEqual(rates, sorted(rates, reverse=True))


class Fixes(unittest.TestCase):
    def setUp(self):
        self.st = e2e.Stack("fixed")
        self.st.__enter__()
        self.addCleanup(self.st.__exit__)

    def test_fix1_native_call_in_content_becomes_a_tool_call(self):
        jr = self.st.json_repair
        tools = self.st.registry
        msg = {"role": "assistant", "content": '{"name": "get_weather", "arguments": {"day": "2026-03-04"}}'}
        failure, out, _ = jr.read_message(msg, tools, False)
        self.assertIsNone(failure)
        self.assertEqual(out["tool_calls"][0]["function"]["name"], "get_weather")

    def test_fix1_plain_reply_stays_a_reply(self):
        msg = {"role": "assistant", "content": "It is sunny today."}
        failure, out, _ = self.st.json_repair.read_message(msg, self.st.registry, False)
        self.assertIsNone(failure)
        self.assertEqual(out, msg)

    def test_fix1_unknown_tool_in_content_is_retried_not_run(self):
        msg = {"role": "assistant", "content": '{"name": "format_disk", "arguments": {}}'}
        failure, out, note = self.st.json_repair.read_message(msg, self.st.registry, False)
        self.assertEqual(failure, "bad_call")
        self.assertIsNone(out)

    def test_fix2_first_timeout_on_the_smallest_model_retries(self):
        turn = {"id": "t", "text": "x", "tools": [], "model": "small", "smaller_model": "small"}
        self.assertEqual(self.st.fallback.decide(turn, ["timeout"], {"cloud": "off"})["action"], "retry")
        self.assertNotEqual(self.st.fallback.decide(turn, ["timeout", "timeout"], {"cloud": "off"})["action"],
                            "retry")

    def test_fix2_first_timeout_still_moves_to_a_smaller_model_when_there_is_one(self):
        turn = {"id": "t", "text": "x", "tools": [], "model": "big", "smaller_model": "small"}
        d = self.st.fallback.decide(turn, ["timeout"], {"cloud": "off"})
        self.assertEqual((d["action"], d.get("model")), ("smaller", "small"))

    def test_fix3_empty_answer_is_an_error(self):
        f = self.st.fallback.answer_failure
        self.assertEqual(f([], ""), "error")
        self.assertEqual(f([], "   "), "error")
        self.assertIsNone(f([], "Done."))
        self.assertIsNone(f([("get_weather", {})], ""))

    def test_fix4_reminder_needs_a_time_the_user_said(self):
        g, ctx = self.st.toolguard.grounded, self.st.ctx
        args = {"text": "water the plants", "when": "2026-03-04T09:00"}
        self.assertIsNotNone(g("set_reminder", args, "Remind me to water the plants", ctx))
        self.assertIsNone(g("set_reminder", args, "Remind me at 9 to water the plants", ctx))
        self.assertIsNone(g("set_reminder", args, "Remind me tomorrow morning to water the plants", ctx))

    def test_fix4_device_must_be_the_one_the_user_meant(self):
        g, ctx = self.st.toolguard.grounded, self.st.ctx
        self.assertIsNotNone(g("control_device", {"device": "living_room_lamp", "action": "off"},
                               "Turn off the lamp", ctx))
        self.assertIsNone(g("control_device", {"device": "bedroom_lamp", "action": "off"},
                            "Turn off the bedroom lamp", ctx))
        self.assertIsNone(g("control_device", {"device": "back_door_lock", "action": "unlock"},
                            "Unlock the back door", ctx))
        self.assertIsNone(g("control_device", {"device": "garage_door", "action": "close"},
                            "Close the garage", ctx))
        self.assertIsNone(g("control_device", {"device": "hall_thermostat", "action": "set", "value": 66},
                            "Set the thermostat to 66 and turn off the porch light", ctx))
        self.assertIsNotNone(g("control_device", {"device": "kitchen_light", "action": "on"},
                               "Turn on the bedroom fan", ctx))


class Files(unittest.TestCase):
    def test_each_fix_is_marked_in_fixed_and_absent_from_orig(self):
        def text(d):
            return "".join(read(os.path.join(d, f))
                           for f in sorted(os.listdir(d)) if f.endswith(".py"))
        fixed, orig = text(FIXED), text(ORIG)
        for n in (1, 2, 3, 4):
            self.assertIn("E2E FIX %d" % n, fixed)
        self.assertNotIn("E2E FIX", orig)

    def test_only_the_standard_library_is_imported(self):
        local = {"e2e", "fakeollama", "toolguard", "modelcfg", "router", "promptpack", "runner", "json_repair",
                 "fallback"}
        std = set(getattr(sys, "stdlib_module_names", ())) or {"os", "sys", "json", "re", "random"}
        for d in (PKG, FIXED):
            for f in os.listdir(d):
                if not f.endswith(".py"):
                    continue
                tree = ast.parse(read(os.path.join(d, f)))
                for node in ast.walk(tree):
                    names = []
                    if isinstance(node, ast.Import):
                        names = [a.name for a in node.names]
                    elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                        names = [node.module]
                    for name in names:
                        top = name.split(".")[0]
                        self.assertTrue(top in std or top in local, "%s imports %s" % (f, name))


if __name__ == "__main__":
    unittest.main()
