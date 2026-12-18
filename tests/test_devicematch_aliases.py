"""Spoken aliases: one entity acts; a shared alias names the clash; an unknown one says so."""
import unittest

from basil.hal import devicematch as dm

ENTS = [
    {"entity_id": "light.bed_lamp", "name": "Bedside Lamp", "area": "Bedroom", "aliases": ["night light"]},
    {"entity_id": "light.hall_lamp", "name": "Hall Lamp", "area": "Hall", "aliases": ["Night Light"]},
    {"entity_id": "light.desk", "name": "Desk Light", "area": "Office", "aliases": ["reading light"]},
]


class Aliases(unittest.TestCase):
    def test_alias_resolves_to_one_entity(self):
        r = dm.match("the reading light", ENTS)
        self.assertEqual((r["result"], r["matches"], r["tier"]), ("one", ["light.desk"], 1))

    def test_shared_alias_names_the_clash(self):
        r = dm.match("night light", ENTS)
        self.assertEqual(r["result"], "several")
        self.assertEqual(r["matches"], ["light.bed_lamp", "light.hall_lamp"])
        self.assertEqual(r["say"], "Two things are called night light: the bedroom one and the hall one.")

    def test_three_way_clash(self):
        ents = ENTS[:2] + [{"entity_id": "light.k", "name": "Kitchen Lamp", "area": "Kitchen",
                            "aliases": ["night light"]}]
        r = dm.match("night light", ents)
        self.assertEqual(r["say"], "Three things are called night light: the bedroom one, the hall one "
                                   "and the kitchen one.")

    def test_unknown_alias_says_so(self):
        r = dm.match("sauna heater", ENTS)
        self.assertEqual(r["result"], "none")
        self.assertIn("sauna heater", r["say"])

    def test_names_without_aliases_still_work(self):
        r = dm.match("desk light", ENTS)
        self.assertEqual(r["matches"], ["light.desk"])


if __name__ == "__main__":
    unittest.main()
