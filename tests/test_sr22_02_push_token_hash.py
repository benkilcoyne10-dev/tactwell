"""Only a hash of each notification button token is kept. The hash itself must not work as a token."""
from __future__ import annotations

import json
import unittest

from basil.push_actions import KEY, ActionTokens


class FakeDb:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        return self.values.get(key, default)

    def set_setting(self, key: str, value: str) -> None:
        self.values[key] = value


class StoredHashTest(unittest.TestCase):
    def setUp(self) -> None:
        self.now = 1_000_000.0
        self.db = FakeDb()
        self.tokens = ActionTokens(self.db, time_fn=lambda: self.now)

    def test_the_stored_hash_is_not_a_token(self) -> None:
        self.tokens.mint("plan_done", "placeholder-step")
        stored = next(iter(json.loads(self.db.values[KEY])))
        self.assertTrue(stored.startswith("h:"))
        self.assertIsNone(self.tokens.use(stored))

    def test_the_real_token_still_works_once(self) -> None:
        token = self.tokens.mint("plan_done", "placeholder-step")
        self.assertEqual(self.tokens.use(token)["kind"], "plan_done")
        self.assertIsNone(self.tokens.use(token))

    def test_a_token_from_before_hashing_still_works(self) -> None:
        self.db.values[KEY] = json.dumps({"placeholder-old-token": {"kind": "plan_done", "ref": "1",
                                                                    "exp": self.now + 60}})
        self.assertEqual(self.tokens.use("placeholder-old-token")["kind"], "plan_done")


if __name__ == "__main__":
    unittest.main()
