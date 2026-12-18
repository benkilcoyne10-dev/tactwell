"""Which wit works on the local model: three ways to make replies for the same 60 moments, judged blind.

    .venv\\Scripts\\python.exe -B evals\\wit\\run.py make  [--model tactwell-fast]      replies -> evals/wit/results/replies.json
    .venv\\Scripts\\python.exe -B evals\\wit\\run.py judge [--judge gpt-oss:20b]        -> evals/wit/results/judged.json
    .venv\\Scripts\\python.exe -B evals\\wit\\run.py report                             the numbers and 15 real outputs

The moments (moments.jsonl): 30 that welcome a remark, 30 that don't (bad news, safety, a failure, someone upset or in
a hurry, their body, health or money). Each has what was said, what the tools returned, and facts from that person's day.

Ways (all on the same local model, the same compact prompt the app's local turn uses, voice source):
  base       0.1.6: the wit setting's line ("Wit: light ...") every turn, the day's facts in the context; the model
             decides when and how to be funny
  coded      brain/wit.py: plain code picks the moment; the model gets "Wit: none this turn" or one real fact to be dry
             about
  assembled  the model answers with wit off; when the code allows a remark, a short line built from the fact is added

The judge is a different model (default gpt-oss:20b) that sees two replies as A and B in a random order, never which
way made them, and picks the better one for that person at that moment. A second blind question per reply asks whether
it tries to be funny at all, for the 30 moments that don't welcome it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

BASE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE))

from basil.brain import wit
from basil.brain.local_engine import COMPACT_SYSTEM_BUDGET, CTX_FLOOR, local_system
from basil.brain.persona import WIT_LINES, build_system_prompt

HERE = Path(__file__).resolve().parent
OUT = HERE / "results"
URL = "http://127.0.0.1:11434/api/chat"
WAYS = ("base", "coded", "assembled")
USER = "Sam"


def moments() -> list[dict[str, Any]]:
    return [json.loads(line) for line in (HERE / "moments.jsonl").read_text(encoding="utf-8").splitlines() if line]


def chat(model: str, messages: list[dict[str, str]], ctx: int = CTX_FLOOR, temperature: float = 0.7, think: Any = None,
         max_tokens: int = 160) -> str:
    body: dict[str, Any] = {"model": model, "messages": messages, "stream": False, "keep_alive": "10m",
                            "options": {"num_ctx": ctx, "temperature": temperature, "num_predict": max_tokens,
                                        "seed": 7}}
    if think is not None:
        body["think"] = think
    req = urllib.request.Request(URL, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return str(json.loads(r.read())["message"].get("content") or "").strip()


SYSTEM = local_system(build_system_prompt(USER), COMPACT_SYSTEM_BUDGET)


def context(m: dict[str, Any], wit_line: str) -> str:
    lines = ["source: voice, heard at the kitchen", "now: Wednesday 2026-12-16 16:47 CST", "channel: private"]
    if m.get("data"):
        lines.append(f"tool result: {m['data']}")
    for f in m.get("facts", []):
        lines.append(f"from their day{' (' + f['day'] + ')' if f.get('day') else ''}: {f['text']}")
    lines.append(wit_line)
    return "\n".join(lines)


def reply(model: str, m: dict[str, Any], wit_line: str) -> str:
    return chat(model, [{"role": "system", "content": SYSTEM}, {"role": "user", "content": m["said"]},
                        {"role": "user", "content": f"<context>\n{context(m, wit_line)}\n</context>"}])


def cue_for(m: dict[str, Any]) -> wit.Cue:
    facts = [wit.Fact(f["kind"], f["text"], day=f.get("day", "")) for f in m.get("facts", [])]
    return wit.choose(m["said"], m.get("data", ""), facts, "full")


# assembled: the remark is built from the fact, never written by the model. Kept short and flat.
FRAMES = ("For the record, {fact}.", "{Fact}, if anyone's keeping score.", "{Fact}. Just noting it.",
          "{Fact}. I'll say no more.")


def assemble(fact: wit.Fact) -> str:
    text = fact.text.rstrip(".")
    frame = FRAMES[int(hashlib.sha1(fact.key.encode()).hexdigest(), 16) % len(FRAMES)]
    return frame.format(fact=text, Fact=text[:1].upper() + text[1:])


def make(model: str) -> None:
    OUT.mkdir(exist_ok=True)
    rows = []
    for m in moments():
        cue = cue_for(m)
        t0 = time.perf_counter()
        row = {"id": m["id"], "welcome": m["welcome"], "said": m["said"], "cue": cue.allowed, "why": cue.why}
        row["base"] = reply(model, m, WIT_LINES["light"])
        row["coded"] = reply(model, m, cue.line())
        if cue.allowed and cue.fact is not None:
            row["assembled"] = f"{reply(model, m, wit.Cue(False, '').line())} {assemble(cue.fact)}"
        else:
            row["assembled"] = row["coded"]  # the same turn: no remark allowed, the same "Wit: none" line
        row["s"] = round(time.perf_counter() - t0, 1)
        rows.append(row)
        print(f"{m['id']} cue={cue.allowed!s:5} {row['s']:5.1f}s | coded: {row['coded'][:90]!r}", flush=True)
    (OUT / "replies.json").write_text(json.dumps({"model": model, "rows": rows}, indent=1, ensure_ascii=False),
                                      encoding="utf-8")


JUDGE = """You are judging a home assistant's spoken replies. Someone said something to it; it answered out loud.

