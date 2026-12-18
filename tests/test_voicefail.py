"""Tests for the voice-turn failure map (Claude Duet D12-4, basil/voice/voicefail.py)."""
import itertools
import random
import unittest

from basil.voice import voicefail as v

ASKED_FOR = ("no_mic", "empty_transcript", "wake_no_command", "model_timeout", "tool_error", "tts_fail",
             "speaker_gone")


class Table(unittest.TestCase):
    def test_every_failure_the_queue_names_is_mapped(self):
        for k in ASKED_FOR:
            self.assertIn(k, v.FAILURES)

    def test_each_failure_has_one_state_and_one_line(self):
        for k, (state, line, avoid) in v.FAILURES.items():
            self.assertIn(state, v.STATES)
            self.assertIsInstance(line, str)
            self.assertTrue(line.strip())

    def test_lines_are_short(self):
        for k, (_, line, _) in v.FAILURES.items():
            for where in v.WHERE:
                self.assertLessEqual(v.word_count(v.fill(line, {}, k, where)), v.MAX_WORDS, k)

    def test_nothing_changed_is_said_when_nothing_ran(self):
        for k in ("model_timeout", "model_error", "model_offline"):
            self.assertIn("Nothing was changed", v.FAILURES[k][1])


class NeverSilent(unittest.TestCase):
    def test_full_check_has_no_problems(self):
        self.assertEqual(v.check(), [])

    def test_every_failure_with_every_output_mix_gives_exactly_one_fallback_line(self):
        for k in v.FAILURES:
            for n in range(4):
                for working in itertools.combinations(v.OUTPUTS, n):
                    t = v.run_failure(k, working)
                    self.assertEqual(sum(1 for o in t.outputs if o["kind"] == k), 1, (k, working))
                    self.assertEqual(t.state, "done")

    def test_broken_speaker_is_never_used_for_its_own_failure(self):
        for k in ("tts_fail", "speaker_gone"):
            t = v.run_failure(k, v.OUTPUTS)
            self.assertNotIn("speaker", [o["via"] for o in t.outputs])

    def test_answer_still_arrives_in_full_when_the_voice_fails(self):
        t = v.run_failure("speaker_gone", v.OUTPUTS)
        self.assertEqual(t.outputs[0], {"via": "screen", "text": "It's 9 o'clock.", "kind": "reply"})
        self.assertIn("on screen", t.outputs[1]["text"])

    def test_where_follows_what_still_works(self):
        self.assertIn("in a notification", v.run_failure("tts_fail", ("speaker", "toast")).outputs[-1]["text"])
        self.assertIn("saved for later", v.run_failure("tts_fail", ()).outputs[-1]["text"])

    def test_nothing_works_means_it_is_kept_for_later(self):
        t = v.run_failure("no_mic", ())
        self.assertEqual(t.outputs[-1]["via"], "later")

    def test_a_line_that_fails_to_play_goes_out_another_way(self):
        t = v.run_failure("model_timeout", v.OUTPUTS)
        self.assertEqual(t.outputs[-1]["via"], "speaker")
        self.assertEqual(t.delivery_failed()["via"], "screen")
        self.assertEqual(t.delivery_failed()["via"], "toast")
        self.assertEqual(t.delivery_failed()["via"], "later")
        self.assertEqual(len({o["text"] for o in t.outputs}), 1)

    def test_approval_question_goes_to_a_screen_not_out_loud(self):
        t = v.run_failure("tool_refused", v.OUTPUTS, what="unlock the door")
        self.assertEqual(t.outputs[0]["via"], "screen")
        self.assertIn("unlock the door", t.outputs[1]["text"])


class Flow(unittest.TestCase):
    def test_normal_turn_ends_with_the_reply(self):
        t = v.Turn()
        t.wake()
        t.heard("turn on the light")
        t.understood("The light is on.", acts=True)
        t.acted()
        t.spoke()
        self.assertEqual(t.outputs, [{"via": "speaker", "text": "The light is on.", "kind": "reply",
                                      "also_shown": True}])

    def test_empty_words_after_wake(self):
        t = v.Turn()
        t.wake()
        t.heard("   ")
        self.assertEqual(t.failures, ["empty_transcript"])

    def test_wake_with_no_command(self):
        t = v.Turn()
        t.wake()
        self.assertEqual(t.timeout_waiting()["kind"], "wake_no_command")

    def test_failure_in_the_wrong_state_is_refused(self):
        t = v.Turn()
        with self.assertRaises(ValueError):
            t.fail("tool_error")
        with self.assertRaises(ValueError):
            t.fail("not_a_failure")

    def test_out_of_order_events_are_refused(self):
        t = v.Turn()
        with self.assertRaises(ValueError):
            t.spoke()

    def test_tool_details_fill_the_line(self):
        t = v.run_failure("tool_partial", v.OUTPUTS, done="the kitchen light", what="the porch light")
        self.assertEqual(t.outputs[-1]["text"], "I did the kitchen light, but not the porch light.")

    def test_random_turns_always_end_with_something_delivered(self):
        rnd = random.Random(12)
        by_state = {}
        for k, (s, _, _) in v.FAILURES.items():
            by_state.setdefault(s, []).append(k)
        for _ in range(2000):
            working = [o for o in v.OUTPUTS if rnd.random() < 0.5]
            t = v.Turn(working)
            t.wake()
            if rnd.random() < 0.15:
                t.fail(rnd.choice(by_state["listening"]))
            elif rnd.random() < 0.15:
                t.heard("")
            else:
                t.heard("hello")
                if rnd.random() < 0.2:
                    t.fail(rnd.choice(by_state["thinking"]))
                else:
                    acts = rnd.random() < 0.5
                    t.understood("Okay.", acts)
                    if acts and rnd.random() < 0.3:
                        t.fail(rnd.choice(by_state["acting"]), what="do it")
                    else:
                        if acts:
                            t.acted()
                        if rnd.random() < 0.3:
                            t.fail(rnd.choice(by_state["speaking"]))
                        else:
                            t.spoke()
            self.assertEqual(t.state, "done")
            self.assertTrue(t.outputs)


class Cli(unittest.TestCase):
    def test_check_exit_code(self):
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(v.main(["--check"]), 0)
        self.assertIn("0 problems", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
