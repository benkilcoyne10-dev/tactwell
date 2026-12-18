"""Local-first background jobs: a job goes to the local brain when the user's background switch says Local and it
answers, falls back to Claude otherwise, and every run is logged with its mind and cost. Fakes only, no network."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from basil.brain.jobs import job_costs, record_job, try_local
from basil.brain.local_engine import LocalEngine

TODAY = date(2026, 11, 28)


class _Local:
    def __init__(self, ready=True, text="Local summary.", fail=False):
        self._ready, self.text, self.fail, self.calls = ready, text, fail, []

    async def ready(self):
        return self._ready

    async def complete(self, system, user, max_tokens=400):
        self.calls.append((system, user, max_tokens))
        if self.fail:
            raise RuntimeError("model crashed")
        return self.text


def _brain(db, mode="local", local=None):
    return SimpleNamespace(background_mode=lambda: mode, local=local,
                           ledger=SimpleNamespace(db=db, _today=lambda: TODAY))


async def test_local_runs_the_job_when_the_switch_says_local(db):
    local = _Local()
    brain = _brain(db, "local", local)
    assert await try_local(brain, "rewind", "sys", "facts", 300) == "Local summary."
    assert local.calls == [("sys", "facts", 300)]
    jobs = job_costs(db, TODAY)
    assert jobs["jobs"] == [{"purpose": "rewind", "runs": 1, "local": 1, "claude": 0, "cost": 0.0}]
    assert jobs["local_share"] == 1.0


async def test_claude_keeps_it_when_the_switch_says_claude_or_local_is_down(db):
    local = _Local()
    assert await try_local(_brain(db, "claude", local), "rewind", "s", "u") is None
    assert local.calls == []  # The user's switch is respected: Claude, untouched
    assert await try_local(_brain(db, "local", _Local(ready=False)), "rewind", "s", "u") is None
    assert await try_local(_brain(db, "local", _Local(fail=True)), "rewind", "s", "u") is None
    assert await try_local(_brain(db, "local", _Local(text="")), "rewind", "s", "u") is None
    assert await try_local(_brain(db, "local", None), "rewind", "s", "u") is None
    assert await try_local(None, "rewind", "s", "u") is None
    assert job_costs(db, TODAY)["jobs"] == []  # nothing ran locally, so nothing logged as local


async def test_offline_sends_the_job_local_whatever_the_switch_says(db):
    brain = _brain(db, "claude", _Local())
    brain.is_offline = lambda: True
    assert await try_local(brain, "rewind", "s", "u") == "Local summary."


def test_job_costs_add_up_per_purpose_over_the_week(db):
    brain = _brain(db)
    record_job(brain, "war_council", "claude", 0.0123)
    record_job(brain, "rewind", "claude", 0.004)
    record_job(brain, "rewind", "local", 0.0)
    out = job_costs(db, TODAY)
    assert [j["purpose"] for j in out["jobs"]] == ["war_council", "rewind"]  # costliest first
    rewind = out["jobs"][1]
    assert rewind == {"purpose": "rewind", "runs": 2, "local": 1, "claude": 1, "cost": 0.004}
    assert out["cost"] == 0.0163 and out["local_share"] == 0.33
    assert job_costs(db, date(2026, 12, 10))["jobs"] == []  # outside the 7 days


def test_record_job_without_a_ledger_is_a_no_op():
    record_job(SimpleNamespace(), "rewind", "local")


class _Resp:
    status = 200

    def __init__(self, body):
        self.body = body

    async def json(self, content_type=None):
        return self.body

    async def text(self):
        return ""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class _Session:
    def __init__(self):
        self.posts = []

    def post(self, url, json=None, timeout=None):
        self.posts.append((url, json))
        if url.endswith(("/api/generate", "/api/show")):  # /api/show answers: the server is Ollama
            return _Resp({})
        return _Resp({"message": {"content": " The day in two lines. "}, "done_reason": "stop"})

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


async def test_local_engine_complete_is_one_plain_call_with_no_tools(bus):
    sess = _Session()
    eng = LocalEngine(bus, None, "http://127.0.0.1:11434/v1", "basil", lambda: "", session_factory=lambda: sess)
    assert await eng.complete("sys", "facts", 200) == "The day in two lines."
    url, body = next(p for p in sess.posts if p[0].endswith("/api/chat"))  # Ollama's own API: it takes a context size
    assert body["stream"] is False and "tools" not in body and body["options"] == {"num_ctx": 32768, "num_predict": 200}
    assert body["messages"][0] == {"role": "system", "content": "sys"}
    assert sess.posts[-1][0].endswith("/api/generate")  # kept warm for the next job
    assert eng.stats["jobs"] == 1
