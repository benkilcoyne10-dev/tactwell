"""A full disk while the app starts (after an update, its database changes are the first writes): one plain
sentence and exit code 4, not a traceback. Any other error at start still comes out as it is."""
from __future__ import annotations

import contextlib
import errno
import io
import sqlite3
import sys
import tempfile
import types
import unittest
from argparse import Namespace
from pathlib import Path
from unittest import mock

import basil.__main__ as main


class DiskFullAtStart(unittest.TestCase):
    def serve_with(self, exc: BaseException) -> tuple[int, str]:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)  # Windows: the start lock may still be open
        self.addCleanup(tmp.cleanup)
        settings = main.Settings(data_dir=Path(tmp.name) / "data")

        def failing(*_: object, **__: object) -> None:
            raise exc

        # stand-ins for the app and its server, so only cmd_serve's own handling runs (no app packages needed)
        app_mod = types.ModuleType("basil.app")
        app_mod.BasilApp = failing  # type: ignore[attr-defined]
        server_mod = types.ModuleType("basil.server")
        server_mod.PortTaken = type("PortTaken", (OSError,), {})  # type: ignore[attr-defined]
        server_mod.serve = lambda *a, **k: None  # type: ignore[attr-defined]
        out = io.StringIO()
        with mock.patch.dict(sys.modules, {"basil.app": app_mod, "basil.server": server_mod}), \
                mock.patch.object(main, "above_normal_priority", lambda: False), \
                mock.patch.object(main, "watch_python_pauses", lambda *a, **k: None), \
                contextlib.redirect_stdout(out):
            code = main.cmd_serve(settings, Namespace(host="127.0.0.1", port=8765))
        return code, out.getvalue()

    def test_sqlite_full_is_one_plain_line(self) -> None:
        code, said = self.serve_with(sqlite3.OperationalError("database or disk is full"))
        self.assertEqual(code, 4)
        self.assertIn("disk is full", said)
        self.assertIn("Free some space", said)
        self.assertNotIn("Traceback", said)

    def test_no_space_left_from_a_file_write(self) -> None:
        code, said = self.serve_with(OSError(errno.ENOSPC, "No space left on device"))
        self.assertEqual(code, 4)
        self.assertIn("disk is full", said)

    def test_a_full_disk_behind_another_error(self) -> None:
        try:
            try:
                raise OSError(errno.ENOSPC, "No space left on device")
            except OSError as inner:
                raise RuntimeError("the store didn't open") from inner
        except RuntimeError as outer:
            wrapped = outer
        self.assertEqual(self.serve_with(wrapped)[0], 4)

    def test_other_errors_are_not_hidden(self) -> None:
        with self.assertRaises(sqlite3.OperationalError):
            self.serve_with(sqlite3.OperationalError("no such table: reminders"))
        with self.assertRaises(PermissionError):
            self.serve_with(PermissionError(errno.EACCES, "Access is denied"))


if __name__ == "__main__":
    unittest.main()
