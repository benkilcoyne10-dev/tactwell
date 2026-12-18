"""No statement in basil/ sits after a return, raise, break or continue in the same block.

create_app ended with `return app` and then a second copy of some 290 lines of route setup that never ran: an edit
to that copy would look like a fix and change nothing."""

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "basil"
ENDS = (ast.Return, ast.Raise, ast.Break, ast.Continue)


def unreachable(tree: ast.AST) -> list[tuple[int, int]]:
    """(line of the ending statement, how many statements follow it) for every block that runs on past its end."""
    found = []
    for node in ast.walk(tree):
        for field in ("body", "orelse", "finalbody"):
            block = getattr(node, field, None)
            if not isinstance(block, list):
                continue
            for i, stmt in enumerate(block[:-1]):
                if isinstance(stmt, ENDS):
                    found.append((stmt.lineno, len(block) - i - 1))
                    break
    return found


class NoCodeAfterReturn(unittest.TestCase):
    def test_the_check_sees_dead_code(self) -> None:
        self.assertEqual(unreachable(ast.parse("def f():\n    return 1\n    x = 2\n")), [(2, 1)])
        self.assertEqual(unreachable(ast.parse("def f():\n    if a:\n        return 1\n    x = 2\n")), [])

    def test_basil_has_none(self) -> None:
        bad = []
        for path in sorted(ROOT.rglob("*.py")):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            except SyntaxError:  # a file this Python can't read is test_runs_on_oldest_python's to report
                continue
            bad += [f"{path.relative_to(ROOT.parent).as_posix()}:{line} ({n} statements never run)"
                    for line, n in unreachable(tree)]
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
