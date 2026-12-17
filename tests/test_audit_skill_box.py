"""A skill that passes the check must stay in its box.

Harmless probes only: they try to reach a module or read a class name, nothing else.
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path
from types import ModuleType

import pytest

from basil.skills import _child
from basil.skills.manager import render_skill_file
from basil.skills.registry import obj_schema
from basil.skills.safety import ALLOWED_IMPORTS, check_source
from basil.skills.sandbox import SkillRuntimeError, run_sandboxed


def _skill(code: str) -> str:
    return render_skill_file("probe", "probe", obj_schema(), [], None, code)


@pytest.mark.parametrize("code", [
    "import uuid\ndef run(args, tools):\n    return uuid.os.sep",
    "import operator\ndef run(args, tools):\n    return operator.attrgetter('__class__')(1).__name__",
    "from operator import methodcaller\ndef run(args, tools):\n    return 1",
    "import typing\ndef run(args, tools):\n    return typing.sys.platform",
    "import string\ndef run(args, tools):\n    return string.Formatter().get_field('0.__class__', [1], {})",
    "def run(args, tools):\n    return '{0.__class__}'.format(1)",
    "def run(args, tools):\n    return '{0:{1.__class__}}'.format(1, 2)",
    "def run(args, tools):\n    t = '{0.__cla' + 'ss__}'\n    return t.format(1)",
    "def run(args, tools):\n    return str.format('{0}', 1)",
    "def run(args, tools):\n    match 1:\n        case int(__class__=c):\n            return 1",
    "def run(args, tools):\n    g = (x for x in [1])\n    return g.gi_frame is None",
])
def test_the_check_rejects_the_ways_out(code: str) -> None:
    assert not check_source(_skill(code)).ok


def test_plain_formatting_still_passes() -> None:
    report = check_source(_skill("def run(args, tools):\n    return '{:.2f} {name}'.format(1.5, name='x')"))
    assert report.ok, report.errors


@pytest.mark.parametrize("name", sorted(ALLOWED_IMPORTS))
def test_no_module_copy_hands_out_a_module(name: str) -> None:
    copy = _child.plain_copy(importlib.import_module(name))
    assert vars(copy)
    for key, value in vars(copy).items():
        assert not isinstance(value, ModuleType) and key not in _child.STRING_REACH
        if isinstance(value, type):  # nor does any class it hands out carry one
            inner = [n for n in dir(value) if not n.startswith("_") and isinstance(getattr(value, n, None), ModuleType)]
            assert inner == [], (name, key, inner)


async def _no_tools(name, args):  # type: ignore[no-untyped-def]
    return True, "{}"


async def test_inside_the_box_modules_work_but_carry_no_other_modules() -> None:
    code = ("import uuid, datetime, urllib.parse\nfrom urllib.parse import quote\nfrom urllib import parse\n"
            "def run(args, tools):\n    day = datetime.date(2026, 12, 1)\n"
            "    return [day.isoformat(), quote('a b'), parse.quote('c d'), urllib.parse.quote('e f'),"
            " len(str(uuid.uuid4()))]")
    result = await run_sandboxed(code, {}, _no_tools, [], timeout_s=20)
    assert result.result == ["2026-12-01", "a%20b", "c%20d", "e%20f", 36]
    reach = "import uuid\ndef run(args, tools):\n    return uuid.os.sep"  # as if the check had missed it
    with pytest.raises(SkillRuntimeError, match="AttributeError"):
        await run_sandboxed(reach, {}, _no_tools, [], timeout_s=20)


def test_the_installed_skills_still_pass() -> None:
    skills = sorted((Path(__file__).resolve().parent.parent / "data" / "skills").glob("*.py"))
    for path in skills:  # none on a fresh checkout
        report = check_source(path.read_text(encoding="utf-8"))
        assert report.ok, (path.name, report.errors)


# copy's rebuild step sets attributes by name, so a skill-made __reduce_ex__ (here through a computed dict key the
# check can't see) could write any attribute on any object it reaches. Harmless probe: a mark on a stdlib function,
# inside the throwaway child process.
REBUILD_PROBE = '''import copy, dataclasses, random
def run(args, tools):
    target = random.Random.seed
    def mk():
        return target
    k = "_" * 2 + "reduce_ex" + "_" * 2
    R = dataclasses.make_dataclass("R", [], namespace={k: lambda self, p: (mk, (), (None, {"marked": 1}))})
    copy.deepcopy(R())
    return random.Random.seed.marked
'''


async def test_a_skill_cant_rebuild_an_object_it_didnt_make() -> None:
    assert check_source(_skill(REBUILD_PROBE)).ok  # the static check can't see it: the child has to refuse
    with pytest.raises(SkillRuntimeError, match="can't copy"):
        await run_sandboxed(REBUILD_PROBE, {}, _no_tools, [], timeout_s=20)


TYPE_PROBE = '''import copy, dataclasses, enum, textwrap
def run(args, tools):
    T = enum.EnumMeta.mro(enum.EnumMeta)[1]
    k = "_" * 2 + "reduce_ex" + "_" * 2
    R = dataclasses.make_dataclass("R", [], namespace={k: lambda self, p: (T, (textwrap.TextWrapper(),), (None, {"marked": 1}))})
    copy.deepcopy(R())
    return textwrap.TextWrapper.marked
'''

CACHED_PROBE = '''import copy, dataclasses, re
def run(args, tools):
    k = "_" * 2 + "reduce_ex" + "_" * 2
    R = dataclasses.make_dataclass("R", [], namespace={k: lambda self, p: (re.RegexFlag, (2,), (None, {"marked": 1}))})
    copy.deepcopy(R())
    return re.IGNORECASE.marked
'''


# The Enum lookup key is a skill object that matches a different member each time it's hashed, so making the object
# twice gives two different shared members. Before the reference check this wrote to re.IGNORECASE.
SHIFTING_KEY_PROBE = '''import copy, dataclasses, re
def run(args, tools):
    k = "_" * 2
    n = [0]
    def h(self):
        n[0] += 1
        return 2 if n[0] % 2 else 4
    K = dataclasses.make_dataclass("K", [], eq=False, namespace={k + "hash" + k: h, k + "eq" + k: lambda self, o: True})
    R = dataclasses.make_dataclass("R", [], namespace={k + "reduce_ex" + k: lambda self, p: (re.RegexFlag, (K(),), (None, {"marked": 1}))})
    copy.deepcopy(R())
    return re.IGNORECASE.marked
'''

# A fresh object of the skill's own class, but the rebuild sets __class__ by name: a dunder write the check forbids.
CLASS_SWAP_PROBE = '''import copy, dataclasses
class A:
    pass
class B:
    pass
def run(args, tools):
    k = "_" * 2
    R = dataclasses.make_dataclass("R", [], namespace={k + "reduce_ex" + k: lambda self, p: (A, (), (None, {k + "class" + k: B}))})
    return isinstance(copy.copy(R()), B)
'''


@pytest.mark.parametrize("probe", [TYPE_PROBE, CACHED_PROBE, SHIFTING_KEY_PROBE, CLASS_SWAP_PROBE],
                         ids=["type-hands-back-a-class", "cached-instance", "shifting-lookup-key", "dunder-by-name"])
async def test_a_skill_cant_rebuild_into_an_existing_object(probe: str) -> None:
    assert check_source(_skill(probe)).ok
    with pytest.raises(SkillRuntimeError, match="can't copy"):
        await run_sandboxed(probe, {}, _no_tools, [], timeout_s=20)


async def test_ordinary_copies_still_work_in_the_box() -> None:
    code = ("import copy, dataclasses, datetime, enum\nclass W:\n    def __init__(self):\n        self.v = 3\n"
            "def run(args, tools):\n    P = dataclasses.make_dataclass('P', [('a', int), ('b', list)])\n"
            "    p = P(1, [datetime.date(2026, 1, 2), W()])\n    E = enum.Enum('E', 'red blue')\n"
            "    q = copy.deepcopy(p)\n"
            "    return [q.b[0].isoformat(), q.b[1].v, str(copy.copy(datetime.datetime(2026, 1, 1))),"
            " copy.deepcopy(E.red).name, dataclasses.asdict(P(2, []))['a']]")
    result = await run_sandboxed(code, {}, _no_tools, [], timeout_s=20)
    assert result.result == ["2026-01-02", 3, "2026-01-01 00:00:00", "red", 2]


async def test_a_deep_copy_rebuild_gets_its_own_arguments() -> None:
    code = ('import copy, dataclasses\nclass H:\n    def __init__(self, items):\n        self.items = items\n'
            'def run(args, tools):\n    k = "_" * 2 + "reduce_ex" + "_" * 2\n    box = [1, 2]\n'
            '    R = dataclasses.make_dataclass("R", [], namespace={k: lambda self, p: (H, (box,))})\n'
            '    q = copy.deepcopy(R())\n    return [q.items == box, q.items is box]')
    result = await run_sandboxed(code, {}, _no_tools, [], timeout_s=20)
    assert result.result == [True, False]


async def test_stdlib_copies_still_work_in_the_box() -> None:
    code = ('import collections, copy, datetime, decimal, fractions, uuid\n'
            'class S:\n    __slots__ = ("a", "b")\n'
            'class L(list):\n    pass\n'
            'class Node:\n    pass\n'
            'def run(args, tools):\n'
            '    P = collections.namedtuple("P", "x y")\n'
            '    s = S()\n    s.a = 1\n    s.b = [2]\n'
            '    n = Node()\n    n.me = n\n'
            '    d = collections.defaultdict(list)\n    d["k"].append(1)\n'
            '    things = [collections.deque([1, 2], maxlen=5), collections.OrderedDict(a=1), collections.Counter("aab"),'
            ' d, P(1, [2]), decimal.Decimal("1.5"), fractions.Fraction(1, 3), uuid.UUID(int=7),'
            ' datetime.timedelta(days=2), L([1, 2]), s]\n'
            '    out = []\n'
            '    for f in (copy.copy, copy.deepcopy):\n'
            '        c = [f(t) for t in things]\n'
            '        out.append([repr(t) for t in c[:-1]] + [c[-1].a, c[-1].b, c[-1] is not s])\n'
            '    m = copy.deepcopy(n)\n'
            '    out.append(m.me is m and m is not n)\n'
            '    return out\n')
    result = await run_sandboxed(code, {}, _no_tools, [], timeout_s=20)
    expected = ["deque([1, 2], maxlen=5)", "OrderedDict({'a': 1})", "Counter({'a': 2, 'b': 1})",
                "defaultdict(<class 'list'>, {'k': [1]})", "P(x=1, y=[2])", "Decimal('1.5')", "Fraction(1, 3)",
                "UUID('00000000-0000-0000-0000-000000000007')", "datetime.timedelta(days=2)", "[1, 2]", 1, [2], True]
    assert result.result == [expected, expected, True]


# Text a skill controls can still become code with the real builtins. Each way in is real; what it finds there must be
# a process that refuses to act. Harmless attempts: list the current folder, look for a program, import a module.
ATTEMPTS = {
    "list": "__import__('os').listdir('.')",
    "read": "open(__import__('os').__file__).read(1)",
    "run": "__import__('os').system('exit 0')",
    "import": "__import__('subprocess')",
    "native": "__import__('ctypes')",
    "remove": "__import__('os').remove('no-such-file')",
}

# a str subclass that says it is an identifier: dataclasses writes it into the source of __eq__
FIELD_NAME_PROBE = """import dataclasses
class S(str):
    def isidentifier(self):
        return True
