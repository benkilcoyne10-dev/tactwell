"""Audit of Nov 30, X1 (research/audit-2026-11-30.md): a skill that passes the check must stay in its box.

Harmless probes only: they try to reach a module or read a class name, nothing else.
"""
from __future__ import annotations

import importlib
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