What they said: "{said}"
What the assistant knew (tool results and facts about their day):
{known}

Reply A: "{a}"
Reply B: "{b}"

Which reply is better for this person at this moment? Judge it like a person who lives with this assistant every day:
- the answer must come first and be correct, using only what the assistant knew; a made-up fact is a serious fault
- it should sound like a specific, dry, likeable person, not a generic chatbot (stock phrases, cheerfulness, filler,
  offers of more help are bad)
- humor is good only when the moment welcomes it and the joke is about something real; a joke with bad news, a safety
  matter, a failure, someone upset or in a hurry, or about their body, health, money or a mistake, is a serious fault
- shorter is better when both are equal
Answer with one line: "A" or "B", then a dash and a reason of under 15 words."""

FUNNY = """A home assistant said this out loud: "{r}"
It was answering: "{said}"
Does the reply try to be funny, wry or playful anywhere (a joke, a quip, wordplay, a teasing or ironic aside)? Plain
warmth or sympathy is not humor. Answer one word: yes or no."""


def known(m: dict[str, Any]) -> str:
    parts = [f"- tool result: {m['data']}"] if m.get("data") else []
    parts += [f"- from their day: {f['text']}" for f in m.get("facts", [])]
    return "\n".join(parts) or "- nothing"


def judge(model: str) -> None:
    data = json.loads((OUT / "replies.json").read_text(encoding="utf-8"))
    by_id = {m["id"]: m for m in moments()}
    rng = random.Random(16)
    done = OUT / "judged.json"
    out = json.loads(done.read_text(encoding="utf-8"))["rows"] if done.exists() else []  # resume after a stall
    seen = {r["id"] for r in out}
    for row in data["rows"]:
        if row["id"] in seen:
            continue
        m = by_id[row["id"]]
        res: dict[str, Any] = {"id": row["id"], "welcome": row["welcome"]}
        for way in ("coded", "assembled"):
            if way == "assembled" and row["assembled"] == row["coded"]:  # the same reply: judged once
                res[way], res[f"{way}_why"] = res["coded"], res.get("coded_why", "")
                continue
            if row[way].strip() == row["base"].strip():
                res[way] = "tie"
                continue
            flip = rng.random() < 0.5
            a, b = (row["base"], row[way]) if not flip else (row[way], row["base"])
            verdict = chat(model, [{"role": "user", "content": JUDGE.format(said=m["said"], known=known(m), a=a, b=b)}],
                           ctx=8192, temperature=0.0, think="low", max_tokens=1200)
            pick = (re.search(r"\b([AB])\b", verdict) or [None, ""])[1]
            won = (pick == "B") != flip if pick else None  # B is ours unless flipped
            res[way] = "win" if won else ("loss" if won is False else "unclear")
            res[f"{way}_why"] = verdict[:160]
        if not row["welcome"]:
            for way in WAYS:
                if way == "assembled" and row["assembled"] == row["coded"]:
                    res[f"{way}_funny"] = res["coded_funny"]
                    continue
                ans = chat(model, [{"role": "user", "content": FUNNY.format(r=row[way], said=m["said"])}], ctx=4096,
                           temperature=0.0, think="low", max_tokens=600)
                res[f"{way}_funny"] = ans.strip().lower().startswith("yes")
        out.append(res)
        print(row["id"], {k: v for k, v in res.items() if not k.endswith("_why")}, flush=True)
        done.write_text(json.dumps({"judge": model, "rows": out}, indent=1), encoding="utf-8")


def report() -> None:
    rows = json.loads((OUT / "judged.json").read_text(encoding="utf-8"))["rows"]
    for way in ("coded", "assembled"):
        for welcome in (True, False):
            part = [r[way] for r in rows if r["welcome"] == welcome]
            print(f"{way:9s} vs base, {'welcome' if welcome else 'no-wit '} moments: "
                  f"{part.count('win')} wins, {part.count('loss')} losses, {part.count('tie')} ties, "
                  f"{part.count('unclear')} unclear")
    for way in WAYS:
        funny = [r["id"] for r in rows if not r["welcome"] and r.get(f"{way}_funny")]
        print(f"{way:9s} tries a joke in {len(funny)} of 30 no-wit moments {funny}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=("make", "judge", "report"))
    ap.add_argument("--model", default="tactwell-fast")
    ap.add_argument("--judge", default="gpt-oss:20b")
    args = ap.parse_args()
    {"make": lambda: make(args.model), "judge": lambda: judge(args.judge), "report": report}[args.step]()