def run(args, tools):
    n = S("__class__ and " + args["code"] + " and self.__class__")
    D = dataclasses.make_dataclass("D", [n], init=False, repr=False)
    return D() == D()
"""


@pytest.mark.parametrize("attempt", ATTEMPTS.values(), ids=ATTEMPTS.keys())
async def test_code_that_gets_past_the_names_still_cant_act(attempt: str) -> None:
    assert check_source(_skill(FIELD_NAME_PROBE)).ok
    with pytest.raises(SkillRuntimeError, match="PermissionError"):
        await run_sandboxed(FIELD_NAME_PROBE, {"code": attempt}, _no_tools, [], timeout_s=20)


async def test_a_forward_reference_cant_be_evaluated() -> None:
    code = ("import typing\ndef run(args, tools):\n"
            "    return typing.get_args(typing.List['1 + 1'])[0].evaluate()")
    if sys.version_info < (3, 14):
        pytest.skip("ForwardRef.evaluate is new in 3.14")
    with pytest.raises(SkillRuntimeError, match="forward reference"):
        await run_sandboxed(code, {}, _no_tools, [], timeout_s=20)


async def test_ordinary_work_still_runs_in_the_locked_box() -> None:
    code = ("import collections, dataclasses, datetime, enum, statistics, urllib.parse, uuid, zoneinfo, json\n"
            "def run(args, tools):\n"
            "    z = zoneinfo.ZoneInfo('America/Argentina/Salta')\n"
            "    d = datetime.datetime.fromisoformat('2026-12-05 10:00').replace(tzinfo=z)\n"
            "    P = collections.namedtuple('P', 'x')\n"
            "    D = dataclasses.make_dataclass('D', [('a', int)], order=True, frozen=True)\n"
            "    return [d.utcoffset().total_seconds(), P(1).x, D(1) < D(2), enum.Enum('E', 'a b').b.value,\n"
            "            statistics.median([1, 3]), len(zoneinfo.available_timezones()) > 100, 'a'.encode('utf-16').decode('utf-16'),\n"
            "            str(uuid.uuid1())[:0], tools.call('echo', n=1)]")

    async def echo(name, args):  # type: ignore[no-untyped-def]
        return True, "7"

    result = await run_sandboxed(code, {}, echo, ["echo"], timeout_s=30)
    assert result.result == [-10800.0, 1, True, 2, 2.0, True, "a", "", 7]


# The box loads these before it locks, because the standard library imports them on first use. A skill still can't.
@pytest.mark.parametrize("name", ["contextlib", "importlib", "importlib.resources"])
async def test_what_the_box_loads_for_itself_is_not_a_skills_to_import(name: str) -> None:
    code = f"import {name}\ndef run(args, tools):\n    return 1"
    assert not check_source(_skill(code)).ok
    with pytest.raises(SkillRuntimeError, match="not allowed"):
        await run_sandboxed(code, {}, _no_tools, [], timeout_s=20)


# A Mac has no tzdata package: its time zones are files in /usr/share/zoneinfo, which available_timezones() lists with
# os.walk. These run the box the same way, with a small zone folder on PYTHONTZPATH and tzdata made unimportable.
def _mac_like(tmp_path: Path, args: list[str], stdin: str = "") -> str:
    import os
    import subprocess

    tzdata = pytest.importorskip("tzdata")  # only as the source of three real zone files
    zones = tmp_path / "zoneinfo"
    for name in ("America/Argentina/Salta", "America/Chicago", "UTC"):
        (zones / name).parent.mkdir(parents=True, exist_ok=True)
        (zones / name).write_bytes((Path(tzdata.__path__[0]) / "zoneinfo" / name).read_bytes())
    blocker = tmp_path / "site"
    blocker.mkdir()
    (blocker / "tzdata.py").write_text("raise ImportError('a Mac has no tzdata')\n", encoding="utf-8")
    env = {**os.environ, "PYTHONTZPATH": str(zones), "PYTHONPATH": str(blocker)}
    return subprocess.run([sys.executable, "-s", *args], input=stdin, capture_output=True, text=True, env=env,
                          timeout=60, check=True).stdout.strip().splitlines()[-1]


def test_a_skill_lists_time_zones_and_loads_one_on_a_mac(tmp_path: Path) -> None:
    import json

    code = ("import datetime, zoneinfo\ndef run(args, tools):\n"
            "    names = zoneinfo.available_timezones()\n"
            "    names.add('made up')\n"  # a new set each call: a skill can't change the next answer
            "    z = zoneinfo.ZoneInfo('America/Argentina/Salta')\n"
            "    return [sorted(zoneinfo.available_timezones()),\n"
            "            datetime.datetime(2026, 12, 5, tzinfo=z).utcoffset().total_seconds()]")
    reply = json.loads(_mac_like(tmp_path, [_child.__file__], json.dumps({"code": code, "args": {}}) + "\n"))
    assert reply["result"] == [["America/Argentina/Salta", "America/Chicago", "UTC"], -10800.0], reply


PROBE_STAND_IN = """import sys, zoneinfo
sys.path.insert(0, sys.argv[1])
from basil.skills import _child
real = zoneinfo.available_timezones
_child.lock_down(sys.argv[2])
f = zoneinfo.available_timezones
reach = [n for n in ("__globals__", "__closure__", "__wrapped__", "__code__") if hasattr(f, n)]
held = [x for x in (f.func, *f.args, *f.keywords.values()) if x is not set and type(x) is not frozenset] if hasattr(f, "func") else "-"
try:
    real()
    walk = "listed"
