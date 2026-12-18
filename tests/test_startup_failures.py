"""One background service failing to start never takes Basil down, and what start() begins, stop() ends."""
import inspect
import re

from basil.app import BasilApp


def test_a_failing_service_is_logged_and_the_next_one_still_starts(caplog) -> None:  # type: ignore[no-untyped-def]
    ran: list[str] = []

    class Broken:
        def start(self) -> None:
            raise RuntimeError("bad data")

    BasilApp._begin(Broken().start)
    BasilApp._begin(lambda: ran.append("next"))
    assert ran == ["next"] and "starting Broken failed" in caplog.text


async def test_an_async_start_really_runs_and_its_failure_is_logged(caplog) -> None:  # type: ignore[no-untyped-def]
    import asyncio

    ran: list[str] = []

    class Later:
        async def start(self) -> None:
            ran.append("started")

    class BrokenLater:
        async def start(self) -> None:
            raise RuntimeError("bad data")

    BasilApp._begin(Later().start)
    BasilApp._begin(BrokenLater().start)
    for _ in range(3):
        await asyncio.sleep(0)
    assert ran == ["started"] and "starting BrokenLater failed" in caplog.text and not BasilApp._starting


def test_the_hotkey_window_is_started_with_the_app() -> None:
    assert "self._begin(self.beside.start)" in inspect.getsource(BasilApp.start)


def test_every_started_service_is_stopped() -> None:
    started = set(re.findall(r"self\._begin\(self\.(\w+)\.start", inspect.getsource(BasilApp.start)))
    stop = inspect.getsource(BasilApp.stop)
    assert len(started) > 40
    # focus ends through shutdown(); the others in this set are in stop() by name
    assert not {n for n in started if not re.search(rf"self\.{n}\b", stop)}


def test_every_task_start_creates_is_cancelled_by_stop() -> None:
    created = set(re.findall(r"self\.(_\w+_task) = ", inspect.getsource(BasilApp.start)))
    stop = inspect.getsource(BasilApp.stop)
    assert created and all(f'"{name}"' in stop for name in created)
