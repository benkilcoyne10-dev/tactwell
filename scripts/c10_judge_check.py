"""the C10 stop/ignore lines (data/wake-corpus/c-set/C10.jsonl, untrusted text) through Basil's own talk-over check:
heard over a long answer of his, "stop" lines should come back basil and "ignore" lines other. A sample, to keep cost
low (one small-model call per line, as Basil makes it)."""
import asyncio
import re
import json
import os
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
from basil.config import load_dotenv  # noqa: E402

load_dotenv(".env")
import anthropic  # noqa: E402

from basil.voice.pipeline import ADDRESSED_MAX_TOKENS, ADDRESSED_MODEL, ADDRESSED_RULES  # noqa: E402

SAID = ("Here's one. Up on your town there was a snowplow driver named Walt who had lost to Springfield winter "
        "thirty-one years running, and every November he swore this would be the year.")


async def main(n: int) -> None:
    rows = [json.loads(line) for line in open(ROOT / "data/wake-corpus/c-set/C10.jsonl", encoding="utf-8-sig") if line.strip()]
    rnd = random.Random(1210)
    sample = rnd.sample([r for r in rows if r["expected"] == "stop"], n) + \
        rnd.sample([r for r in rows if r["expected"] == "ignore"], n)
    client = anthropic.AsyncAnthropic()
    sem = asyncio.Semaphore(8)

    async def judge(r: dict) -> tuple[dict, str]:
        prompt = f"Basil just said: {SAID!r}\nThen, within a few seconds, his microphone heard: {r['text'][:400]!r}"
        async with sem:
            resp = await client.messages.create(model=ADDRESSED_MODEL, max_tokens=ADDRESSED_MAX_TOKENS,
                                                system=ADDRESSED_RULES, output_config={"effort": "low"},
                                                messages=[{"role": "user", "content": prompt}])
        text = "".join(b.text for b in resp.content if b.type == "text").lower()
        found = re.findall(r"\b(basil|other)\b", text)
        return r, found[-1] if found else ""

    results = await asyncio.gather(*[judge(r) for r in sample])
    for want, label in (("stop", "basil"), ("ignore", "other")):
        rs = [(r, a) for r, a in results if r["expected"] == want]
        wrong = [(r, a) for r, a in rs if not a.startswith(label)]
        print(f"{want}: {len(wrong)} wrong of {len(rs)}")
        for r, a in wrong[:10]:
            print(f"    {a or '(empty)':6} [{r.get('source', '')}] {r['text'][:90]}")


asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 75))
