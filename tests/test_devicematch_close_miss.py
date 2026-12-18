"""A spoken name that is only close to two or three real names asks which; one clear best acts."""
import unittest

from basil.hal import devicematch as dm

ENTS = [
    {"entity_id": "light.office_lamp", "name": "Office Lamp", "area": "Office"},
    {"entity_id": "light.office_light", "name": "Office Light", "area": "Office"},
    {"entity_id": "light.porch", "name": "Front Porch Light", "area": "Porch"},
    {"entity_id": "lock.front", "name": "Front Door Lock", "area": "Hall"},
]


class CloseMiss(unittest.TestCase):
    def test_two_close_names_ask_which(self):
        for spoken in ("office lihgt", "officee lamb", "offise ligth"):
            r = dm.match(spoken, ENTS)
            self.assertEqual(r["result"], "several", spoken)
            self.assertEqual(r["matches"], ["light.office_lamp", "light.office_light"], spoken)
            self.assertIn("Office Lamp or Office Light", r["say"])

    def test_one_clear_best_still_acts(self):
        r = dm.match("porch lihgt", ENTS)
        self.assertEqual((r["result"], r["matches"]), ("one", ["light.porch"]))

    def test_exact_name_never_asks(self):
        r = dm.match("office light", ENTS)
        self.assertEqual(r["result"], "one")

    def test_never_more_than_three_names_said(self):
        ents = [{"entity_id": "light.l%d" % i, "name": "Office Light%s" % s}
                for i, s in enumerate(("", " A", " B", " C", " D"))]
        r = dm.match("offise ligth", ents)
        self.assertEqual(r["result"], "several")
        self.assertIn("more", r["say"])

    def test_lock_near_miss_is_not_guessed(self):
        r = dm.match("frunt dor lok", ENTS)
        self.assertNotEqual(r["result"], "one")


if __name__ == "__main__":
    unittest.main()
