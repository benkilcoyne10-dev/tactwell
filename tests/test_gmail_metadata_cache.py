"""Mail scans share each message's headers, so a burst doesn't hit Gmail's rate limit."""

import asyncio

import pytest

from basil.integrations import google as g


class Call:
    def __init__(self, fn):
        self.execute = fn


class Gmail:
    def __init__(self, ids, refuse_at=None):
        self.ids, self.refuse_at, self.gets = ids, refuse_at, []

    def users(self):
        return self

    def messages(self):
        return self

    def list(self, **kw):
        return Call(lambda: {"messages": [{"id": i} for i in self.ids]})

    def get(self, id, **kw):
        def run():
            if id == self.refuse_at:
                self.refuse_at = None
                raise RuntimeError("rateLimitExceeded")
            self.gets.append(id)
            return {"id": id, "labelIds": ["UNREAD"], "payload": {"headers": []}}

        return Call(run)

    def modify(self, **kw):
        return Call(lambda: {})


def workspace(gmail, write=False):
    return g.GoogleWorkspace("none.json", "none-token.json", service_factory=lambda n, v, c: gmail, write=write)


def test_a_second_scan_reuses_headers():
    gmail = Gmail(["a", "b"])
    ws = workspace(gmail)
    assert ws._emails_sync(1, 5, "") == ws._emails_sync(24, 5, "other")
    assert gmail.gets == ["a", "b"]


def test_a_refused_scan_resumes_where_it_stopped():
    gmail = Gmail(["a", "b", "c"], refuse_at="c")
    ws = workspace(gmail)
    with pytest.raises(RuntimeError):
        ws._emails_sync(1, 5, "")
    assert [m["id"] for m in ws._emails_sync(1, 5, "")] == ["a", "b", "c"]
    assert gmail.gets == ["a", "b", "c"]


class HttpError(Exception):  # _call knows googleapiclient's error by this name
    pass


def test_a_rate_limited_call_waits_and_tries_once_more(monkeypatch):
    monkeypatch.setattr(g, "RATE_LIMIT_PAUSE_S", 0)
    ws = workspace(Gmail([]))
    tries = []

    def refused(times):
        def run():
            tries.append(1)
            if len(tries) <= times:
                raise HttpError("403 'reason': 'rateLimitExceeded'")
            return "ok"

        return run

    assert asyncio.run(ws._call(refused(1))) == "ok" and len(tries) == 2
    tries.clear()
    with pytest.raises(HttpError):  # still refused: one retry, no more
        asyncio.run(ws._call(refused(5)))
    assert len(tries) == 2
    tries.clear()
    with pytest.raises(HttpError):  # a send is never tried again on its own
        asyncio.run(ws._call(refused(1), once=True))
    assert len(tries) == 1


def test_headers_are_read_again_after_five_minutes_or_a_label_change(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(g.time, "monotonic", lambda: now[0])
    gmail = Gmail(["a"])
    ws = workspace(gmail, write=True)
    ws._emails_sync(1, 5, "")
    now[0] += g.METADATA_TTL_S + 1
    ws._emails_sync(1, 5, "")
    assert gmail.gets == ["a", "a"]
    ws._require_write = lambda: None
    ws._labels_sync("a", [], ["UNREAD"])
    ws._emails_sync(1, 5, "")
    assert gmail.gets == ["a", "a", "a"]


def test_week_old_mail_is_reused_for_an_hour(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(g.time, "monotonic", lambda: now[0])
    gmail = Gmail(["a"])
    plain = gmail.get

    def get(id, **kw):
        call = plain(id, **kw)
        return Call(lambda: {**call.execute(), "internalDate": str(int((g.time.time() - g.OLD_MAIL_S - 60) * 1000))})

    gmail.get = get
    ws = workspace(gmail)
    ws._emails_sync(1, 5, "")
    now[0] += g.METADATA_TTL_S + 1
    ws._emails_sync(1, 5, "")
    assert gmail.gets == ["a"]
    now[0] += g.OLD_MAIL_TTL_S
    ws._emails_sync(1, 5, "")
    assert gmail.gets == ["a", "a"]


class History(Gmail):
    """A Gmail that can say what changed."""

    def __init__(self, ids):
        super().__init__(ids)
        self.changed, self.expired, self.asked = [], False, []

    def getProfile(self, **kw):
        return Call(lambda: {"historyId": "1"})

    def history(self):
        gmail = self

        class H:
            def list(self, startHistoryId, pageToken=None, **kw):
                def run():
                    gmail.asked.append(startHistoryId)
                    if gmail.expired:
                        raise HttpError("404")
                    return {"historyId": "2", "history": [{"messages": [{"id": i} for i in gmail.changed]}]}

                return Call(run)

        return H()


def test_only_mail_that_changed_is_read_again(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(g.time, "monotonic", lambda: now[0])
    gmail = History(["a", "b"])
    ws = workspace(gmail)
    ws._emails_sync(1, 5, "")
    gmail.changed = ["b"]
    now[0] += g.HISTORY_EVERY_S + 1
    ws._emails_sync(1, 5, "")
    assert gmail.gets == ["a", "b", "b"] and gmail.asked == ["1"]
    ws._emails_sync(1, 5, "")  # within the minute: not asked again
    assert gmail.asked == ["1"]


def test_an_expired_history_cursor_starts_over(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(g.time, "monotonic", lambda: now[0])
    gmail = History(["a"])
    ws = workspace(gmail)
    ws._emails_sync(1, 5, "")
    gmail.expired = True
    now[0] += g.HISTORY_EVERY_S + 1
    assert [m["id"] for m in ws._emails_sync(1, 5, "")] == ["a"]  # mail still loads
    now[0] += g.HISTORY_EVERY_S + 1
    ws._emails_sync(1, 5, "")  # a new cursor: everything is read fresh
    assert gmail.gets == ["a", "a"]


@pytest.mark.skipif(not g.vault.available(), reason="sealing needs Windows")
def test_a_restart_does_not_read_old_mail_again(tmp_path):
    def start(ids, changed=()):
        gmail = History(ids)
        gmail.changed = list(changed)
        plain = gmail.get

        def get(id, **kw):
            call = plain(id, **kw)
            days = 1 if id == "new" else 30
            return Call(lambda: {**call.execute(), "internalDate": str(int((g.time.time() - days * 86400) * 1000))})

        gmail.get = get
        ws = workspace(gmail)
        ws.header_file = tmp_path / "gmail_headers.sealed"
        return gmail, ws

    gmail, ws = start(["a", "b", "new"])
    first = ws._emails_sync(1, 5, "")
    assert "UNREAD" not in ws.header_file.read_text(encoding="utf-8")  # sealed, not plain

    gmail, ws = start(["a", "b", "new"], changed=["b"])  # "b" was read on the phone while Basil was off
    assert ws._emails_sync(1, 5, "") == first
    assert gmail.gets == ["b", "new"]  # recent mail is never saved

    ws.header_file.write_text("dpapi:v1:damaged", encoding="utf-8")
    gmail, ws = start(["a"])
    ws._emails_sync(1, 5, "")
    assert gmail.gets == ["a"]
