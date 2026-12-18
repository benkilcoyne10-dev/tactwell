""""Count my tasks" and "what did I add to my list today" are answered in code."""
from basil.cos.instant import _TASKS, _TASKS_ADDED


def test_count_my_tasks():
    assert _TASKS.match("count my tasks") and _TASKS.match("count my open to-dos")
    assert _TASKS_ADDED.match("what did i add to my list today")
    assert not _TASKS.match("count my blessings")
    assert not _TASKS_ADDED.match("what did i add to the list today")
