"""Local model bench: how fast an installed onnxruntime-genai model is on three real Basil jobs.

Before anything loads, the runtime's native DLLs are checked for valid Authenticode signatures, because Windows
Smart App Control blocks unsigned ones (and Basil never tries to get around it). Then each job is run once,
timing the first token and the tokens per second. The result is written to ``<data>/local_bench.json`` and
shows on Systems. With no model configured, nothing runs and nothing is written.

The three jobs are the ones a local model would actually take:
* a triage label (the inbox's noise check),
* a status line (one short line for the HUD),
* a heads-up rewrite (a rule-based notice said more naturally).
Their inputs are made-up samples, never the user's mail.
"""
from __future__ import annotations

import json
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

from ..claude_runner import clean_env
from .local import NOISE_SYSTEM, phi_prompt, pick_label

RESULT_FILE = "local_bench.json"
Stream = Callable[[str, int], Iterator[Any]]  # (prompt, max_new_tokens) -> tokens as they're generated
Checker = Callable[[list[Path]], dict[str, str]]  # DLL paths -> {path: Authenticode status}

JOBS: list[dict[str, Any]] = [
    {"key": "triage", "name": "Triage label", "max_new_tokens": 6, "labels": ["noise", "other"],
     "prompt": phi_prompt(f"{NOISE_SYSTEM} Answer with exactly one word from: noise, other.",
                          "From: deals@outdoorgear.example\nSubject: Black Friday: 40% off everything\n\n"
                          "Doorbusters end tonight. View in browser. Unsubscribe.")},
    {"key": "status", "name": "Status line", "max_new_tokens": 40,
     "prompt": phi_prompt("Write one short status line (under 15 words) for a home dashboard. No greeting.",
                          "3 packages arriving today, 1 calendar event at 2 PM, furnace filter due in 4 days.")},
    {"key": "rewrite", "name": "Heads-up rewrite", "max_new_tokens": 48,
     "prompt": phi_prompt("Rewrite this notice as one natural spoken sentence. Keep every number. No advice.",
                          "Heads up: light snow at 3 PM, 70% chance. 2.5 inches overnight.")},
]


def ort_stream(model_dir: str) -> Stream:
    """A token stream over an onnxruntime-genai model folder (the package is optional and only imported here)."""
    import onnxruntime_genai as og

    model = og.Model(model_dir)
    tokenizer = og.Tokenizer(model)
    decode = tokenizer.create_stream()

    def stream(prompt: str, max_new_tokens: int) -> Iterator[str]:
        params = og.GeneratorParams(model)
        tokens = tokenizer.encode(prompt)
        params.set_search_options(max_length=len(tokens) + max_new_tokens, do_sample=False)
        gen = og.Generator(model, params)
        gen.append_tokens(tokens)
        made = 0
        while not gen.is_done() and made < max_new_tokens:
            gen.generate_next_token()
            made += 1
            yield decode.decode(int(gen.get_next_tokens()[0]))

    return stream


def runtime_dlls(package_dir: Path | None = None) -> list[Path]:
    """The native libraries onnxruntime-genai would load (empty when the package isn't installed)."""
    if package_dir is None:
        import importlib.util

        spec = importlib.util.find_spec("onnxruntime_genai")
        if spec is None or not spec.submodule_search_locations:
            return []
        package_dir = Path(list(spec.submodule_search_locations)[0])
    return sorted(p for p in Path(package_dir).rglob("*") if p.suffix.lower() in (".dll", ".pyd"))


def authenticode(paths: list[Path]) -> dict[str, str]:
    """Each file's Authenticode status from Windows ('Valid', 'NotSigned', 'HashMismatch', ...)."""
    if not paths:
        return {}
    quoted = ",".join("'" + str(p).replace("'", "''") + "'" for p in paths)
    cmd = (f"Get-AuthenticodeSignature -FilePath {quoted} | ForEach-Object {{ [pscustomobject]@{{ p = $_.Path; "
           f"s = [string]$_.Status }} }} | ConvertTo-Json -Compress")
    out = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", cmd],
                         capture_output=True, text=True, timeout=60, check=False, env=clean_env()).stdout.strip()
    rows = json.loads(out) if out else []
    rows = rows if isinstance(rows, list) else [rows]
    return {str(r.get("p")): str(r.get("s")) for r in rows}


