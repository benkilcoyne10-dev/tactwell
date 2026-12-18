"""Time to first token on a spoken turn with the voice model unloaded (cold) and after the wake-word warm start.

    python -B evals/local_models/coldwarm.py --model TAG [--reps 3]

Runs this checkout's LocalEngine on a local Ollama. Unloads only the model it measures, and loads it back at the
end. Nothing is downloaded.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from basil.brain.local_engine import LocalEngine  # noqa: E402

URL = "http://127.0.0.1:11434/v1"
ASK = [{"role": "system", "content": "You are a home assistant. Answer in one short sentence."},
       {"role": "user", "content": "What's a good name for a cat?"}]


class _Bus:
    async def publish(self, *_a, **_k):
        return None


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--reps", type=int, default=3)
    a = ap.parse_args()
    eng = LocalEngine(_Bus(), None, URL, a.model, lambda: "")
    eng.use(a.model)
    eng.hw = {"tier": 2}
    await eng.tier(a.model)
    cold, warm, load = [], [], []
    for _ in range(a.reps):
        await eng._load(a.model, 0)
        await asyncio.sleep(2)
        await eng.reply(ASK, [], a.model, voice=True)
        cold.append(eng.stats["ttft_ms_last"])
        await eng._load(a.model, 0)
        await asyncio.sleep(2)
        eng._woke_at = 0.0
        t0 = time.perf_counter()
        await eng.warm_on_wake()
        load.append(round((time.perf_counter() - t0) * 1000))
        await eng.reply(ASK, [], a.model, voice=True)
        warm.append(eng.stats["ttft_ms_last"])
    await eng.keep_warm(a.model, "voice")
    print(json.dumps({"model": a.model, "cold_ttft_ms": statistics.median(cold),
                      "warm_start_ttft_ms": statistics.median(warm), "wake_load_ms": statistics.median(load),
                      "cold": cold, "warm": warm}))


if __name__ == "__main__":
    asyncio.run(main())
