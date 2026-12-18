"""D27-8: the release build says how deep its deepest file is, and flags it when a deep folder can't hold it.

Windows stops at 259 characters for a full path, so the deeper the zip's own paths, the less room is left for
the folder the user extracts it in. The build now reports that room, so a new package with a very long file name
shows up before release, not on a user's PC.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "build_release.py"


def _load():
    spec = importlib.util.spec_from_file_location("build_release_d27", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_deepest_path_counts_like_windows(tmp_path):
    br = _load()
    deep = tmp_path / "runtime" / "python" / "Lib" / "site-packages" / "pkg"
    deep.mkdir(parents=True)
    (deep / "module_with_a_long_name.py").write_text("x = 1\n", encoding="ascii")
    (tmp_path / "start.ps1").write_text("", encoding="ascii")
    length, rel = br.deepest_path(str(tmp_path), "release")
    assert rel == "release\\runtime\\python\\Lib\\site-packages\\pkg\\module_with_a_long_name.py"
    assert length == len(rel)


def test_build_reports_the_room_left():
    br = _load()
    assert br.MAX_PATH == 259 and br.PATH_BUDGET < br.MAX_PATH - 80
    text = SCRIPT.read_text(encoding="utf-8")
    assert 'deep_len, deep_rel = deepest_path(root, folder or "release")' in text
    assert "deepest path: {deep_len} characters" in text
    assert "CHECK: the deepest path is over {PATH_BUDGET} characters" in text
    assert '"deepest_path": deep_len' in text
