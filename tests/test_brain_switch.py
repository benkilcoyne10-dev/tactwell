import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from basil.brain.switch import register_brain_tools, setting


class DB:
    def __init__(self): self.d = {}
    def get_setting(self, k, default=None): return self.d.get(k, default)
    def set_setting(self, k, v): self.d[k] = v


class Reg:
    def register(self, t): self.t = t


class Bus:
    async def publish(self, *a): self.got = a


def run(ready=True, now=None, db=None):
    db, reg, bus = db or DB(), Reg(), Bus()
    clock = SimpleNamespace(now=lambda: now)
    async def lr(): return ready
    register_brain_tools(reg, db, clock, bus, lr)
    return db, lambda a, src="voice": asyncio.run(reg.t.handler(a, SimpleNamespace(source=src)))


NOW = datetime(2026, 12, 1, 22, 0, tzinfo=timezone.utc)


def test_switch_local_both():
    db, call = run(now=NOW)
    out = call({"brain": "local"})
    assert out["mode"] == out["background"] == "local" and out["until"] is None


def test_scope_chat_only():
    db, call = run(now=NOW)
    out = call({"brain": "local", "scope": "chat"})
    assert (out["mode"], out["background"]) == ("local", "claude")


def test_until_morning_reverts_at_six():
    db, call = run(now=NOW)
    out = call({"brain": "local", "until_morning": True})
    assert out["until"].startswith("2026-12-02T06:00")
    assert setting(db, "brain.mode", NOW + timedelta(hours=7)) == "local"
    assert setting(db, "brain.mode", NOW + timedelta(hours=9)) == "claude"
    assert setting(db, "brain.background", NOW + timedelta(hours=9)) == "claude"


def test_not_ready_and_strangers_refused():
    db, call = run(ready=False, now=NOW)
    assert "error" in call({"brain": "local"}) and db.d == {}
    assert "error" in call({"brain": "local"}, src="autonomous")
    assert "error" in call({"brain": "bogus"})

