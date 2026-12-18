import os
import random
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(os.path.dirname(HERE), "basil", "voice")  # Claude Duet D13-4

from basil.voice import nothink  # noqa: E402
from basil.voice.nothink import NoThink, strip  # noqa: E402

S = "SECRETWORD"   # appears only inside blocks; must never be spoken

# (reply, expected spoken text in "tags" mode). All synthetic.
TAGGED = [
    ("<think>" + S + "</think>Hello there.", "Hello there."),
    ("<think>\n" + S + " step 1\nstep 2\n</think>\n\nThe light is on.", "\n\nThe light is on."),
    ("Sure. <think>" + S + "</think>It is 4 PM.", "Sure. It is 4 PM."),
    ("<THINK>" + S + "</THINK>caps", "caps"),
    ("<think type=\"brief\">" + S + "</think>attrs", "attrs"),
    ("<think >" + S + "</think >spaces", "spaces"),
    ("<thinking>" + S + "</thinking>other name", "other name"),
    ("<reasoning>" + S + "</reasoning>r", "r"),
    ("<reflection>" + S + "</reflection>f", "f"),
    ("<scratchpad>" + S + "</scratchpad>p", "p"),
    ("<analysis>" + S + "</analysis>a", "a"),
    ("a<think>" + S + "<think>" + S + "</think>" + S + "</think>b", "ab"),
    ("one<think>" + S + "</think> two <think>" + S + "</think>three", "one two three"),
    ("Timer set. <tool_call>{\"name\": \"" + S + "\"}</tool_call>", "Timer set. "),
    ("3 < 5 and 7 > 2.", "3 < 5 and 7 > 2."),
    ("Use <b>bold</b> and <br> here.", "Use <b>bold</b> and <br> here."),
    ("a <thinker> is a person", "a <thinker> is a person"),
    ("I think <think about it, the answer is 5.", "I think <think about it, the answer is 5."),
    ("x <think>" + S + " never closes", "x "),
    ("x <think>" + S + "</thin", "x "),
    ("<think></think>empty block", "empty block"),
    ("nothing to hide", "nothing to hide"),
    ("", ""),
    ("<think>" + S + " has a < sign and <b> tag</think>ok", "ok"),
    ("<think>" + S + " <thinking>" + S + "</thinking> still inside</think>out", "out"),
    ("tail <", "tail <"),
    ("tail <thi", "tail "),
    ("<tool_call>" + S + "</tool_call><think>" + S + "</think>done", "done"),
]

# Templates that open the block in the prompt: the reply starts inside it.
PREFILLED = [
    (S + " reasoning here</think>The answer is 12.", "The answer is 12."),
    ("\n" + S + "\n</think>\n\nOK.", "\n\nOK."),
    (S + " never closed", ""),
    (S + "</think>a<think>" + S + "</think>b", "ab"),
]


def chunks_every_split(text):
    for i in range(len(text) + 1):
        yield [text[:i], text[i:]]


def stream(text, parts, **kw):
    s = NoThink(**kw)
    out = "".join(s.feed(p) for p in parts) + s.finish()
    return out, s


class WholeTextTests(unittest.TestCase):
    def test_tagged_replies(self):
        for reply, want in TAGGED:
            with self.subTest(reply=reply[:30]):
                self.assertEqual(strip(reply), want)

    def test_prefilled_replies(self):
        for reply, want in PREFILLED:
            with self.subTest(reply=reply[:30]):
                self.assertEqual(strip(reply, mode="prefilled"), want)
                self.assertEqual(strip(reply, mode="auto"), want if "</think>" in reply else reply)

    def test_auto_mode_matches_tags_mode_on_tagged_replies(self):
        for reply, want in TAGGED:
            self.assertEqual(strip(reply, mode="auto"), want)


class StreamingTests(unittest.TestCase):
    def check(self, cases, mode):
        for reply, want in cases:
            for parts in chunks_every_split(reply):
                out, _ = stream(reply, parts, mode=mode)
                self.assertEqual(out, want, (mode, parts))
            out, _ = stream(reply, list(reply), mode=mode)
            self.assertEqual(out, want, (mode, "one char at a time"))

    def test_every_split_point_tags(self):
        self.check(TAGGED, "tags")

    def test_every_split_point_prefilled(self):
        self.check(PREFILLED, "prefilled")

    def test_every_split_point_auto(self):
        self.check(TAGGED, "auto")

    def test_random_chunking_never_speaks_a_secret(self):
        rng = random.Random(1210)
        replies = [r for r, _ in TAGGED]
        for _ in range(3000):
            reply = "".join(rng.choice(replies) for _ in range(rng.randint(1, 4)))
            cuts = sorted(rng.sample(range(len(reply) + 1), min(len(reply) + 1, rng.randint(0, 12))))
            parts = [reply[a:b] for a, b in zip([0] + cuts, cuts + [len(reply)])]
            spoken = []
            s = NoThink()
            for p in parts:
                spoken.append(s.feed(p))
            spoken.append(s.finish())
            self.assertNotIn(S, "".join(spoken))
            self.assertEqual("".join(spoken), strip(reply))

    def test_no_text_is_held_longer_than_needed(self):
        s = NoThink()
        self.assertEqual(s.feed("Hello "), "Hello ")
        self.assertEqual(s.feed("3 < "), "3 < ")
        self.assertEqual(s.feed("<b"), "<b")
        self.assertEqual(s.feed(" and <th"), " and ")
        self.assertEqual(s.feed("ink>" + S), "")
        self.assertEqual(s.feed("</think>bye"), "bye")


class FlagTests(unittest.TestCase):
    def test_unclosed_flag(self):
        _, s = stream("a <think>" + S, ["a <think>" + S])
        self.assertTrue(s.unclosed)
        _, s = stream("a <think>x</think>", ["a <think>x</think>"])
        self.assertFalse(s.unclosed)

    def test_stray_close_in_tags_mode_is_flagged(self):
        _, s = stream("x</think>y", ["x</think>y"])
        self.assertTrue(s.stray_close)

    def test_auto_mode_releases_after_hold_chars(self):
        s = NoThink(mode="auto", hold_chars=10)
        self.assertEqual(s.feed("short"), "")
        self.assertEqual(s.feed(" and longer"), "short and longer")
        self.assertEqual(s.feed(" now"), " now")

    def test_bad_mode(self):
        with self.assertRaises(ValueError):
            NoThink(mode="maybe")

    def test_feed_after_finish(self):
        s = NoThink()
        s.finish()
        with self.assertRaises(RuntimeError):
            s.feed("x")

    def test_tool_call_can_be_spoken_if_asked(self):
        self.assertEqual(strip("<tool_call>x</tool_call>", also_hidden=()), "<tool_call>x</tool_call>")

    def test_huge_block_is_cheap(self):
        s = NoThink()
        out = [s.feed("<think>")]
        for _ in range(2000):
            out.append(s.feed(S * 50))
        out.append(s.feed("</think>end"))
        out.append(s.finish())
        self.assertEqual("".join(out), "end")
        self.assertLess(len(s.pending), 300)

    def test_command_line(self):
        r = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "nothink.py")],
                           input="<think>" + S + "</think>hi", capture_output=True, text=True, check=True)
        self.assertEqual(r.stdout, "hi")


if __name__ == "__main__":
    unittest.main()
