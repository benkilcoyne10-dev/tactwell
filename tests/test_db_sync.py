from basil.db import Database


def test_writes_do_not_flush_the_disk_each_time(tmp_path):
    db = Database(tmp_path / "b.db")
    assert db.one("PRAGMA journal_mode")["journal_mode"] == "wal"  # NORMAL is only crash-safe with WAL
    assert db.one("PRAGMA synchronous")["synchronous"] == 1
    db.set_setting("k", "v")
    db.close()
    assert Database(tmp_path / "b.db").get_setting("k") == "v"
