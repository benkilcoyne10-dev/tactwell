"""Noticing the home never keeps a lock, the garage, the alarm or a camera, also when the name runs the words together (security review, SR35)."""
from __future__ import annotations

import unittest

from basil.senses.history import read

NEVER = [("frontdoorlock", ""), ("garagedoor", ""), ("ring_doorbell", ""), ("plug_3", "SmartLock power"),
         ("porch_cam", "Porchcamera power"), ("relay_1", "GarageOpener")]
KEPT = [("kitchen_coffee", "Coffee maker"), ("hall_clock", "Hall clock"), ("desk_lamp", "Desk lamp")]


class NeverKept(unittest.TestCase):
    def test_locks_garage_and_cameras_are_never_kept(self) -> None:
        for kind in ("switch", "door"):
            for key, name in NEVER:
                with self.subTest(kind=kind, key=key, name=name):
                    self.assertIsNone(read({"kind": kind, "id": key, "state": {"on": True, "open": True, "name": name}}))

    def test_ordinary_plugs_are_kept(self) -> None:
        for key, name in KEPT:
            with self.subTest(key=key):
                self.assertEqual(read({"kind": "switch", "id": key, "state": {"on": True, "name": name}}),
                                 ("switch", key, "on"))


if __name__ == "__main__":
    unittest.main()
