"""Before/after measurement of the local model path, on the models already installed in this PC's Ollama.

    python -B evals/local_models/harness.py --repo PATH --eval d14|dec8 --model TAG --tier compact|full \
        --mode before|after --out results.json [--limit N] [--dec8 C:/path/to/model-eval]

``--repo`` is the checkout whose ``basil/brain/local_engine.py`` handles the replies (main for "before", this
branch for "after"), so both modes run the app's own code, not a copy of it. Nothing is ever executed: tool calls
are only scored. Only a local Ollama is used, and nothing is downloaded.

* ``d14``: Claude Duet's D14-3 set (120 home requests, 8 tools; evals/local_models/cases.py, tools.json).
* ``dec8``: the Dec 8 test (33 requests on Tactwell's own compact/full prompt), read from its folder.

Time to first token is the time from sending the request to the first streamed piece that carries words or a tool
call, measured on the wire (the same way in both modes). Before the first case the model is loaded and not timed.
"""
from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
URL = "http://127.0.0.1:11434/v1"


class _Bus:
    async def publish(self, *_: Any, **__: Any) -> None:
        return None


class _Timed:
    """aiohttp.ClientSession stand-in that notes when the first words or tool call arrive on a stream."""

    def __init__(self, marks: dict[str, float]) -> None:
        import aiohttp

        self._s = aiohttp.ClientSession()
        self.marks = marks

    async def __aenter__(self) -> "_Timed":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self._s.close()

    def get(self, *a: Any, **k: Any) -> Any:
        return self._s.get(*a, **k)

    def post(self, url: str, **k: Any) -> Any:
        marks, inner = self.marks, self._s.post(url, **k)
        marks["sent"] = time.perf_counter()
        marks.pop("first", None)

        class Ctx:
            async def __aenter__(self_inner) -> Any:
                r = await inner.__aenter__()
                if not url.endswith("/chat/completions"):
                    return r
                content = r.content

                async def lines() -> Any:
                    async for raw in content:
                        if "first" not in marks and (b'"tool_calls"' in raw or (b'"content":"' in raw
                                                                                 and b'"content":""' not in raw)):
                            marks["first"] = time.perf_counter()
                        yield raw

                class R:
                    status = r.status

                    async def text(self) -> str:
                        return await r.text()

                R.content = lines()
                return R()

            async def __aexit__(self_inner, *exc: Any) -> None:
                await inner.__aexit__(*exc)

        return Ctx()


def load_engine(repo: Path) -> Any:
    sys.path.insert(0, str(repo))
    for name in [m for m in sys.modules if m == "basil" or m.startswith("basil.")]:
        del sys.modules[name]
    return importlib.import_module("basil.brain.local_engine")


def d14_cases() -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    import tooleval  # D14-3, next to this file

    return tooleval.CASES, [{"type": "function", "function": t} for t in tooleval.TOOLS], tooleval.SYSTEM


def d14_score(case: dict[str, Any], calls: list[dict[str, Any]]) -> dict[str, Any]:
    """D14-3's own scoring (tooleval.score_case), given the calls the app accepted."""
    import tooleval

    reply = "".join("<tool_call>%s</tool_call>" % json.dumps({"name": c["name"], "arguments": c["arguments"]})
                    for c in calls)
    return tooleval.score_case(case, reply)


async def run(a: argparse.Namespace) -> dict[str, Any]:
    le = load_engine(Path(a.repo).resolve())
    marks: dict[str, float] = {}
    engine = le.LocalEngine(_Bus(), None, URL, a.model, lambda: "", session_factory=lambda: _Timed(marks))
    after = a.mode == "after"
    if a.eval == "d14":
        cases, tools, system = d14_cases()
        items = [(c, [{"role": "system", "content": system}, {"role": "user", "content": c["say"]}]) for c in cases]
    else:
        sys.path.insert(0, a.dec8)
        dec8 = importlib.import_module("run")  # its score() and cases; the repo's basil is already imported
        p = dec8.P[a.tier]
        tools, system = p["tools"], p["system"]
        items = [((g, text, tool, want), [{"role": "system", "content": system}, {"role": "user", "content": text},
                                          {"role": "user", "content": f"<context>\n{dec8.P['context']}\n</context>"}])
                 for g, text, tool, want in dec8.CASES]
    items = items[: a.limit] if a.limit else items
    effort = "low" if a.model.startswith("gpt-oss") else ""
    if after:
        await engine.tier(a.model)  # reads the model's capabilities, as a turn does (think off, chat-only)
    # the model is loaded before timing (both modes), as on a PC that has been on a while
    await engine._stream([{"role": "user", "content": "hi"}], [], "eval", a.model, effort, publish=False)
    rows = []
    for case, messages in items:
        t0 = time.perf_counter()
        try:
            if after:
                said, calls = await engine.reply(messages, tools, a.model, voice=True)
            else:
                said, raw = await engine._stream(messages, tools, "eval", a.model, effort, publish=False)
                calls = []
                for c in raw:
                    try:
                        args = json.loads(c["arguments"] or "{}")
                    except json.JSONDecodeError:
                        args = {"_unparsed": c["arguments"]}
                    calls.append({"name": c["name"], "arguments": args})
            err = ""
        except Exception as exc:  # noqa: BLE001 - a failed request is a failed case
            said, calls, err = "", [], f"{type(exc).__name__}: {exc}"[:200]
        total = time.perf_counter() - t0
        ttft = (marks["first"] - marks["sent"]) if "first" in marks else None
        if a.eval == "d14":
            row = d14_score(case, calls)
            row.update(say=case["say"])
        else:
            msg = {"content": said, "tool_calls": [{"function": {"name": c["name"], "arguments": json.dumps(
                c["arguments"])}} for c in calls]}
            kind, ok, fail = dec8.score(a.tier, case[2], case[3], msg)
            row = {"text": case[1], "kind": kind, "ok": bool(ok), "fail": fail}
        row.update(ttft_s=ttft, total_s=total, said=said[:200], calls=calls, error=err)
        rows.append(row)
    ttfts = sorted(r["ttft_s"] for r in rows if r["ttft_s"] is not None)
    out: dict[str, Any] = {"eval": a.eval, "model": a.model, "tier": a.tier, "mode": a.mode, "cases": len(rows),
                           "ttft_median_s": round(statistics.median(ttfts), 2) if ttfts else None,
                           "ttft_p90_s": round(ttfts[int(0.9 * (len(ttfts) - 1))], 2) if ttfts else None,
                           "errors": sum(1 for r in rows if r["error"])}
    if a.eval == "d14":
        tool_rows = [r for r in rows if r["kind"] == "tool"]
        none_rows = [r for r in rows if r["kind"] == "no_tool"]
        out.update(exact_tool=f"{sum(r['tool'] for r in tool_rows)}/{len(tool_rows)}",
                   exact_args=f"{sum(r['args'] for r in tool_rows)}/{len(tool_rows)}",
                   refusals=f"{sum(r['refusal'] for r in none_rows)}/{len(none_rows)}")
    else:
        out.update(passed=f"{sum(r['ok'] for r in rows)}/{len(rows)}")
    out["rows"] = rows
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--eval", choices=("d14", "dec8"), required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--tier", default="compact")
    ap.add_argument("--mode", choices=("before", "after"), required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dec8", required=False, default="", help="folder with the Dec 8 model-eval set")
    a = ap.parse_args()
    if a.eval == "dec8" and not a.dec8:
        ap.error("--eval dec8 needs --dec8 FOLDER")
    out = asyncio.run(run(a))
    Path(a.out).write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}))


if __name__ == "__main__":
    main()
