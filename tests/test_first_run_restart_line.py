"""The first-run card's last step must not say "no restart" when the server says a restart is needed.

Picking Home by voice switches on House rules, which this build wires in at start-up, so /api/packs answers
with restart == ["House rules"]. The card used to print "Your pick is on: no restart." whatever came back.
The HUD can't be built here, so the card is checked by reading its source."""

import re
import unittest
from pathlib import Path

from basil import packs

SRC = Path(__file__).resolve().parent.parent / "hud" / "src" / "components" / "FirstRun.tsx"


class FirstRunRestartLine(unittest.TestCase):
    def setUp(self) -> None:
        self._saved = (set(packs._switched), packs._at_start)
        packs._switched.clear()
        packs._at_start = None

    def tearDown(self) -> None:
        packs._switched.clear()
        packs._switched.update(self._saved[0])
        packs._at_start = self._saved[1]

    def test_the_server_asks_for_a_restart_after_home_by_voice(self) -> None:
        env: dict[str, str] = {}
        packs.apply_env(None, env)  # start-up, nothing picked yet
        packs.apply_env(["home_voice"], env)  # the first-run pick
        self.assertEqual(packs.needs_restart(), ["House rules"])

    def test_the_try_step_shows_the_servers_restart_line(self) -> None:
        text = SRC.read_text(encoding="utf-8")
        body = text[text.index("export function FirstRunCard"):]
        step = body[body.index('step === "try"'):body.index("<PackSamples")]
        self.assertRegex(step, r"restartLine\(\s*saved\??\.restart\s*\)",
                         "the try step ignores the restart list the save returned")
        fixed = re.search(r'"Your pick is on: no restart\.[^"]*"', step)
        self.assertTrue(fixed is None or "?" in step[:fixed.start()],
                        'the try step says "no restart" without checking')


if __name__ == "__main__":
    unittest.main()
