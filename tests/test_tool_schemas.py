import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(os.path.dirname(HERE), "basil", "brain", "toolschemas")
sys.path.insert(0, ROOT)

import schemas  # noqa: E402

ENV = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")


def run(*args):
    return subprocess.run([sys.executable, "-B", os.path.join(ROOT, "schemas.py")] + list(args),
                          capture_output=True, text=True, env=ENV)


class Tools(unittest.TestCase):
    def setUp(self):
        self.tools = schemas.load()
        self.by = {t["name"]: t for t in self.tools}

    def test_twenty_tools_lint_clean(self):
        self.assertEqual(len(self.tools), 20)
        self.assertEqual(schemas.lint(self.tools), [])

    def test_groups_cover_the_ask(self):
        groups = {t["group"] for t in self.tools}
        self.assertEqual(groups, {"timers", "reminders", "lights", "scenes", "weather", "calendar", "notes", "music"})

    def test_existing_app_names_kept(self):
        for n, arg in [("set_reminder", "when"), ("control_device", "device"), ("get_calendar", "day"),
                       ("add_task", "title"), ("get_weather", "day")]:
            self.assertIn(arg, self.by[n]["parameters"]["properties"])

    def test_only_weather_needs_internet(self):
        self.assertEqual([t["name"] for t in self.tools if t["internet"]], ["get_weather"])

    def test_calendar_is_read_only(self):
        for t in self.tools:
            if t["group"] == "calendar":
                self.assertTrue(t["name"].startswith("get_"))

    def test_tools_json_matches_generator(self):
        with tempfile.TemporaryDirectory() as d:
            src = open(os.path.join(ROOT, "make_tools.py"), encoding="utf-8").read()
            src = src.replace('HERE = os.path.dirname(os.path.abspath(__file__))', f'HERE = {d!r}')
            p = os.path.join(d, "m.py")
            with open(p, "w", encoding="utf-8") as f:
                f.write(src)
            subprocess.run([sys.executable, "-B", p], check=True, capture_output=True, env=ENV)
            with open(os.path.join(d, "tools.json"), encoding="utf-8") as a, \
                    open(os.path.join(ROOT, "tools.json"), encoding="utf-8") as b:
                self.assertEqual(json.load(a), json.load(b))


class Validate(unittest.TestCase):
    def setUp(self):
        self.by = {t["name"]: t for t in schemas.load()}

    def kinds(self, name, args):
        return {p.kind for p in schemas.validate(self.by[name]["parameters"], args)}

    def test_kinds(self):
        self.assertEqual(self.kinds("set_timer", {}), {"missing"})
        self.assertEqual(self.kinds("set_timer", {"seconds": 5, "x": 1}), {"extra"})
        self.assertEqual(self.kinds("set_timer", {"seconds": "5"}), {"type"})
        self.assertEqual(self.kinds("set_timer", {"seconds": 0}), {"range"})
        self.assertEqual(self.kinds("set_timer", {"seconds": True}), {"type"})
        self.assertEqual(self.kinds("control_device", {"device": "a", "action": "dim"}), {"enum"})
        self.assertEqual(self.kinds("set_reminder", {"text": "x", "when": "tomorrow 6pm"}), {"pattern"})
        self.assertEqual(self.kinds("add_note", {"text": ""}), {"length"})

    def test_number_accepts_int_and_float(self):
        self.assertEqual(self.kinds("control_device", {"device": "a", "action": "set", "value": 40.5}), set())

    def test_paths_name_the_argument(self):
        p = schemas.validate(self.by["set_reminder"]["parameters"], {"text": "x"})
        self.assertEqual(p[0].path, "args.when")


class Formats(unittest.TestCase):
    def setUp(self):
        self.tools = schemas.load()

    def test_call_format_accepts_good_calls(self):
        f = schemas.call_format(self.tools)
        self.assertEqual(schemas.validate(f, {"tool": "set_timer", "args": {"seconds": 60}}), [])
        self.assertEqual(schemas.validate(f, {"tool": "none", "reply": "Hi."}), [])

    def test_call_format_ties_args_to_tool(self):
        f = schemas.call_format(self.tools)
        self.assertNotEqual(schemas.validate(f, {"tool": "set_timer", "args": {"device": "light.desk"}}), [])

    def test_call_format_without_reply(self):
        f = schemas.call_format(self.tools, allow_reply=False)
        self.assertNotEqual(schemas.validate(f, {"tool": "none", "reply": "Hi."}), [])

    def test_pick_format(self):
        f = schemas.pick_format(self.tools)
        self.assertEqual(len(f["properties"]["tool"]["enum"]), 21)
        self.assertEqual(schemas.validate(f, {"tool": "play_music"}), [])
        self.assertNotEqual(schemas.validate(f, {"tool": "play_song"}), [])

    def test_format_uses_only_supported_keywords(self):
        for path, sch in schemas._walk(schemas.call_format(self.tools), "f"):
            self.assertTrue(set(sch) <= schemas.KEYWORDS, path)


