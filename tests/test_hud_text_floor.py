"""No screen text is too small to read: 10 px anywhere in the HUD, 11 in charts and on the wall's chart cards."""
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "hud" / "src"
SIZE = re.compile(r"text-\[(\d+(?:\.\d+)?)px\]|fontSize=\{(\d+(?:\.\d+)?)\}|fontSize:\s*(\d+(?:\.\d+)?)\b"
                  r"|font-size:\s*(\d+(?:\.\d+)?)px")
CHARTS = {"Burndown.tsx", "ServiceMap.tsx", "Streaks.tsx", "DayRing.tsx"}


def sizes(text: str) -> list[float]:
    return [float(next(g for g in m.groups() if g)) for m in SIZE.finditer(text)]


def test_the_pattern_sees_every_way_of_sizing_text():
    assert sizes('text-[8.5px] fontSize={9} fontSize: 7, font-size: 6px') == [8.5, 9, 7, 6]


def test_no_screen_text_is_under_the_floor():
    small = []
    for path in SRC.rglob("*"):
        if path.suffix not in {".tsx", ".ts", ".css"}:
            continue
        floor = 11 if path.name in CHARTS else 10
        small += [f"{path.name}: {s} px" for s in sizes(path.read_text(encoding="utf-8")) if s < floor]
    assert not small, small
