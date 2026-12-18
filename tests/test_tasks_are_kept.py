"""asyncio only holds a weak reference to a task: one nobody keeps can be collected mid-run."""
import ast
import asyncio
from pathlib import Path
from unittest import mock

from basil.cos import namegrowth
from basil.cos.namegrowth import NameGrowth
from basil.voice.local_mic import LocalMicListener

PACKAGE = Path(__file__).resolve().parents[1] / "basil"
SPAWN = {"create_task", "ensure_future"}


def dropped(source: str) -> list[int]:
    """Lines that start a task and throw the handle away."""
    return [node.lineno for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
            and getattr(node.value.func, "attr", getattr(node.value.func, "id", "")) in SPAWN]


def test_the_rule_sees_a_dropped_task():
    assert dropped("loop.create_task(a())\nt = create_task(b())\ntg.add(ensure_future(c()))") == [1]


def test_no_background_task_is_dropped():
    bad = [f"{path.relative_to(PACKAGE)}:{line}" for path in PACKAGE.rglob("*.py")
           for line in dropped(path.read_text(encoding="utf-8-sig"))]
    assert not bad, f"keep a reference to these tasks: {bad}"

# ---- a background loop that hits one error must keep running

# awaited from a loop without their own try, each read and found to catch its own errors (or to be unable to fail)
SAFE_IN_A_LOOP = {"attempt", "tick", "_publish", "_link", "_sleep", "get", "_next", "_speak"}


def unguarded(source: str) -> list[tuple[str, str]]:
    """(function, awaited call) for each await in a spawned `while` loop that no broad try covers."""
    tree = ast.parse(source)
    spawned = {getattr(n.args[0].func, "attr", getattr(n.args[0].func, "id", "")) for n in ast.walk(tree)
               if isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", "")) in SPAWN
               and n.args and isinstance(n.args[0], ast.Call)}
    found: list[tuple[str, str]] = []

    def walk(node, name):
        if isinstance(node, ast.Try) and any(h.type is None or "Exception" in ast.unparse(h.type) for h in node.handlers):
            for child in [s for h in node.handlers for s in h.body] + node.orelse + node.finalbody:
                walk(child, name)
            return
        if isinstance(node, ast.Await) and isinstance(node.value, ast.Call):
            call = node.value.func
            called = getattr(call, "attr", getattr(call, "id", ""))
            if ast.unparse(call) not in ("asyncio.sleep", "asyncio.wait_for") and called not in SAFE_IN_A_LOOP:
                found.append((name, called))
        for child in ast.iter_child_nodes(node):
            walk(child, name)

    for fn in ast.walk(tree):
        if isinstance(fn, ast.AsyncFunctionDef) and fn.name in spawned:
            for loop in (x for x in ast.walk(fn) if isinstance(x, ast.While)):
                for statement in loop.body:
                    walk(statement, fn.name)
    return found


def test_the_loop_rule_sees_an_unguarded_await():
    bad = "async def loop():\n    while True:\n        await work()\ncreate_task(loop())"
    good = ("async def loop():\n    while True:\n        try:\n            await work()\n"
            "        except Exception:\n            pass\ncreate_task(loop())")
    assert unguarded(bad) == [("loop", "work")] and unguarded(good) == []


def test_no_background_loop_dies_on_one_error():
    bad = [f"{path.relative_to(PACKAGE)}: {name} awaits {called}" for path in PACKAGE.rglob("*.py")
           for name, called in unguarded(path.read_text(encoding="utf-8-sig"))]
    assert not bad, f"catch and log inside the loop: {bad}"


def test_the_name_growth_loop_outlives_an_error():
    calls = []

    async def run():
        radar = NameGrowth.__new__(NameGrowth)
        radar._task = None

        async def refresh():
            calls.append(1)
            if len(calls) == 1:
                raise ValueError("bad reading")
            raise asyncio.CancelledError

        async def no_wait(_seconds):
            return None

        radar.refresh = refresh
        with mock.patch.object(namegrowth.asyncio, "sleep", no_wait):
            radar.start()
            await asyncio.gather(radar._task, return_exceptions=True)

    asyncio.run(run())
    assert len(calls) == 2


def test_the_mic_watchdog_starts_again_after_an_error():
    calls = []

    async def run():
        mic = LocalMicListener.__new__(LocalMicListener)
        mic.WATCH_EVERY_S = 0

        async def watch():
            calls.append(1)
            if len(calls) == 1:
                raise OSError("device list failed")

        mic._watch_mic = watch
        await mic._watch()

    asyncio.run(run())
    assert len(calls) == 2
