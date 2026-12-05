"""Nightly model work through the Message Batches API: half price, with a 1-hour prompt cache.

The curiosity reflection, the scheduled weekly review and the nightly Rewind diary don't need an answer in
seconds, so their scheduled runs go through ``run_batched``: one request submitted as a batch (50% off all
tokens), polled until it ends, then read back. The system prompt carries a 1-hour cache breakpoint, so a
batch that waits in the queue can still hit the cache.

Nothing here is required: any failure (the API refuses batches, it takes longer than ``timeout_s``, the
request errors) returns ``None`` and the caller makes its usual live call. A status check that fails in
passing (the laptop slept, a short outage) is tried again: the batch is already paid for. A run interrupted
by a restart leaves its batch id in settings, and the next run for the same key picks that batch up instead
of paying twice. Runs the user asks for himself never wait on a batch.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Awaitable, Callable

log = logging.getLogger(__name__)

PENDING_PREFIX = "batch.pending."
RESUME_WITHIN_S = 23 * 3600  # results live 29 days, but a day-old answer is about a different day


def with_hour_cache(params: dict[str, Any]) -> dict[str, Any]:
    """The same request with a 1-hour cache breakpoint on the system prompt."""
    out = dict(params)
    system = out.get("system")
    if isinstance(system, str) and system:
        out["system"] = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral", "ttl": "1h"}}]
    elif isinstance(system, list) and system and isinstance(system[-1], dict):
        blocks = [dict(b) for b in system]
        blocks[-1]["cache_control"] = {"type": "ephemeral", "ttl": "1h"}
        out["system"] = blocks
    return out


def _get(obj: Any, name: str, default: Any = None) -> Any:
    return obj.get(name, default) if isinstance(obj, dict) else getattr(obj, name, default)


class BatchPending(Exception):
    """An accepted batch isn't finished: it may still be billed, so don't pay for a live call. Ask again later."""


async def run_batched(client: Any, params: dict[str, Any], key: str, db: Any = None, *,
                      poll_s: float = 60.0, timeout_s: float = 3 * 3600,
                      sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
                      time_fn: Callable[[], float] = time.time) -> Any | None:
    """Submit ``params`` as a one-request batch and wait for its message. None means "make the live call"; BatchPending means don't."""
    batches = getattr(getattr(client, "messages", None), "batches", None)
    if batches is None:
        return None
    setting = PENDING_PREFIX + key
    batch_id = ""
    if db is not None:
        try:
            saved = json.loads(db.get_setting(setting, "") or "{}")
        except ValueError:
            saved = {}
        if saved.get("id") and time_fn() - float(saved.get("at", 0)) < RESUME_WITHIN_S:
            batch_id = str(saved["id"])  # a restart cut the last wait short: collect that one
    try:
        if not batch_id:
            batch = await batches.create(requests=[{"custom_id": key[:64], "params": with_hour_cache(params)}])
            batch_id = str(_get(batch, "id"))
            if db is not None:
                db.set_setting(setting, json.dumps({"id": batch_id, "at": time_fn()}))
        started = time_fn()
        while True:
            try:
                batch = await batches.retrieve(batch_id)
                if _get(batch, "processing_status") == "ended":
                    message = None
                    async for item in await batches.results(batch_id):
                        result = _get(item, "result")
                        if _get(result, "type") == "succeeded":
                            message = _get(result, "message")
                        else:
                            log.warning("batch %s for %s came back %s", batch_id, key, _get(result, "type"))
                    _forget(db, setting)
                    return message
            except Exception as exc:  # noqa: BLE001
                if _final(exc):
                    raise
                log.warning("could not check batch %s for %s; trying again", batch_id, key, exc_info=True)
            if time_fn() - started > timeout_s:
                log.warning("batch %s for %s not back after %ss; cancelling", batch_id, key, timeout_s)
                try:
                    await batches.cancel(batch_id)  # only starts: the id is kept until the batch has ended
                except Exception:  # noqa: BLE001
                    log.warning("could not cancel batch %s for %s", batch_id, key, exc_info=True)
                raise BatchPending(batch_id)
            await sleep(poll_s)
    except BatchPending:
        raise
    except Exception:  # noqa: BLE001  (no batch access, the batch is gone): the live call still works
        log.warning("batched call for %s failed; making the live call", key, exc_info=True)
        _forget(db, setting)
        return None


async def collect_batched(client: Any, key: str, db: Any) -> Any | None:
    """Look once at a batch nobody is waiting on any more; never submits. Its message once it has ended with
    one, else None. The id is forgotten only when asking again can't change the answer."""
    setting = PENDING_PREFIX + key
    try:
        batch_id = str(json.loads(db.get_setting(setting, "") or "{}").get("id") or "")
        batches = client.messages.batches
        if not batch_id or _get(await batches.retrieve(batch_id), "processing_status") != "ended":
            return None
        message = None
        async for item in await batches.results(batch_id):
            result = _get(item, "result")
            if _get(result, "type") == "succeeded":
                message = _get(result, "message")
    except Exception as exc:  # noqa: BLE001
        if _final(exc):
            _forget(db, setting)
        log.warning("could not collect the batch for %s", key, exc_info=True)
        return None
    _forget(db, setting)
    return message


def _final(exc: Exception) -> bool:
    """An answer that asking again won't change: the API refused the request itself (not a limit or a timeout)."""
    code = getattr(exc, "status_code", None)
    return isinstance(code, int) and 400 <= code < 500 and code not in (408, 409, 429)


def _forget(db: Any, setting: str) -> None:
    if db is not None:
        db.set_setting(setting, "")
