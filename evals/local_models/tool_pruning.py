"""Tool pruning (basil/brain/prune.py), measured: shortlist recall and schema size on the real toolbelt, and, with
--live, a local model's tool choice with and without pruning.

    python -B evals/local_models/tool_pruning.py
    python -B evals/local_models/tool_pruning.py --live 10 --model tactwell-fast --out evals/local_models/results/x.json

Builds this checkout's app on a throwaway data folder to get the real tools. No tool ever runs: calls are only
scored. Nothing is downloaded. The three live arms:

* pruned: the turn's shortlist (and one more step when the model calls search_tools);
* fixed: the short fixed toolbelt and the tool router, which is what BASIL_TOOL_PRUNING=0 gives;
* all: every tool's full schema at once.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from basil.brain import local_engine as le  # noqa: E402
from basil.brain import prune, router  # noqa: E402
from tests.tool_pruning_prompts import HELD_OUT, HELD_OUT_2, PROMPTS  # noqa: E402

URL = "http://127.0.0.1:11434/v1"


class _Bus:
    async def publish(self, *_a: Any, **_k: Any) -> None:
        return None


def build_app() -> Any:
    from basil.app import BasilApp
    from basil.config import Settings

    tmp = Path(tempfile.mkdtemp(prefix="tool-pruning-"))
    s = Settings(data_dir=tmp / "data", workspace_dir=tmp / "data" / "workspace", skills_dir=tmp / "data" / "skills",
                 seed_profile=str(tmp / "no.yaml"), mcp_config=str(tmp / "no.json"),
                 mindmap_seed=str(tmp / "no_mm.json"), home_layout=str(tmp / "no_layout.json"),
                 google_credentials=str(tmp / "no_g.json"), google_token=str(tmp / "data" / "g_token.json"),
                 garmin_tokenstore=str(tmp / "data" / "garmin"), ha_entity_map=str(tmp / "no_ha.json"),
                 tts_backend="browser", stt_backend="none", google_provider="fixture", timezone="America/Chicago")
    s.ensure_dirs()
    return BasilApp(s, client=object(), background=False)


def wanted(want: Any) -> set[str]:
    return {want} if isinstance(want, str) else set(want)


def recall(catalog: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {"tools": len(catalog), "all_schemas_tokens": le.approx_tokens(catalog)}
    for label, prompts in (("prompts", PROMPTS), ("held_out", HELD_OUT), ("held_out_2", HELD_OUT_2)):
        hits, sizes, quarters, missed = 0, [], [], []
        for _, said, want in prompts:
            picked = prune.shortlist(catalog, said)
            sizes.append(le.approx_tokens(picked))
            quarters.append(len(json.dumps(picked)) // 4)
            if wanted(want) & {t["function"]["name"] for t in picked}:
                hits += 1
            else:
                missed.append(said)
        out[label] = {"n": len(prompts), "recall": round(hits / len(prompts), 3), "hits": hits,
                      "tokens_max": max(sizes), "tokens_mean": round(sum(sizes) / len(sizes)),
                      "chars4_max": max(quarters), "chars4_mean": round(sum(quarters) / len(quarters)),
                      "missed": missed}
    return out


async def real_tokens(eng: Any, model: str, tools: list[dict[str, Any]]) -> int | None:
    """The schema's size by the model's own tokenizer: Ollama's prompt count with the tools, less without."""
    import aiohttp

    async def count(with_tools: bool) -> int:
        body: dict[str, Any] = {"model": model, "stream": False, "options": {"num_predict": 1},
                                "messages": [{"role": "user", "content": f"hi {time.time()}"}]}  # never cached
        if with_tools:
            body["tools"] = tools
        async with aiohttp.ClientSession() as s:
            async with s.post(f"{eng.native_url()}/api/chat", json=body, timeout=aiohttp.ClientTimeout(total=600)) as r:
                return int((await r.json()).get("prompt_eval_count") or 0)

    try:
        with_, without = await count(True), await count(False)
    except Exception:  # noqa: BLE001
        return None
    return with_ - without if with_ and without else None


