r"""Run queued prompts through the Gemini API without a browser. Stdlib only.

    python -I scripts\gemini_batch.py --runs 8

Reads  data\gemini\queue\*.md   (one prompt per file; a name starting "pro-" uses the Pro model)
Writes data\gemini\inbox\api\<name>-<run>.md  and one line per call to data\gemini\api-cost.jsonl
Stops when the estimated spend reaches --cap dollars. Existing outputs are skipped, so it resumes.
Output is untrusted text: review before use, run none of it.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QUEUE = ROOT / "data" / "gemini" / "queue"
OUT = ROOT / "data" / "gemini" / "inbox" / "api"
LOG = ROOT / "data" / "gemini" / "api-cost.jsonl"
MODELS = {"pro": "gemini-pro-latest", "flash": "gemini-flash-latest"}
# shortcut: guessed high dollars per million tokens (input, output), not Google's price list;
# replace with real prices once the billing page shows them. Thinking tokens bill as output.
PRICE = {"pro": (5.0, 40.0), "flash": (1.5, 10.0)}
VARY = ("\n\nThis is batch {k} of {n}. Other batches cover other cases, so make this one different: "
        "new scenarios, new wording, a different mix of easy and hard. Use batch number {k} as your seed.")


def api_key() -> str:
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        name, _, value = line.partition("=")
        if name.strip() == "GEMINI_API_KEY":
            return value.strip().strip("\"'")
    raise SystemExit("GEMINI_API_KEY is not in .env")


def spent() -> float:
    if not LOG.exists():
        return 0.0
    return sum(json.loads(line).get("usd", 0.0) for line in LOG.read_text(encoding="utf-8").splitlines() if line)


def call(key: str, model: str, prompt: str) -> dict:
    body = json.dumps({"contents": [{"parts": [{"text": prompt}]}],
                       "generationConfig": {"maxOutputTokens": 30000}}).encode()
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=body, headers={"x-goog-api-key": key, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=900) as resp:
        return json.load(resp)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=1, help="batches per prompt")
    ap.add_argument("--cap", type=float, default=20.0, help="stop at this estimated total spend, dollars")
    args = ap.parse_args()
    key = api_key()
    OUT.mkdir(parents=True, exist_ok=True)
    total = spent()
    for k in range(1, args.runs + 1):          # run 1 of every prompt first, then run 2, ...
        for job in sorted(QUEUE.glob("*.md")):
            target = OUT / f"{job.stem}-{k:02d}.md"
            if target.exists():
                continue
            if total >= args.cap:
                print(f"cap reached: ${total:.2f}")
                return 0
            tier = "pro" if job.name.startswith("pro-") else "flash"
            prompt = job.read_text(encoding="utf-8") + (VARY.format(k=k, n=args.runs) if args.runs > 1 else "")
            for attempt in range(4):
                try:
                    reply = call(key, MODELS[tier], prompt)
                    break
                except urllib.error.HTTPError as exc:
                    print(f"{target.name}: HTTP {exc.code}, try {attempt + 1}")
                    if exc.code not in (429, 500, 503):
                        reply = None
                        break
                    time.sleep(60 * (attempt + 1))
                except OSError as exc:
                    print(f"{target.name}: {type(exc).__name__}, try {attempt + 1}")
                    time.sleep(30)
            else:
                reply = None
            if not reply:
                continue
            use = reply.get("usageMetadata", {})
            tin = use.get("promptTokenCount", 0)
            tout = use.get("candidatesTokenCount", 0) + use.get("thoughtsTokenCount", 0)
            usd = (tin * PRICE[tier][0] + tout * PRICE[tier][1]) / 1e6
            total += usd
            parts = (reply.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
            text = "".join(p.get("text", "") for p in parts)
            with LOG.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "file": target.name,
                                    "model": reply.get("modelVersion", MODELS[tier]), "in": tin, "out": tout,
                                    "usd": round(usd, 4), "empty": not text}) + "\n")
            if text:
                target.write_text(text, encoding="utf-8")
            print(f"{target.name}: {tout} tokens out, est ${usd:.3f}, total ${total:.2f}")
            sys.stdout.flush()
    print(f"done: ${total:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
