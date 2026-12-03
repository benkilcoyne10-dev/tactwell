"""Bench the local model (onnxruntime-genai) on three real Basil jobs and write the result for Systems.

    .venv\\Scripts\\python.exe scripts\\bench_local_llm.py [--model <folder>]

The model folder comes from --model, or BASIL_LOCAL_MODEL (environment, then .env). Nothing else from .env is
read or printed. With no model installed it says so and exits without writing anything. The runtime's DLL
signatures are checked first; if any is unsigned the model is never loaded.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def model_from_env() -> str:
    if os.environ.get("BASIL_LOCAL_MODEL"):
        return os.environ["BASIL_LOCAL_MODEL"]
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("BASIL_LOCAL_MODEL="):
                return line.split("=", 1)[1].strip().strip('"')
    return ""


def main(argv: list[str] | None = None) -> int:
    from basil.brain.localbench import run

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", default="", help="onnxruntime-genai model folder")
    parser.add_argument("--data", default=str(ROOT / "data"), help="where local_bench.json goes")
    args = parser.parse_args(argv)
    result = run(args.model or model_from_env(), Path(args.data))
    if not result.get("ran"):
        print(f"not run: {result.get('reason')}")
        return 0
    print(f"model: {result['model']} (signatures OK, {result['signatures']['checked']} DLLs)")
    for job in result["jobs"]:
        print(f"  {job['name']:<17} first token {job['first_token_ms']:>5} ms · {job['tok_s'] or '-'} tok/s · "
              f"{job['tokens']} tokens")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
