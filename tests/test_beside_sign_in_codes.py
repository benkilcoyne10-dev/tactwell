"""A sign-in code on the screen never reaches the model (security review, SR32)."""
from __future__ import annotations

import asyncio
import importlib.util
import unittest
from datetime import datetime
from typing import Any

from basil.companion import rules

CODES = [
    ("Your verification code is 482913. Don't share it with anyone.", "482913"),
    ("G-731204 is your Example verification code.", "731204"),
    ("Your sign-in code: 731 204", "731 204"),
    ("One-time passcode - 55210937", "55210937"),
    ("Use OTP 662019 to finish signing in", "662019"),
]
KEPT = ["Zip code: 54401", "Error code 1603 during setup", "Order 48291 ships Tuesday, total $1,204.50",
        "Call 555-0142 after 5 PM"]


class Scrub(unittest.TestCase):
    def test_sign_in_codes_are_taken_out(self) -> None:
        for text, code in CODES:
            with self.subTest(text=text):
                out = rules.scrub(text)
                self.assertNotIn(code, out)
                self.assertNotIn(code.replace(" ", ""), out.replace(" ", ""))

    def test_other_numbers_stay(self) -> None:
        for text in KEPT:
            with self.subTest(text=text):
                self.assertEqual(rules.scrub(text), text)


@unittest.skipUnless(importlib.util.find_spec("aiohttp"), "needs aiohttp")
class Button(unittest.TestCase):
    def test_explain_sends_no_code_to_the_model(self) -> None:
        from basil.companion import host

        seen: list[str] = []

        async def ask(_brain: Any, _job: str, _system: str, user: str, *_: Any, **__: Any) -> tuple[str, str]:
            seen.append(user)
            return "It is a sign-in code.", "cloud"

        class Clock:
            def now(self) -> datetime:
                return datetime(2026, 12, 17, 9, 0)

        class App:
            db = brain = None
            clock = Clock()

        beside = object.__new__(host.Beside)
        beside.basil = App()
        real, host.jobs.ask = host.jobs.ask, ask
        try:
            asyncio.run(beside.do({"action": "explain", "look": {"title": "Messages", "text": CODES[0][0]}}))
        finally:
            host.jobs.ask = real
        self.assertEqual(len(seen), 1)
        self.assertNotIn("482913", seen[0])


if __name__ == "__main__":
    unittest.main()
