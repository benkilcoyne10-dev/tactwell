"""A small local model for small jobs, so routine labels don't cost a Claude call.

Off unless ``BASIL_LOCAL_MODEL`` points at an onnxruntime-genai model folder (for example Phi-4-mini-instruct
ONNX, INT4 CPU) *and* the ``onnxruntime-genai`` package imports. Nothing is installed or downloaded by Basil;
until both are there, every job simply goes to Claude as before.

The local model is never trusted on its own:
* every answer must be exactly one of the allowed labels, or it's thrown away;
* a slow reply (``timeout_s``) or any error falls back to Claude;
* callers only let it *skip* Claude where a wrong answer is cheap (see the inbox's noise pre-filter, which also
  needs the mail to look bulk before it's quietly filed).

The first job it takes is inbox triage's "is this just noise?" check. Stats (local answers, fallbacks, average
time) are kept for Systems.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)

Generator = Callable[[str, int], str]  # (prompt, max_new_tokens) -> text, run in a worker thread


def phi_prompt(system: str, user: str) -> str:
    """The chat format Phi-4-mini expects."""
    return f"<|system|>{system}<|end|><|user|>{user}<|end|><|assistant|>"


def ort_genai_generator(model_dir: str, cap_s: float = 8.0) -> Generator:
    """A generator over an onnxruntime-genai model folder; it stops writing ``cap_s`` after it starts, since nobody
    waits longer. Raises if the package or the model isn't there."""
    import onnxruntime_genai as og  # optional; only imported when BASIL_LOCAL_MODEL is set

    model = og.Model(model_dir)
    tokenizer = og.Tokenizer(model)

    def generate(prompt: str, max_new_tokens: int) -> str:
        deadline = time.monotonic() + cap_s
        params = og.GeneratorParams(model)
        tokens = tokenizer.encode(prompt)
        params.set_search_options(max_length=len(tokens) + max_new_tokens, do_sample=False)
        gen = og.Generator(model, params)
        gen.append_tokens(tokens)
        out: list[int] = []
        while not gen.is_done() and len(out) < max_new_tokens and time.monotonic() < deadline:
            gen.generate_next_token()
            out.append(int(gen.get_next_tokens()[0]))
        return str(tokenizer.decode(out))

    return generate


def pick_label(text: str, labels: list[str]) -> str | None:
    """The one allowed label the model answered with, or None (two different labels, or none, is no answer)."""
    found = {lab for lab in labels if re.search(rf"(?<![a-z_]){re.escape(lab)}(?![a-z_])", (text or "").lower())}
    return found.pop() if len(found) == 1 else None


class LocalBrain:
    def __init__(self, generator: Generator | None = None, name: str = "", timeout_s: float = 8.0) -> None:
        self._generate = generator
        self.name = name
        self.timeout_s = timeout_s
        self.error = ""
        self.stats = {"local": 0, "fallback": 0, "errors": 0, "ms_total": 0}
        self._job: asyncio.Future | None = None  # the latest generation; its thread runs on after a timeout

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "LocalBrain":
        env = dict(os.environ) if env is None else env
        path = (env.get("BASIL_LOCAL_MODEL") or "").strip()
        if not path:
            return cls()
        if not Path(path).is_dir():
            brain = cls(name=Path(path).name)
            brain.error = "the local model's folder was not found"
            return brain
        try:
            wait = float(env.get("BASIL_LOCAL_TIMEOUT_S") or 8.0)
            return cls(ort_genai_generator(path, wait), name=Path(path).name, timeout_s=wait)
        except Exception as exc:  # noqa: BLE001  (no package, blocked DLL, bad model: Claude keeps the job)
            log.warning("local model unavailable: %s", exc)
            brain = cls(name=Path(path).name)
            brain.error = f"{type(exc).__name__}: {exc}"[:200]
            return brain

    @property
    def available(self) -> bool:
        return self._generate is not None

    async def label(self, system: str, text: str, labels: list[str], max_new_tokens: int = 6) -> str | None:
        """One of ``labels`` for ``text``, or None (unavailable, busy, slow, error or an answer outside the list)."""
        if self._generate is None:
            return None
        if self._job is not None and not self._job.done():  # never a second generation on one model
            self.stats["fallback"] += 1
            return None
        start = time.perf_counter()
        prompt = phi_prompt(f"{system} Answer with exactly one word from: {', '.join(labels)}.", text[:3000])
        try:
            self._job = asyncio.ensure_future(asyncio.to_thread(self._generate, prompt, max_new_tokens))
            self._job.add_done_callback(lambda j: j.cancelled() or j.exception())  # a late error is already counted
            raw = await asyncio.wait_for(asyncio.shield(self._job), self.timeout_s)
        except Exception as exc:  # noqa: BLE001  (timeout included)
            self.stats["errors"] += 1
            self.stats["fallback"] += 1
            self.error = f"{type(exc).__name__}: {exc}"[:200] if str(exc) else type(exc).__name__
            return None
        answer = pick_label(raw, labels)
        if answer is None:
            self.stats["fallback"] += 1
            return None
        self.stats["local"] += 1
        self.stats["ms_total"] += round((time.perf_counter() - start) * 1000)
        return answer

    def status(self) -> dict[str, Any]:
        s = self.stats
        return {"on": self.available, "model": self.name, "error": self.error, "local_answers": s["local"],
                "fallbacks": s["fallback"], "errors": s["errors"],
                "avg_ms": round(s["ms_total"] / s["local"]) if s["local"] else None}


# ---------------------------------------------------------------------- inbox: the noise pre-filter
NOISE_SYSTEM = ("You sort the user's email. 'noise' means marketing, newsletters, promotions or automated notices with "
                "nothing for him to do. 'other' means anything a person wrote, anything with a deadline, a bill, a "
                "delivery, an account or security notice, or anything you're unsure about.")
_BULK = re.compile(r"unsubscribe|no-?reply|newsletter|marketing|promo|deals?@|news@|offers?@|view (it )?in (your )?browser",
                   re.IGNORECASE)


def looks_bulk(item: dict[str, Any]) -> bool:
    return bool(_BULK.search(f"{item.get('sender', '')} {item.get('snippet', '')}"))


async def local_noise(local: LocalBrain | None, item: dict[str, Any]) -> bool:
    """True only when the local model says noise *and* the mail looks like bulk mail. Anything else: Claude."""
    if local is None or not local.available or not looks_bulk(item):
        return False
    text = f"From: {item.get('sender', '')}\nSubject: {item.get('subject', '')}\n\n{str(item.get('snippet', ''))[:1200]}"
    return await local.label(NOISE_SYSTEM, text, ["noise", "other"]) == "noise"
