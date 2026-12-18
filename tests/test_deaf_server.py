"""One failed accept closes the listening socket on Windows: serve has to notice, not sit there unreachable."""

import asyncio

from basil.server import _watch_listener


async def test_only_a_failed_accept_ends_serve() -> None:
    loop = asyncio.get_running_loop()
    before = loop.get_exception_handler()
    seen: list[str] = []
    loop.set_exception_handler(lambda _loop, context: seen.append(context["message"]))
    try:
        deaf = _watch_listener(loop)
        loop.call_exception_handler({"message": "Task exception was never retrieved"})
        assert not deaf.is_set()
        loop.call_exception_handler({"message": "Accept failed on a socket", "exception": OSError(64, "gone")})
        assert deaf.is_set()
        assert len(seen) == 2  # the handler that was there still hears both
    finally:
        loop.set_exception_handler(before)
