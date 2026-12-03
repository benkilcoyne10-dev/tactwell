"""Local model bench: signatures first, three real jobs timed, a Systems line, and nothing at all without a model."""
from __future__ import annotations

import json
from pathlib import Path

from basil.brain.localbench import JOBS, RESULT_FILE, check_signatures, run, systems_line, time_job
from scripts.bench_local_llm import main


class Tick:
    """A fake clock: each call moves 10 ms."""

    def __init__(self):
        self.t = 0.0

    def __call__(self):
        self.t += 0.01
        return self.t


def fake_stream(answers):
    def factory(model_dir):
        def stream(prompt, max_new_tokens):
            for key, words in answers.items():
                if key in prompt:
                    yield from words[:max_new_tokens]
                    return
            yield from ["ok"]
        return stream
    return factory


def dlls(tmp_path):
    lib = tmp_path / "pkg"
    lib.mkdir()
    paths = [lib / "onnxruntime-genai.dll", lib / "onnxruntime_genai.cp312-win_amd64.pyd"]
    for p in paths:
        p.write_bytes(b"MZ")
    return paths


def test_no_model_does_nothing(tmp_path):
    out = run("", tmp_path)
    assert out["ran"] is False and "no local model" in out["reason"]
    assert run(str(tmp_path / "missing"), tmp_path)["ran"] is False
    assert not (tmp_path / RESULT_FILE).exists() and systems_line(tmp_path) is None


def test_unsigned_dll_blocks_before_loading(tmp_path):
    model = tmp_path / "phi"
    model.mkdir()
    paths = dlls(tmp_path)
    loaded = []
    checker = lambda ps: {str(ps[0]).upper(): "Valid", str(ps[1]): "NotSigned"}  # noqa: E731  (case-insensitive)
    out = run(str(model), tmp_path, stream_factory=lambda d: loaded.append(d), dlls=paths, checker=checker)
    assert out["ran"] is False and loaded == []
    assert out["signatures"]["unsigned"] == ["onnxruntime_genai.cp312-win_amd64.pyd"]
    line = systems_line(tmp_path)
    assert line["ok"] is False and "Smart App Control" in line["error"]


def test_signature_check_edges(tmp_path):
    assert check_signatures([])["reason"] == "onnxruntime-genai isn't installed"

    def boom(ps):
        raise OSError("no powershell")

    assert check_signatures(dlls(tmp_path), boom)["ok"] is False


def test_three_jobs_timed_and_written(tmp_path):
    model = tmp_path / "Phi-4-mini-instruct-onnx"
    model.mkdir()
    paths = dlls(tmp_path)
    answers = {"Black Friday": ["noise"], "status line": ["3", " packages", " today", ",", " event", " at", " 2"],
               "Rewrite": ["Light", " snow", " at", " 3"]}
    out = run(str(model), tmp_path, stream_factory=fake_stream(answers), dlls=paths,
              checker=lambda ps: {str(p): "Valid" for p in ps}, clock=Tick())
    assert out["ran"] is True and [j["key"] for j in out["jobs"]] == ["triage", "status", "rewrite"]
    triage, status, rewrite = out["jobs"]
    assert triage["label_ok"] is True and triage["output"] == "noise" and triage["tok_s"] is None  # one token
    # the clock moves 10 ms per reading: start, first token, end -> 6 more tokens in 10 ms
    assert status["first_token_ms"] == 10 and status["tokens"] == 7 and status["tok_s"] == 600.0
    assert rewrite["output"] == "Light snow at 3"
    saved = json.loads((tmp_path / RESULT_FILE).read_text(encoding="utf-8"))
    assert saved["model"] == "Phi-4-mini-instruct-onnx" and saved["signatures"]["ok"] is True
    line = systems_line(tmp_path)
    assert line["ok"] and line["detail"].startswith("Phi-4-mini-instruct-onnx · first token 10 ms · 450.0 tok/s")


def test_job_with_a_wrong_label_is_flagged():
    job = next(j for j in JOBS if j["key"] == "triage")
    out = time_job(lambda p, n: iter(["maybe"]), job, Tick())
    assert out["label_ok"] is False


def test_a_crash_while_loading_is_reported(tmp_path):
    model = tmp_path / "phi"
    model.mkdir()

    def broken(d):
        raise RuntimeError("bad model")

    out = run(str(model), tmp_path, stream_factory=broken, dlls=dlls(tmp_path),
              checker=lambda ps: {str(p): "Valid" for p in ps})
    assert out["ran"] is False and "bad model" in out["reason"]


def test_script_without_a_model_writes_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("BASIL_LOCAL_MODEL", str(tmp_path / "nope"))
    assert main(["--data", str(tmp_path)]) == 0
    assert "not run" in capsys.readouterr().out and list(Path(tmp_path).iterdir()) == []
