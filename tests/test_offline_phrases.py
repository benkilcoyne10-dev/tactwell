"""Internet down: every instant phrase (the built-ins and each "Try:" line Basil has shipped) answers or says it
needs the line; none raises or hangs."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from basil.app import BasilApp
from basil.cos.capmap import BUILTINS, TRY

CHANGELOG = Path(__file__).resolve().parents[1] / "CHANGELOG_AUTO.md"


class _LineDown:
    """A model client with no line: any use of it fails the way an unplugged one does."""

    def __getattr__(self, name: str) -> Any:
        return self

    def __call__(self, *a: Any, **k: Any) -> Any:
        raise ConnectionError("the internet is down")


def _phrases() -> list[str]:
    said = [b["say"] for b in BUILTINS]
    if CHANGELOG.is_file():  # the overnight log is the private build's; the export has the built-in phrases only
        said += [m["say"] for line in CHANGELOG.read_text(encoding="utf-8").splitlines() if (m := TRY.match(line))]
    return list(dict.fromkeys(said))


async def test_every_instant_phrase_answers_with_the_internet_down(settings) -> None:  # type: ignore[no-untyped-def]
    app = BasilApp(settings, client=_LineDown(), background=False)
    app.netwatch.online = False
    bad: list[str] = []
    try:
        for phrase in _phrases():
            try:
                reply = await asyncio.wait_for(app.chat(phrase, session="zz-test", source="voice"), 10)
                if not reply.get("text"):
                    bad.append(f"{phrase}: said nothing")
            except Exception as exc:  # noqa: BLE001 - collect them all, so one run names every gap
                bad.append(f"{phrase}: {type(exc).__name__}: {exc}")
    finally:
        app.db.close()
    assert not bad, "\n".join(bad)
