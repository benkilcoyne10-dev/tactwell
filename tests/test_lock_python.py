"""scripts/lock_python.py: requirements.lock pins every installed package with PyPI's sha256 hashes, and --check
reports drift. PyPI is mocked; no network."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("lock_python", ROOT / "scripts" / "lock_python.py")
lock = importlib.util.module_from_spec(_spec)
sys.modules["lock_python"] = lock
_spec.loader.exec_module(lock)  # type: ignore[union-attr]

A = "a" * 64
B = "b" * 64
C = "c" * 64


def _payload(*hashes: str) -> dict:
    return {"urls": [{"filename": f"f{i}.whl", "digests": {"sha256": h, "md5": "x"}} for i, h in enumerate(hashes)]}


def test_names_normalize() -> None:
    assert lock.norm("PyYAML") == "pyyaml"
    assert lock.norm("Typing_Extensions") == lock.norm("typing.extensions") == lock.norm("typing--extensions") \
        == "typing-extensions"


def test_hashes_are_every_file_sorted_and_valid() -> None:
    assert lock.hashes_from(_payload(B, A, B, "not-a-hash", "")) == [A, B]
    assert lock.hashes_from({}) == []


def test_build_asks_pypi_for_the_exact_version_and_lists_what_it_lacks() -> None:
    asked = []

    def fetch(url: str) -> dict:
        asked.append(url)
        if "basil-local" in url:
            raise OSError("404")
        return _payload(A, B) if "aiohttp" in url else _payload(C)

    pins, missing = lock.build({"aiohttp": "3.14.5", "pyyaml": "6.0.3", "basil-local": "0.1"}, fetch)
    assert "https://pypi.org/pypi/aiohttp/3.14.5/json" in asked
    assert pins == [("aiohttp", "3.14.5", [A, B]), ("pyyaml", "6.0.3", [C])]
    assert missing == ["basil-local==0.1"]


def test_render_is_pip_hash_format_and_parses_back() -> None:
    text = lock.render([("aiohttp", "3.14.5", [A, B]), ("pyyaml", "6.0.3", [C])], ["basil-local==0.1"])
    assert "aiohttp==3.14.5 \\\n    --hash=sha256:" + A + " \\\n    --hash=sha256:" + B + "\n" in text
    assert "pyyaml==6.0.3 \\\n    --hash=sha256:" + C + "\n" in text  # the last hash of a pin has no continuation
    assert "# not on PyPI, left out: basil-local==0.1" in text
    assert lock.parse(text) == {"aiohttp": ("3.14.5", [A, B]), "pyyaml": ("6.0.3", [C])}


def test_drift_names_changed_added_and_removed() -> None:
    pinned = {"aiohttp": ("3.14.5", [A]), "numpy": ("2.3.0", [B]), "gone": ("1.0", [C])}
    out = lock.drift(pinned, {"aiohttp": "3.14.5", "numpy": "2.4.0", "newpkg": "0.2"})
    assert out == ["gone: in the lock (1.0) but not installed", "numpy: lock has 2.3.0, installed 2.4.0",
                   "newpkg: installed (0.2) but not in the lock"]
    assert lock.drift(pinned, {"aiohttp": "3.14.5", "numpy": "2.3.0", "gone": "1.0"}) == []


def test_installed_reads_this_environment_without_the_installer() -> None:
    have = lock.installed()
    assert "pytest" in have and "pip" not in have


def test_check_without_a_lock_says_so(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(lock, "LOCK", tmp_path / "requirements.lock")
    assert lock.main(["--check"]) == 1
    assert "run --write" in capsys.readouterr().out


def test_write_then_check_round_trip(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(lock, "LOCK", tmp_path / "requirements.lock")
    monkeypatch.setattr(lock, "installed", lambda: {"aiohttp": "3.14.5", "local-thing": "0.1"})
    monkeypatch.setattr(lock, "fetch_json", lambda url: (_ for _ in ()).throw(OSError()) if "local" in url
                        else _payload(A))
    monkeypatch.setattr(lock.build, "__defaults__", (lock.fetch_json,))
    assert lock.main(["--write"]) == 0
    assert lock.main(["--check"]) == 0  # the left-out local package isn't reported as drift
    out = capsys.readouterr().out
    assert "1 packages pinned with hashes" in out and "matches .venv" in out


def test_upgrade_brief_refreshes_the_lock() -> None:
    from basil.cos.depupgrades import brief

    text = brief({"ecosystem": "PyPI", "name": "aiohttp", "from": "3.14.5", "to": "3.14.6", "id": "up-x", "ids": []})
    assert "scripts\\lock_python.py --write" in text
    npm = brief({"ecosystem": "npm", "name": "vite", "from": "8.4.0", "to": "8.4.1", "id": "up-y", "ids": []})
    assert "lock_python" not in npm
