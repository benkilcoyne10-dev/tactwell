from basil.soundmap import sound_map


class Tablets:
    def __init__(self, status):
        self._status = status

    def status(self):
        return self._status


class Surround:
    def __init__(self, running=False, state=None, tablet=None, engine=None):
        self.running, self.state, self.tablets = running, state or {}, Tablets(tablet or {})
        self._engine = engine or {}

    def lag(self):
        return {"ms": 340.0, "measured_at": 1.0}

    def _json(self, _key):
        return self._engine


def by_key(rows):
    return {r["key"]: r for r in rows}


def test_surround_off_lists_every_device_without_claiming_it_is_connected():
    m = by_key(sound_map(Surround(), {"stations": []}, "none"))
    assert list(m) == ["edifier", "emeet", "laptop", "monitor", "tablet"]
    assert m["edifier"]["room"] == "a room with no mic" and m["edifier"]["delay"] == "measured"
    assert m["edifier"]["connected"] is None and m["laptop"]["connected"] is None
    assert m["laptop"]["delay"] == "assumed" and m["laptop"]["delay_ms"] == 42
    assert m["tablet"]["connected"] is False and m["tablet"]["delay_ms"] is None


def test_running_report_marks_live_missing_and_extra_speakers():
    state = {"outputs": [{"key": "laptop", "engine_ms": 46.0, "hw_ms": 2.0, "calibrated": True},
                         {"key": "jbl", "name": "Speakers (JBL)", "engine_ms": 15.0, "hw_ms": 180.0}],
             "gone": {"monitor": "not connected"}}
    s = Surround(True, state, {"tablet": {"connected": True, "report": {"out_ms": 162.4}}})
    m = by_key(sound_map(s, {"stations": [{"name": "living", "online": False}]}, "pc"))
    assert m["laptop"]["connected"] is True and m["laptop"]["delay_ms"] == 48
    assert m["laptop"]["delay"] == "part measured"
    assert m["monitor"]["connected"] is False and m["monitor"]["note"] == "not connected"
    assert m["emeet"]["connected"] is None  # surround leaves it out: nothing looked
    assert m["jbl"]["name"] == "Speakers (JBL)" and m["jbl"]["delay_ms"] == 195
    assert m["tablet"]["connected"] is True and m["tablet"]["delay_ms"] == 162
