"""Tests for basil.brain.warm, from Claude Duet package D14-5 (its client and timing tests dropped with its client;
voice keep_alive on tiers 2-4 is -1)."""
import unittest
from basil.brain import warm as W

V, B = "qwen3:4b-instruct", "qwen3:8b"


def st(**kw):
    s = {"tier": 2, "voice": V, "background": B, "loaded": [], "free_gb": 10.0}
    s.update(kw)
    return s


class Plan(unittest.TestCase):
    def test_wake_word_preloads_voice_with_tier_keep_alive(self):
        for tier, ka in ((1, "5m"), (2, -1), (3, -1), (4, -1)):
            p = W.plan("wake_word", st(tier=tier))
            self.assertEqual(p, [{"op": "load", "model": V, "keep_alive": ka, "why": "wake word heard"}])

    def test_already_loaded_just_refreshes(self):
        self.assertEqual(W.plan("wake_word", st(loaded=[V]))[0]["op"], "touch")
        self.assertEqual(W.plan("background_job", st(loaded=[B]))[0]["op"], "touch")

    def test_tier1_background_unloads_right_after(self):
        p = W.plan("background_job", st(tier=1, background=V))
        self.assertEqual(p[0]["keep_alive"], "0")

    def test_voice_beats_background_for_memory(self):
        p = W.plan("wake_word", st(loaded=[B], free_gb=4.0))
        self.assertEqual([s["op"] for s in p], ["unload", "load"])
        self.assertEqual(p[0]["model"], B)

    def test_not_enough_memory_skips_and_says_so(self):
        p = W.plan("wake_word", st(free_gb=3.0))
        self.assertEqual(p[0]["op"], "skip")
        self.assertIn("slow", p[0]["why"])

    def test_background_falls_back_to_voice_model(self):
        p = W.plan("background_job", st(free_gb=6.0))
        self.assertEqual((p[0]["op"], p[0]["model"]), ("use", V))
        self.assertEqual(W.plan("background_job", st(free_gb=9.0))[0]["op"], "load")

    def test_memory_low_unloads_background_first(self):
        p = W.plan("memory_low", st(loaded=[V, B], free_gb=0.5, need_gb=3.0))
        self.assertEqual([(s["op"], s["model"]) for s in p], [("unload", B)])
        p = W.plan("memory_low", st(loaded=[V, B], free_gb=0.5, need_gb=8.0))
        self.assertEqual([s["model"] for s in p], [B, V])
        self.assertEqual(W.plan("memory_low", st())[0]["op"], "none")

    def test_bad_inputs(self):
        self.assertEqual(W.plan("wake_word", st(tier=9))[0]["keep_alive"], "5m")
        with self.assertRaises(ValueError):
            W.plan("reboot", st())
        self.assertEqual(W.size_of("mystery:70b"), 6.0)


    def test_real_sizes_win(self):
        self.assertEqual(W.plan("wake_word", st(free_gb=4.0, sizes={V: 1.0}))[0]["op"], "load")
        self.assertEqual(W.plan("wake_word", st(free_gb=4.0))[0]["op"], "skip")


if __name__ == "__main__":
    unittest.main()
