"""A fresh install with no key and no model on this PC: setup step 1 says no key is needed, so nothing else may say
"No API key", and the overnight self-check doesn't raise the brain while setup hasn't got to the model yet."""
from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

from basil.selfcheck import SelfCheck
from basil.servicemap import Heartbeats, _brain
from basil.unchecked import not_checked

ROOT = Path(__file__).resolve().parents[1]


def _node(db, mode: str):  # type: ignore[no-untyped-def]
    basil = SimpleNamespace(brain=SimpleNamespace(available=False, mode=lambda: mode), settings=SimpleNamespace(model=""))
    return _brain(basil, Heartbeats(db, SimpleNamespace(now=time.time)), time.time())


def test_no_key_and_no_model_says_no_model_yet_and_is_not_a_failure(db) -> None:  # type: ignore[no-untyped-def]
    n = _node(db, "claude")
    assert (n["status"], n["detail"]) == ("amber", "no model yet")
    assert not_checked([n]) == []


def test_no_key_with_the_model_on_this_pc_is_healthy(db) -> None:  # type: ignore[no-untyped-def]
    assert (lambda n: (n["status"], n["detail"]))(_node(db, "local")) == ("green", "on this PC")


def test_the_overnight_check_raises_nothing_for_the_brain_before_setup(db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    told: list[str] = []
    node = _node(db, "claude")
    check = SelfCheck(db, SimpleNamespace(now=lambda: __import__("datetime").datetime(2026, 12, 17, 4, 30)), tmp_path,
                      services=lambda: [node], jobs=lambda: [], notify=lambda kind, text: told.append(text))
    assert not any(c["key"] == "svc:brain" for c in check.run()["checks"])
    assert not any("Brain" in t for t in told)


def test_no_screen_or_line_says_no_api_key() -> None:
    for rel in ("hud/src/App.tsx", "basil/systems.py", "basil/servicemap.py", "basil/unchecked.py"):
        assert "no api key" not in (ROOT / rel).read_text(encoding="utf-8").lower(), rel
    app = (ROOT / "hud/src/App.tsx").read_text(encoding="utf-8")
    assert app.count("No model yet") == 2 and 'setTab("Today")}>No model yet' in app