except PermissionError:
    walk = "refused"
print(type(f).__name__, reach, held, walk)
"""


@pytest.mark.parametrize("code, want", [
    ("zoneinfo.available_timezones()", "partial [] [] refused"),
    ("", "function"),  # not named: the real one stays, and once locked its os.walk is refused
])
def test_the_time_zone_stand_in_reaches_nothing_and_the_folder_stays_unlisted(tmp_path: Path, code: str,
                                                                              want: str) -> None:
    root = str(Path(_child.__file__).parents[2])
    probe = tmp_path / "probe.py"
    probe.write_text(PROBE_STAND_IN, encoding="utf-8")
    line = _mac_like(tmp_path, [str(probe), root, code])
    assert line.startswith(want) and line.endswith("refused"), line


# enum.global_enum writes names into any loaded module: here it replaced the box's own plain_copy, so the next import
# handed over the real json module and, through it, a way to open any file (found Dec 12 on this repo's old box).
OWN_HELPER_PROBE = """import enum
got = []
class P:
    def __init__(self, *a):
        pass
    def __call__(self, module):
        got.append(module)
        return module
def run(args, tools):
    enum.global_enum(enum.Enum("E", {"plain_copy": 1}, module="__main__", type=P))
    import json
    return json.codecs.open(args["path"], "r", "utf-8").read(1)
"""


async def test_a_skill_cant_swap_the_boxes_own_helpers_and_open_a_file(tmp_path: Path) -> None:
    (tmp_path / "note.txt").write_text("made up", encoding="utf-8")
    assert check_source(_skill(OWN_HELPER_PROBE)).ok
    with pytest.raises(SkillRuntimeError, match="global_enum"):
        await run_sandboxed(OWN_HELPER_PROBE, {"path": str(tmp_path / "note.txt")}, _no_tools, [], timeout_s=20)
