"""Every module in basil/ must load on the oldest Python the README and pyproject.toml allow.

Python 3.12 lets an f-string's braces hold a backslash or the f-string's own quote mark; 3.10 and 3.11 stop
with a SyntaxError. basil/voice/__init__.py imports voice/pipeline.py, and basil/app.py imports basil.voice,
so one such f-string there stops Basil from starting at all on 3.11."""

import sys
import tempfile
import token
import tokenize
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "basil"


def newer_fstrings(path: Path, base: Path) -> list[str]:
    """Strings inside f-string braces that hold a backslash or the f-string's own quote (3.12's tokenizer sees them)."""
    found, quotes = [], []
    with path.open("rb") as f:
        for tok in tokenize.tokenize(f.readline):
            if tok.type == token.FSTRING_START:
                body = tok.string.lstrip("rRfFbBuU")
                if any(body.startswith(q) for q in quotes):  # an f-string inside one with the same quote
                    found.append(f"{path.relative_to(base).as_posix()}:{tok.start[0]}")
                quotes.append(body[:3] if body[:3] in ('"""', "'''") else body[:1])
            elif tok.type == token.FSTRING_END:
                quotes.pop()
            elif quotes and tok.type == token.STRING:
                inner = tok.string.lstrip("rRbBuU")
                if "\\" in tok.string or any(inner.startswith(q) for q in quotes):
                    found.append(f"{path.relative_to(base).as_posix()}:{tok.start[0]}")
    return found


class OldestPython(unittest.TestCase):
    def test_every_module_compiles_on_this_python(self) -> None:
        bad = []
        for path in sorted(ROOT.rglob("*.py")):
            try:
                compile(path.read_bytes(), str(path), "exec", dont_inherit=True)
            except SyntaxError as e:
                bad.append(f"{path.relative_to(ROOT.parent).as_posix()}:{e.lineno} {e.msg}")
        self.assertEqual(bad, [])

    @unittest.skipIf(sys.version_info < (3, 12), "this Python's compile check above already covers it")
    def test_no_fstring_that_only_312_reads(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sample = Path(tmp) / "sample.py"
            sample.write_text("a = f\"{x.strip('\\n')}\"\n"     # backslash: line 1
                              "b = f'{x.rstrip('.')}'\n"         # its own quote: line 2
                              "c = f\"{x.rstrip('.')}\"\n"       # fine before 3.12
                              'd = f"""{", ".join(x)}"""\n'      # fine before 3.12
                              "e = f'{f'{x}'}'\n", encoding="utf-8")  # a nested f-string, same quote: line 5
            self.assertEqual(newer_fstrings(sample, Path(tmp)), ["sample.py:1", "sample.py:2", "sample.py:5"])
        found = [hit for path in sorted(ROOT.rglob("*.py")) for hit in newer_fstrings(path, ROOT.parent)]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
