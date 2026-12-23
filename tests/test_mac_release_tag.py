"""The Mac install line must fetch from the release it belongs to. A beta is tagged like v0.2.3-beta.1 and marked as
a pre-release, so neither "v" plus the version nor GitHub's releases/latest leads to its files."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")
@pytest.mark.parametrize("tag, want", [("v0.2.3-beta.1", "v0.2.3-beta.1"), ("", "v0.2.3")])
def test_install_sh_downloads_from_its_own_release(tmp_path: Path, tag: str, want: str) -> None:
    (tmp_path / "arm64.mb").write_text("1\n")
    (tmp_path / "arm64.sha256").write_text("ab\n")
    (tmp_path / "tactwell-0.2.3-macos-arm64.tar.gz").write_bytes(b"x")
    env = {**os.environ, "REPO": "example/tactwell", "TAG": tag}
    made = subprocess.run(["bash", "scripts/build_mac_bundle.sh", "render", "0.2.3", tmp_path.as_posix()],
                          cwd=ROOT, env=env, capture_output=True, text=True, check=True).stdout
    assert f'TAG="{want}"' in made and "@TAG@" not in made
    assert 'INSTALL_URL="$RELEASES/$TAG/install.sh"' in made
    assert "$RELEASES/$TAG}/$file" in made and "releases/latest/" not in made
