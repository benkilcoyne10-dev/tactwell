import asyncio
import sqlite3
from datetime import datetime

from basil.cos.lastturn import LastTurn


class DB:
    def __init__(self):
        self.c = sqlite3.connect(":memory:")
        self.c.row_factory = sqlite3.Row
        self.c.execute("CREATE TABLE undo_journal(id INTEGER PRIMARY KEY, ts REAL, label TEXT, kind TEXT DEFAULT 'house', status TEXT DEFAULT 'pending')")

    own = "[]"

    def get_setting(self, key, default=None):
        return self.own

    def execute(self, sql, params=()):
        return self.c.execute(sql, params)


def make():
    db = DB()
    return db, LastTurn(db, lambda: 100.0)


def ask(turn, text="what did you just do", person=True):
    return asyncio.run(turn.instant(text, person))


def test_nothing_heard_yet():
    assert "haven't heard" in ask(make()[1])[0]


def test_tools_and_changes_since_the_turn_started():
    db, turn = make()
    db.execute("INSERT INTO undo_journal(ts, label) VALUES(50, 'old thing')")
    db.execute("INSERT INTO undo_journal(ts, label) VALUES(101, 'office lamp off')")
    turn.record("lamp off", {"text": "Done.", "tool_calls": [{"name": "set_light", "ok": True, "result": "{}"},
                                                             {"name": "send_text", "ok": False, "result": "x"}]}, 100)
    said = ask(turn)[0]
    assert said == 'I heard: "lamp off". Set light ran. Send text failed. Changed: office lamp off.'


def test_nothing_ran_and_the_question_is_not_the_last_turn():
    _, turn = make()
    turn.record("how are you", {"text": "Fine."}, 100)
    turn.record("Basil, what did you just hear?", {"text": "x", "protocol": True}, 100)
    assert 'Nothing ran. I only answered: "Fine."' in ask(turn, "What did you hear?")[0]


def test_held_action_is_not_called_done():
    _, turn = make()
    turn.record("unlock", {"text": "Say yes.", "tool_calls": [
        {"name": "set_lock", "ok": True, "result": '{"status": "pending"}'}]}, 100)
    assert "waiting for your yes" in ask(turn)[0]


def test_private_gate_and_non_person():
    _, turn = make()
    turn.record("secret thing", {"text": "ok"}, 100)

    async def shared():
        return False

    turn.private = shared
    assert "secret" not in ask(turn)[0]
    assert ask(turn, person=False) is None
    assert ask(turn, "what did you do last night") is None


def test_what_did_you_do_today():
    db = DB()
    noon = datetime(2026, 12, 14, 12, 0).timestamp()
    turn = LastTurn(db, lambda: noon)
    assert ask(turn, "what did you do today")[0] == "I haven't logged any changes today."
    assert ask(turn, "what did you do yesterday")[0] == "I didn't log any changes yesterday."
    for ts, label, status in ((noon - 86400, "yesterday's", "pending"), (noon - 60, "office lamp off", "pending"),
                              (noon - 30, "taken back", "undone")):
        db.execute("INSERT INTO undo_journal(ts, label, status) VALUES(?,?,?)", (ts, label, status))
    db.own = '[{"at": "2026-12-14T03:00", "text": "Filed a receipt."}, {"at": "2026-12-13T03:00", "text": "old"}]'
    assert ask(turn, "What have you done today?")[0] == "Today: office lamp off; Filed a receipt."
    assert ask(turn, "What did you do yesterday?")[0] == "Yesterday: yesterday's; old."
    assert ask(turn, "what did you do today", person=False) is None


def test_repeat_that_says_the_last_answer_again():
    _, turn = make()
    assert ask(turn, "repeat that") is None  # nothing said since the start: the model's
    turn.record("what's 2 plus 2", {"text": "4.", "protocol": True}, 100)
    assert ask(turn, "Basil, say that again, please") == ("4.", "last_turn")
    turn.record("repeat that", {"text": "4.", "protocol": True}, 100)  # asking again doesn't replace the turn
    assert ask(turn, "What did you just say?")[0] == "4."
    assert ask(turn, "what did i just ask")[0].startswith('I heard: "what\'s 2 plus 2".')
    assert ask(turn, "repeat that", person=False) is None

    async def shared() -> bool:
        return False

    turn.private = shared
    assert ask(turn, "repeat that")[0] == "Ask me that when it's just you, or from your phone."
