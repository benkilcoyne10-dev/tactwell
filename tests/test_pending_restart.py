from datetime import datetime

from basil.selfcheck import SelfCheck, pending_restart


class Clock:
    def now(self):
        return datetime(2026, 12, 13, 4, 0)


class Db:
    def __init__(self):
        self.s = {}

    def get_setting(self, key, default=""):
        return self.s.get(key, default)

    def set_setting(self, key, value):
        self.s[key] = value


def test_said_once_per_pending_restart_and_again_for_the_next_one(tmp_path):
    state = [(7, 1)]
    check = SelfCheck(Db(), Clock(), tmp_path, restart=lambda: state[0])
    first = check._restart_due()
    assert first["status"] == "warn" and "between 1 AM and 7 AM" in first["detail"]
    assert check._restart_due()["status"] == "ok"  # not every morning
    state[0] = False
    assert check._restart_due() is None
    state[0] = (8, 17)
    again = check._restart_due()
    assert again["status"] == "warn" and "between 5 PM and 8 AM" in again["detail"]


def test_silent_when_unknown_or_not_wired(tmp_path):
    assert SelfCheck(Db(), Clock(), tmp_path, restart=lambda: None)._restart_due() is None
    assert SelfCheck(Db(), Clock(), tmp_path)._restart_due() is None


def test_reads_the_registry():
    values = {"RebootRequired": True, "ActiveHoursStart": 7, "ActiveHoursEnd": 1}
    assert pending_restart(values.get) == (7, 1)
    assert pending_restart(lambda name: None) is False
    assert pending_restart(lambda name: True if name == "RebootRequired" else None) == ()


def test_no_active_hours_still_warns(tmp_path):
    got = SelfCheck(Db(), Clock(), tmp_path, restart=lambda: ())._restart_due()
    assert got["status"] == "warn" and "on its own" in got["detail"]