async def live(app: Any, catalog: list[dict[str, Any]], model: str, n: int) -> dict[str, Any]:
    eng = le.LocalEngine(_Bus(), app.brain.registry, URL, model, lambda: app.brain.system_blocks[0]["text"])
    eng.use(model)
    tier = await eng.tier(model)
    compact = tier == "compact"
    num_ctx = le.COMPACT_CTX if compact else le.NUM_CTX
    system = le.local_system(eng.system_fn(), le.COMPACT_SYSTEM_BUDGET if compact else le.SYSTEM_BUDGET)
    step = max(1, len(PROMPTS) // n)
    picked = PROMPTS[::step][:n]
    fixed_belt = le.tools_for(app.brain.registry, le.FAST_TOOLS if compact else le.CORE_TOOLS)
    rows, score = [], {"pruned": 0, "pruned_after_search": 0, "fixed": 0, "all": 0}

    async def ask(convo: list[dict[str, Any]], tools: list[dict[str, Any]]) -> tuple[list[str], str, float]:
        t0 = time.perf_counter()
        try:
            messages = le.fit_messages(le.to_openai(system, convo), tools, num_ctx=num_ctx)
            _, calls = await eng.reply(messages, tools, model, voice=False)
            return [c["name"] for c in calls], "", round(time.perf_counter() - t0, 1)
        except Exception as exc:  # noqa: BLE001 - a prompt the server can't take is a result, not a crash
            return [], f"{type(exc).__name__}: {exc}"[:160], round(time.perf_counter() - t0, 1)

    for area, said, want in picked:
        want_set = wanted(want)
        convo = [{"role": "user", "content": [{"type": "text", "text": said}]}]
        row: dict[str, Any] = {"area": area, "said": said, "want": sorted(want_set)}
        short = prune.shortlist(catalog, said)
        names, err, secs = await ask(convo, short)
        row["pruned"] = {"called": names, "error": err, "s": secs, "tokens": le.approx_tokens(short),
                         "on_shortlist": bool(want_set & {t["function"]["name"] for t in short})}
        if names[:1] == [prune.SEARCH]:  # the fallback: one more step with what the search finds
            found = prune.search(catalog, said, exclude=[t["function"]["name"] for t in short])
            convo2 = [*convo, {"role": "assistant", "content": [{"type": "tool_use", "id": "s1", "name": prune.SEARCH,
                                                                 "input": {"query": said}}]},
                      {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "s1",
                                                    "content": prune.found_message(found)}]}]
            names2, err2, secs2 = await ask(convo2, prune.with_found(short, found))
            row["pruned"]["after_search"] = {"called": names2, "error": err2, "s": secs2}
            score["pruned_after_search"] += bool(want_set & set(names2[:1]))
        score["pruned"] += bool(want_set & set(names[:1]))
        belt = router.route(fixed_belt, said)
        names, err, secs = await ask(convo, belt)
        row["fixed"] = {"called": names, "error": err, "s": secs, "tokens": le.approx_tokens(belt),
                        "reachable": bool(want_set & {t["function"]["name"] for t in fixed_belt})}
        score["fixed"] += bool(want_set & set(names[:1]))
        names, err, secs = await ask(convo, catalog)
        row["all"] = {"called": names, "error": err, "s": secs, "tokens": le.approx_tokens(catalog)}
        score["all"] += bool(want_set & set(names[:1]))
        rows.append(row)
        print(f"{len(rows)}/{len(picked)} {said[:40]!r}: pruned {row['pruned']['called'][:1]} "
              f"fixed {row['fixed']['called'][:1]} all {row['all']['called'][:1]}", file=sys.stderr, flush=True)
    sample = prune.shortlist(catalog, picked[0][1])
    return {"model": model, "tier": tier, "num_ctx": num_ctx, "n": len(picked), "right_first_call": score,
            "shortlist_tokens_by_model_tokenizer": await real_tokens(eng, model, sample),
            "shortlist_tokens_by_estimate": le.approx_tokens(sample), "rows": rows}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", type=int, default=0, help="how many prompts to run on the model (0: none)")
    ap.add_argument("--model", default="tactwell-fast")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    app = build_app()
    try:
        catalog = le.tools_for(app.brain.registry, tuple(app.brain.registry.names()))
        result: dict[str, Any] = {"recall": recall(catalog)}
        if a.live:
            result["live"] = await live(app, catalog, a.model, a.live)
    finally:
        app.db.close()
    if a.out:
        Path(a.out).write_text(json.dumps(result, indent=1), encoding="utf-8")
    brief = {k: {kk: vv for kk, vv in v.items() if kk != "missed"} if isinstance(v, dict) else v
             for k, v in result["recall"].items()}
    print(json.dumps(brief))
    if a.live:
        lv = result["live"]
        print(json.dumps({k: lv[k] for k in lv if k != "rows"}))


if __name__ == "__main__":
    asyncio.run(main())
