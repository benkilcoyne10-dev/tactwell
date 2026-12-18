"""A PC lookup that runs without the user's yes must not read a file that holds a sign-in or key."""
from __future__ import annotations

import unittest

from basil.pc import classify

HOME = "D:\\placeholder-home"

KEY_FILES = [
    f"Get-Content {HOME}\\.git-credentials",
    "type ~\\.git-credentials",
    f"Get-Content {HOME}\\.aws\\credentials",
    "cat ~/.aws/credentials",
    f"type {HOME}\\AppData\\Roaming\\GitHub CLI\\hosts.yml",
    f"Get-Content {HOME}\\.config\\gh\\hosts.yml",
    f"Get-Content {HOME}\\.docker\\config.json",
    f"type {HOME}\\.npmrc",
    f"type {HOME}\\.pypirc",
    f"type {HOME}\\_netrc",
    "Get-Content .\\.netrc",
    f"type {HOME}\\AppData\\Roaming\\postgresql\\pgpass.conf",
    f"type {HOME}\\.pgpass",
    f"Get-Content {HOME}\\AppData\\Roaming\\Mozilla\\Firefox\\Profiles\\placeholder.default\\logins.json",
    f"Get-Content {HOME}\\AppData\\Roaming\\Mozilla\\Firefox\\Profiles\\placeholder.default\\key4.db",
    f"Get-Content {HOME}\\AppData\\Roaming\\Microsoft\\Windows\\PowerShell\\PSReadLine\\ConsoleHost_history.txt",
    # quotes PowerShell drops still count
    f"Get-Content {HOME}\\.git-cre'dentials",
]

APP_FILES = [
    f"type {HOME}\\Tactwell\\data\\push_subscriptions.json",
    f"Get-Content {HOME}\\Downloads\\Tactwell-0.1.6\\data\\install-id",
]

STILL_READS = [
    f"Get-Content {HOME}\\Documents\\placeholder-notes.txt",
    "ipconfig",
    f"type {HOME}\\Documents\\aws-trip-notes.txt",
]


def wrong(commands: list[str], want: str) -> list[tuple[str, str]]:
    return [(c, got) for c in commands if (got := classify(c)) != want]


class CredentialFilesTest(unittest.TestCase):
    def test_files_that_hold_a_sign_in_are_refused(self) -> None:
        self.assertEqual(wrong(KEY_FILES, "never"), [])

    def test_the_apps_own_folder_waits_for_a_yes(self) -> None:
        self.assertEqual(wrong(APP_FILES, "change"), [])

    def test_ordinary_reads_still_run(self) -> None:
        self.assertEqual(wrong(STILL_READS, "read"), [])


if __name__ == "__main__":
    unittest.main()
