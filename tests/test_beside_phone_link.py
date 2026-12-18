"""Windows' Phone Link shows the phone's texts, so it is read only "this once", like any chat app (security review, SR33)."""
from __future__ import annotations

import unittest

from basil.companion import rules


class PhoneLink(unittest.TestCase):
    def test_phone_link_is_a_chat_app(self) -> None:
        for exe in (r"C:\Program Files\WindowsApps\Microsoft.YourPhone_1.0\PhoneExperienceHost.exe", "YourPhone.exe"):
            with self.subTest(exe=exe):
                self.assertEqual(rules.why_not(exe), rules.CHAT_WHY)

    def test_read_this_once_still_reads_it(self) -> None:
        self.assertEqual(rules.why_not("PhoneExperienceHost.exe", once=True), "")


if __name__ == "__main__":
    unittest.main()
