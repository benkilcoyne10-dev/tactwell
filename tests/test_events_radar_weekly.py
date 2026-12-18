"""The events radar's weekly line: one event a week, and next week a different one.

This check was written inside basil/cos/eventsradar.py itself, where no test run ever finds it, and it used names
that module doesn't have. It lives here now, with a guard that no module under basil/ holds a test."""

import ast
import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

TZ = timezone(timedelta(hours=-6))
NOW = datetime(2026, 12, 1, 9, 0, tzinfo=TZ)  # a Tuesday
FEED = "https://example.invalid/placeholder-events.ics"
ICS = "\r\n".join([
    "BEGIN:VCALENDAR",
    "BEGIN:VEVENT", "UID:expo-1", "SUMMARY:Placeholder Fitness Expo", "DTSTART:20261210T100000",
    "LOCATION:Placeholder Hall", "END:VEVENT",
    "BEGIN:VEVENT", "UID:race-1", "SUMMARY:Placeholder Winter 5K", "DTSTART:20261212T080000",
    "LOCATION:Placeholder Park", "END:VEVENT",
    "END:VCALENDAR", ""])


class Settings:
    def __init__(self) -> None:
        self.values = {"events_radar:feeds": f'["{FEED}"]'}

    def get_setting(self, key: str) -> str | None:
        return self.values.get(key)

    def set_setting(self, key: str, value: str) -> None:
        self.values[key] = value


class Later:
    t = NOW

    def now(self) -> datetime:
        return self.t


async def fetch(url: str) -> str:
    assert url == FEED
    return ICS


class WeeklyLine(unittest.TestCase):
    def test_next_week_shows_a_different_event(self) -> None:
        try:
            from basil.cos.eventsradar import EventsRadar
        except ModuleNotFoundError as e:  # basil.cos pulls in the app's own requirements (Pillow and others)
            self.skipTest(f"needs the app's requirements: {e.name}")

        async def run() -> list[str]:
            clock = Later()
            radar = EventsRadar(Settings(), clock, fetch)
            seen = [(await radar.weekly_line())["uid"]]
            clock.t = datetime(2026, 12, 7, 9, 0, tzinfo=TZ)  # the next Monday, the expo still ahead
            seen.append((await radar.weekly_line())["uid"])
            clock.t = datetime(2026, 12, 9, 9, 0, tzinfo=TZ)  # same week: the same line again
            seen.append((await radar.weekly_line())["uid"])
            return seen

        self.assertEqual(asyncio.run(run()), ["expo-1", "race-1", "race-1"])

    def test_no_module_under_basil_holds_a_test(self) -> None:
        root = Path(__file__).resolve().parent.parent / "basil"
        found = []
        for path in sorted(root.rglob("*.py")):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except SyntaxError:  # a file this Python can't read is another test's to report
                continue
            found += [f"{path.relative_to(root.parent).as_posix()}:{n.lineno} {n.name}" for n in tree.body
                      if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
