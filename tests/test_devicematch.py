import json
import os
import random
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(os.path.dirname(HERE), "basil", "hal")  # Claude Duet D13-6
sys.path.insert(0, HERE)

from basil.hal import devicematch as dm  # noqa: E402
from devicematch_houses import HOUSE_A, HOUSE_B, HOUSE_C  # noqa: E402

# (house, spoken, domain, room, result, entity ids)
CASES = [
    # exact, cleanup
    ("A", "bedroom lamp", None, None, "one", ["light.bedroom_lamp"]),
    ("A", "bedroom light", None, None, "one", ["light.bedroom_light"]),
    ("A", "the bedroom lamp please", None, None, "one", ["light.bedroom_lamp"]),
    ("A", "Bedroom Lamp!", None, None, "one", ["light.bedroom_lamp"]),
    ("A", "my desk lamp", None, None, "one", ["light.office_desk"]),
    ("A", "office desk lamp", None, None, "one", ["light.office_desk"]),
    ("A", "kitchen speaker", None, None, "one", ["media_player.kitchen_speaker"]),
    ("A", "coffee maker", None, None, "one", ["switch.coffee"]),
    ("A", "front door lock", None, None, "one", ["lock.front"]),
    ("A", "garage door", None, None, "one", ["cover.garage"]),
    ("A", "house alarm", None, None, "one", ["alarm_control_panel.house"]),
    ("A", "bathroom mirror light", None, None, "one", ["light.bath_mirror"]),
    ("A", "dining room chandelier", None, None, "one", ["light.dining"]),
    # rooms and plurals
    ("A", "kitchen lights", None, None, "several", ["light.kitchen_ceiling", "light.kitchen_counter"]),
    ("A", "kitchen light", None, None, "several", ["light.kitchen_ceiling", "light.kitchen_counter"]),
    ("A", "bathroom lights", None, None, "one", ["light.bath"]),
    ("A", "bathroom mirror lights", None, None, "one", ["light.bath_mirror"]),
    ("A", "ceiling light", None, None, "several", ["light.kitchen_ceiling", "light.living_room_ceiling"]),
    ("A", "ceiling light", None, "Kitchen", "one", ["light.kitchen_ceiling"]),
    ("A", "ceiling light", None, "Office", "several", ["light.kitchen_ceiling", "light.living_room_ceiling"]),
    ("A", "living room blinds", None, None, "one", ["cover.living_blinds"]),
    ("A", "living room blind", None, None, "one", ["cover.living_blinds"]),
    ("A", "porch light", None, None, "one", ["light.porch"]),
    ("A", "lamp", None, None, "several", ["light.bedroom_lamp", "light.guest", "light.living_room_lamp"]),
    ("A", "lamp", None, "Guest Room", "one", ["light.guest"]),
    ("A", "fan", None, None, "several", ["fan.bedroom", "switch.office_fan"]),
    ("A", "fan", "fan", None, "one", ["fan.bedroom"]),
    ("A", "thermostat", None, None, "one", ["climate.main"]),
    ("A", "tree plug", None, None, "one", ["switch.tree"]),
    # lamp vs light, synonyms
    ("A", "guest room light", None, None, "one", ["light.guest"]),
    ("A", "living room television", None, None, "one", ["media_player.living_tv"]),
    ("A", "living room shades", None, None, "one", ["cover.living_blinds"]),
    ("A", "holiday tree outlet", None, None, "one", ["switch.tree"]),
    ("A", "desk light", None, None, "one", ["light.office_desk"]),
    ("A", "hallway lamp", None, None, "one", ["light.hall"]),
    # mishearings
    ("A", "kitchen lite", None, None, "several", ["light.kitchen_ceiling", "light.kitchen_counter"]),
    ("A", "dinning room chandelier", None, None, "one", ["light.dining"]),
    ("A", "bedroom lamb", None, None, "one", ["light.bedroom_lamp"]),
    ("A", "coffee maiker", None, None, "one", ["switch.coffee"]),
    ("A", "kitchin speaker", None, None, "one", ["media_player.kitchen_speaker"]),
    ("A", "porch lihgt", None, None, "one", ["light.porch"]),
    # sensitive devices never act on a loose match
    ("A", "frunt door lock", None, None, "confirm", ["lock.front"]),
    ("A", "front door", None, None, "confirm", ["lock.front"]),
    ("A", "garage dor", None, None, "confirm", ["cover.garage"]),
    ("A", "garage", None, None, "confirm", ["cover.garage"]),
    ("A", "house alarm system", None, None, "none", []),
    ("A", "door lock", None, None, "several", ["lock.back", "lock.front"]),
    # none
    ("A", "basement light", None, None, "none", []),
    ("A", "pool pump", None, None, "none", []),
    ("A", "", None, None, "none", []),
    ("A", "the", None, None, "none", []),
    ("A", "bedroom lamp", "switch", None, "none", []),
    # numbers
    ("B", "lamp 2", None, None, "one", ["light.lamp_2"]),
    ("B", "lamp two", None, None, "one", ["light.lamp_2"]),
    ("B", "lamp to", None, None, "one", ["light.lamp_2"]),
    ("B", "lamp too", None, None, "one", ["light.lamp_2"]),
    ("B", "second lamp", None, None, "one", ["light.lamp_2"]),
    ("B", "lamp number 3", None, None, "one", ["light.lamp_3"]),
    ("B", "lamp3", None, None, "one", ["light.lamp_3"]),
    ("B", "lamp 4", None, None, "none", []),
    ("B", "lamps", None, None, "several", ["light.lamp_1", "light.lamp_2", "light.lamp_3"]),
    ("B", "lamp", None, "Bedroom", "one", ["light.lamp_3"]),
    ("B", "smart plug four", None, None, "one", ["switch.plug_d"]),
    ("B", "smart plug for", None, None, "one", ["switch.plug_d"]),
    ("B", "smart plug", None, None, "several", ["switch.plug_a", "switch.plug_b", "switch.plug_c",
                                                 "switch.plug_d", "switch.plug_e"]),
    ("B", "smart plug 6", None, None, "none", []),
    ("B", "kitchen lights", None, None, "one", ["light.kitchen_lights"]),
    ("B", "ceiling light", None, None, "several", ["light.ceiling", "light.ceiling_2"]),
    ("B", "bedroom ceiling light", None, None, "one", ["light.ceiling_2"]),
    ("B", "l e d strip", None, None, "one", ["light.strip"]),
    ("B", "LED strip", None, None, "one", ["light.strip"]),
    ("C", "lamp", None, None, "none", []),
]
HOUSES = {"A": HOUSE_A, "B": HOUSE_B, "C": HOUSE_C}