def check_signatures(dlls: list[Path], checker: Checker = authenticode) -> dict[str, Any]:
    """ok only when there's at least one DLL and every one is validly signed."""
    if not dlls:
        return {"ok": False, "checked": 0, "unsigned": [], "reason": "onnxruntime-genai isn't installed"}
    try:
        status = checker(dlls)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "checked": 0, "unsigned": [], "reason": f"signature check failed: {type(exc).__name__}"}
    by_path = {str(k).lower(): v for k, v in status.items()}  # Windows paths: match without case
    bad = [p.name for p in dlls if by_path.get(str(p).lower()) != "Valid"]
    return {"ok": not bad, "checked": len(dlls), "unsigned": bad,
            "reason": "" if not bad else f"{len(bad)} unsigned or invalid DLL(s): Smart App Control would block them"}


def time_job(stream: Stream, job: dict[str, Any], clock: Callable[[], float] = time.perf_counter) -> dict[str, Any]:
    start = clock()
    first: float | None = None
    pieces: list[str] = []
    for token in stream(job["prompt"], int(job["max_new_tokens"])):
        if first is None:
            first = clock()
        pieces.append(str(token))
    end = clock()
    count = len(pieces)
    gen_s = end - (first if first is not None else start)
    text = "".join(pieces).strip()
    out: dict[str, Any] = {"key": job["key"], "name": job["name"], "tokens": count,
                           "first_token_ms": round(((first or end) - start) * 1000),
                           "tok_s": round((count - 1) / gen_s, 1) if count > 1 and gen_s > 0 else None,
                           "total_ms": round((end - start) * 1000), "output": text[:160]}
    if job.get("labels"):
        out["label_ok"] = pick_label(text, list(job["labels"])) is not None
    return out


def run(model_dir: str, data_dir: Path, stream_factory: Callable[[str], Stream] = ort_stream,
        dlls: Iterable[Path] | None = None, checker: Checker = authenticode,
        clock: Callable[[], float] = time.perf_counter, jobs: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Bench ``model_dir`` and write the result. Returns {'ran': False, ...} without writing when there's no
    model; writes a 'blocked' result when the DLLs aren't all signed (the model is never loaded then)."""
    model_dir = (model_dir or "").strip()
    if not model_dir or not Path(model_dir).is_dir():
        return {"ran": False, "reason": "no local model installed (BASIL_LOCAL_MODEL is blank or not a folder)"}
    sig = check_signatures(list(runtime_dlls() if dlls is None else dlls), checker)
    result: dict[str, Any] = {"ran": False, "model": Path(model_dir).name, "signatures": sig,
                              "at": datetime.now().isoformat(timespec="minutes"), "jobs": []}
    if not sig["ok"]:
        result["reason"] = sig["reason"]
    else:
        try:
            stream = stream_factory(model_dir)
            result["jobs"] = [time_job(stream, job, clock) for job in (jobs or JOBS)]
            result["ran"] = True
        except Exception as exc:  # noqa: BLE001
            result["reason"] = f"{type(exc).__name__}: {exc}"[:200]
    write(data_dir, result)
    return result


def write(data_dir: Path, result: dict[str, Any]) -> Path:
    path = Path(data_dir) / RESULT_FILE
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return path


def systems_line(data_dir: Path) -> dict[str, Any] | None:
    """The Systems row for the last bench, or None when it has never run."""
    path = Path(data_dir) / RESULT_FILE
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    when = str(result.get("at") or "")[:16].replace("T", " ")
    if not result.get("ran"):
        return {"name": "Local model bench", "ok": False, "detail": f"{result.get('model') or 'model'} · {when}",
                "error": str(result.get("reason") or "didn't run")}
    jobs = result.get("jobs") or []
    firsts = [j["first_token_ms"] for j in jobs if j.get("first_token_ms") is not None]
    rates = [j["tok_s"] for j in jobs if j.get("tok_s")]
    detail = (f"{result.get('model')} · first token {round(sum(firsts) / len(firsts))} ms" if firsts else
              str(result.get("model")))
    if rates:
        detail += f" · {round(sum(rates) / len(rates), 1)} tok/s"
    return {"name": "Local model bench", "ok": True, "detail": f"{detail} · {when}"}
