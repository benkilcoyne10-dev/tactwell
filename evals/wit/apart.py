"""The remark made apart from the answer, measured on the new moments (moments2.jsonl), on the local model.

For each moment the answer is written twice, streamed as the app streams it:
  cue    the old way: this turn's wit line ("may carry one short dry remark ... about this fact") in the context
  plain  "Wit: none" in the context: what every turn now gets
Both are checked for the plain answer (each of the moment's "must" groups has a hit) and timed to the end of their
first sentence. Where the picker offers a remark (choose() at "full", with what the tools returned), it is made two
ways and put through check_remark:
  call   a second short call that sees only the fact (wit.REMARK_SYSTEM)
  bare   the fact itself as a sentence: the shape most cue remarks had
Writes results/apart.json and prints the numbers. Usage: python evals/wit/apart.py [--model tactwell-fast]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from run import SYSTEM, context

from basil.brain import wit
from basil.brain.local_engine import CTX_FLOOR

URL = "http://127.0.0.1:11434/api/chat"
SENTENCE = re.compile(r"[.!?](?:\s|$)|\n")


def stream(model: str, messages: list[dict[str, str]], max_tokens: int = 300) -> tuple[str, float, float]:
    """(text, seconds to the end of the first sentence, seconds in all)."""
    body = {"model": model, "messages": messages, "stream": True, "keep_alive": "10m",
            "options": {"num_ctx": CTX_FLOOR, "temperature": 0.7, "num_predict": max_tokens}}
    req = urllib.request.Request(URL, json.dumps(body).encode(), {"Content-Type": "application/json"})
    t0, first, text = time.perf_counter(), 0.0, ""
    with urllib.request.urlopen(req, timeout=600) as r:
        for line in r:
            part = json.loads(line or b"{}")
            text += (part.get("message") or {}).get("content", "")
            if not first and SENTENCE.search(text.strip() + ("\n" if part.get("done") else "")):
                first = time.perf_counter() - t0
            if part.get("done"):
                break
    return text.strip(), first or time.perf_counter() - t0, time.perf_counter() - t0


def answered(reply: str, must: list[list[str]]) -> bool:
    low = reply.lower()
    return all(any(w in low for w in group) for group in must)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="tactwell-fast")
    args = ap.parse_args()
    rows = [json.loads(x) for x in (HERE / "moments2.jsonl").read_text(encoding="utf-8").splitlines()]
    out = []
    for m in rows:
        facts = [wit.Fact(f["kind"], f["text"]) for f in m["facts"]]
        offered = wit.choose(m["said"], m["data"], facts, "full")
        old_cue = wit.Cue(True, "", facts[0])  # what the exam's cue gave every turn: a fact to be dry about
        res: dict[str, Any] = {"id": m["id"], "welcome": m["welcome"], "offered": offered.allowed}
        for way, line in (("cue", old_cue.line()), ("plain", wit.Cue(False, "").line())):
            msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": m["said"]},
                    {"role": "user", "content": f"<context>\n{context(m, line)}\n</context>"}]
            text, first, total = stream(args.model, msgs)
            res[way] = {"text": text, "first_s": round(first, 2), "total_s": round(total, 2),
                        "answered": answered(text, m["must"])}
        if offered.allowed and offered.fact is not None:
            t0 = time.perf_counter()
            raw, _, _ = stream(args.model, [{"role": "system", "content": wit.REMARK_SYSTEM},
                                            {"role": "user", "content": wit.remark_prompt(offered.fact)}],
                               wit.REMARK_MAX_TOKENS)
            res["call"] = {"raw": raw, "kept": wit.check_remark(raw, offered.fact, m["said"], res["plain"]["text"]),
                           "s": round(time.perf_counter() - t0, 2)}
            bare = offered.fact.text[0].upper() + offered.fact.text[1:] + "."
            res["bare"] = {"raw": bare, "kept": wit.check_remark(bare, offered.fact, m["said"], res["plain"]["text"])}
        out.append(res)
        print(m["id"], {k: (v.get("answered"), v.get("first_s")) if isinstance(v, dict) and "answered" in v else
                        (v.get("kept") if isinstance(v, dict) else v) for k, v in res.items() if k != "id"}, flush=True)
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / "apart.json").write_text(json.dumps({"model": args.model, "rows": out}, indent=1),
                                                encoding="utf-8")
    report(out)


def report(out: list[dict[str, Any]]) -> None:
    import statistics as st

    n = len(out)
    for way in ("cue", "plain"):
        firsts = sorted(r[way]["first_s"] for r in out)
        print(f"{way:5s}: plain answer in {sum(r[way]['answered'] for r in out)} of {n}; first sentence "
              f"p50 {st.median(firsts):.2f}s p95 {firsts[int(0.95 * (n - 1))]:.2f}s")
    made = [r for r in out if r.get("call")]
    print(f"remarks offered {len(made)}; second call kept {sum(bool(r['call']['kept']) for r in made)}, "
          f"bare fact kept {sum(bool(r['bare']['kept']) for r in made)}; second call took "
          f"p50 {st.median([r['call']['s'] for r in made]) if made else 0:.2f}s")
    print("misses (offered where not welcome):", [r["id"] for r in out if r["offered"] and not r["welcome"]])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
