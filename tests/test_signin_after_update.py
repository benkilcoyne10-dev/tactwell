from datetime import datetime

from basil.selfcheck import SelfCheck, signin_after_update_off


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


def test_reads_the_policy_and_the_settings_switch():
    assert signin_after_update_off(lambda: 1, lambda: []) is True
    assert signin_after_update_off(lambda: None, lambda: [1]) is True
    assert signin_after_update_off(lambda: 0, lambda: [0]) is False
    assert signin_after_update_off(lambda: None, lambda: []) is False


def test_said_once_and_only_when_off(tmp_path):
    off = [True]
    check = SelfCheck(Db(), Clock(), tmp_path, signin_off=lambda: off[0])
    first = check._signin()
    assert first["status"] == "warn" and "stays down until you sign in" in first["detail"]
    assert check._signin()["status"] == "ok"
    off[0] = False
    assert check._signin() is None
    off[0] = True
    assert check._signin()["status"] == "warn"


def test_silent_when_not_wired(tmp_path):
    assert SelfCheck(Db(), Clock(), tmp_path)._signin() is None