class Coerce(unittest.TestCase):
    def setUp(self):
        self.tools = schemas.load()
        self.by = {t["name"]: t for t in self.tools}

    def test_alias_and_string_number(self):
        args, fixes = schemas.coerce(self.by["set_light"], {"entity_id": "light.desk", "brightness_pct": "40%"})
        self.assertEqual(args, {"device": "light.desk", "brightness": 40})
        self.assertEqual([k for k, _ in fixes], ["arg_alias", "arg_alias", "string_number"])

    def test_alias_never_overwrites_real_argument(self):
        args, fixes = schemas.coerce(self.by["set_volume"], {"percent": 20, "volume": 90})
        self.assertEqual(args["percent"], 20)
        self.assertIn("volume", args)
        self.assertEqual(fixes, [])

    def test_words_are_not_turned_into_numbers(self):
        args, fixes = schemas.coerce(self.by["set_volume"], {"percent": "loud"})
        self.assertEqual(args, {"percent": "loud"})
        self.assertEqual(fixes, [])

    def test_fraction_not_forced_into_integer(self):
        args, fixes = schemas.coerce(self.by["set_timer"], {"seconds": "2.5"})
        self.assertEqual(args, {"seconds": "2.5"})

    def test_string_bool(self):
        args, fixes = schemas.coerce(self.by["set_light"], {"device": "light.a", "on": "false"})
        self.assertIs(args["on"], False)


class CheckCall(unittest.TestCase):
    def setUp(self):
        self.tools = schemas.load()

    def test_good_after_fix(self):
        name, args, fixes, probs = schemas.check_call(self.tools, '{"tool": "set_timer", "args": {"duration": "300"}}')
        self.assertEqual((name, args, probs), ("set_timer", {"seconds": 300}, []))
        self.assertEqual(len(fixes), 2)

    def test_unknown_tool(self):
        _, _, _, probs = schemas.check_call(self.tools, {"tool": "order_pizza", "args": {}})
        self.assertEqual(probs[0].kind, "unknown_tool")

    def test_not_json_and_bad_shape(self):
        self.assertEqual(schemas.check_call(self.tools, "Sure! I set it.")[3][0].kind, "not_json")
        self.assertEqual(schemas.check_call(self.tools, "[1]")[3][0].kind, "shape")

    def test_reply_needs_text(self):
        self.assertEqual(schemas.check_call(self.tools, {"tool": "none", "reply": " "})[3][0].kind, "missing")
        self.assertEqual(schemas.check_call(self.tools, {"tool": "none", "reply": "OK."})[3], [])


class Lint(unittest.TestCase):
    def setUp(self):
        self.tools = schemas.load()

    def bad(self, fn):
        t = copy.deepcopy(self.tools)
        fn(t)
        return schemas.lint(t)

    def test_catches(self):
        cases = {
            "not supported": lambda t: t[0]["parameters"]["properties"]["seconds"].update(format="int32"),
            "no minimum and maximum": lambda t: t[0]["parameters"]["properties"]["seconds"].pop("maximum"),
            "anchored": lambda t: t[3]["parameters"]["properties"]["when"].update(pattern="[0-9]+"),
            "unknown argument": lambda t: t[0]["aliases"].update(mins="minutes"),
            "no maxLength": lambda t: t[0]["parameters"]["properties"]["label"].pop("maxLength"),
            "additionalProperties": lambda t: t[0]["parameters"].pop("additionalProperties"),
            "bad example": lambda t: t[0]["examples"]["bad"].append({"seconds": 5}),
            "snake_case": lambda t: t[0].update(name="SetTimer"),
            "at most 20": lambda t: t.append(copy.deepcopy(t[0])),
        }
        for want, fn in cases.items():
            self.assertTrue(any(want in x for x in self.bad(fn)), want)


class Cli(unittest.TestCase):
    def test_lint_and_check(self):
        self.assertEqual(run("lint").returncode, 0)
        self.assertEqual(run("check", '{"tool": "skip_track", "args": {"direction": "next"}}').returncode, 0)
        r = run("check", '{"tool": "skip_track", "args": {"direction": "forward"}}')
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["problems"][0]["kind"], "enum")

    def test_format_prints_json(self):
        f = json.loads(run("format", "--two-step", "set_timer", "list_timers").stdout)
        self.assertEqual(f["properties"]["tool"]["enum"], ["set_timer", "list_timers", "none"])


if __name__ == "__main__":
    unittest.main()