class CaseTests(unittest.TestCase):
    def test_cases(self):
        self.assertGreaterEqual(len(CASES), 60)
        for house, spoken, domain, room, result, ids in CASES:
            with self.subTest(spoken=spoken, house=house, room=room):
                r = dm.match(spoken, HOUSES[house], domain=domain, room=room)
                self.assertEqual((r["result"], r["matches"]), (result, ids), r)


class RuleTests(unittest.TestCase):
    def test_result_agrees_with_matches(self):
        for house, spoken, domain, room, _, _ in CASES:
            r = dm.match(spoken, HOUSES[house], domain=domain, room=room)
            n = len(r["matches"])
            want = {"one": n == 1, "confirm": n == 1, "several": n > 1, "none": n == 0}[r["result"]]
            self.assertTrue(want, (spoken, r))
            self.assertEqual(r["say"] == "", r["result"] == "one")

    def test_numbers_never_cross(self):
        ents = [{"entity_id": "light.l%d" % i, "name": "Lamp %d" % i} for i in range(1, 13)]
        for i in range(1, 13):
            r = dm.match("lamp %d" % i, ents)
            self.assertEqual(r["matches"], ["light.l%d" % i])
        self.assertEqual(dm.match("lamp 13", ents)["result"], "none")

    def test_sensitive_devices_only_act_on_exact(self):
        rng = random.Random(7)
        sens = [e for e in HOUSE_A if dm._sensitive(e)]
        self.assertEqual(len(sens), 4)
        for e in sens:
            name = e["name"].lower()
            for _ in range(40):
                chars = list(name)
                i = rng.randrange(len(chars))
                chars[i] = rng.choice("abcdefghijklmnopqrstuvwxyz ")
                spoken = "".join(chars)
                r = dm.match(spoken, HOUSE_A)
                if r["result"] == "one" and r["matches"][0] == e["entity_id"]:
                    self.assertEqual(r["tier"], 1, spoken)

    def test_higher_tier_wins_without_asking(self):
        r = dm.match("bedroom lamp", HOUSE_A)
        self.assertEqual((r["result"], r["tier"]), ("one", 1))

    def test_ask_lists_at_most_three_names(self):
        r = dm.match("smart plug", HOUSE_B)
        self.assertIn("one of 2 more", r["say"])
        self.assertEqual(r["say"].count("Smart Plug"), 3)

    def test_duplicate_names_say_the_area(self):
        self.assertEqual(dm.match("ceiling light", HOUSE_B)["say"],
                         "Which one: Ceiling Light in Kitchen or Ceiling Light in Bedroom?")

    def test_none_repeats_what_was_heard(self):
        self.assertEqual(dm.match("pool pump", HOUSE_A)["say"], "I couldn't find a device called pool pump.")

    def test_plural_flag(self):
        self.assertTrue(dm.match("kitchen lights", HOUSE_A)["plural"])
        self.assertFalse(dm.match("kitchen light", HOUSE_A)["plural"])

    def test_clean(self):
        self.assertEqual(dm.clean("The Living-Room's Lamps!")[0], ["living", "room", "lamp"])
        self.assertEqual(dm.clean("lamp number two")[0], ["lamp", "2"])
        self.assertEqual(dm.clean("switches")[0], ["switch"])
        self.assertEqual(dm.clean("glass")[0], ["glass"])

    def test_big_house_is_fast(self):
        rng = random.Random(3)
        rooms = ["Room %d" % i for i in range(40)]
        kinds = ["Lamp", "Light", "Fan", "Plug", "Speaker"]
        ents = [{"entity_id": "light.e%d" % i, "name": "%s %s %d" % (rng.choice(rooms), rng.choice(kinds), i),
                 "area": rng.choice(rooms)} for i in range(2000)]
        t = time.time()
        for _ in range(20):
            dm.match("room 7 lamp", ents)
        self.assertLess(time.time() - t, 10)

    def test_command_line(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "ents.json")
        with open(p, "w") as f:
            json.dump(HOUSE_B, f)
        out = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "devicematch.py"), p, "lamp two"],
                             capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out)["matches"], ["light.lamp_2"])


if __name__ == "__main__":
    unittest.main()
