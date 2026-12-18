"""The process that reads a dropped document gets no key, token or PIN (security review, SR34)."""
from __future__ import annotations

import importlib.util
import json
import os
import unittest

SECRETS = {"ANTHROPIC_API_KEY": "not-a-real-key", "BASIL_API_TOKEN": "not-a-real-key", "HA_TOKEN": "not-a-real-key",
           "BASIL_PIN_HASH": "not-a-real-key", "GARMIN_PASSWORD": "not-a-real-key"}


def names(_data: bytes) -> dict[str, str]:
    """Run inside the reader's own process: the names of what it was handed."""
    return {"text": json.dumps(sorted(os.environ)), "note": ""}


@unittest.skipUnless(importlib.util.find_spec("PIL") and importlib.util.find_spec("pypdf"), "needs the app's packages")
class ReaderEnvironment(unittest.TestCase):
    def setUp(self) -> None:
        self.before = {k: os.environ.get(k) for k in SECRETS}
        os.environ.update(SECRETS)

    def tearDown(self) -> None:
        for k, v in self.before.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_no_secret_reaches_the_reader(self) -> None:
        from basil.cos import docsin_read

        got = docsin_read.run_limited(b"x", "tests.test_docs_reader_env:names")
        handed = json.loads(got["text"] or "null")
        self.assertIsInstance(handed, list, got)
        self.assertEqual(sorted(set(SECRETS) & set(handed)), [])

    def test_the_reader_still_reads(self) -> None:
        from basil.cos import docsin_read

        got = docsin_read.run_limited(b"Water bill due 2026-12-30, total $41.20", "basil.cos.docsin_read:txt")
        self.assertIn("Water bill", got["text"], got)


if __name__ == "__main__":
    unittest.main()
