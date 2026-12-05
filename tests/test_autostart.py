from pathlib import Path

from basil import autostart


def _appdata(tmp_path: Path) -> str:
    (tmp_path / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup").mkdir(parents=True)
    return str(tmp_path)


def test_status_reads_the_startup_folder(tmp_path):
    appdata = _appdata(tmp_path)
    assert autostart.status(appdata)["enabled"] is False
    autostart.shortcut(appdata).write_text("lnk")
    assert autostart.status(appdata)["enabled"] is True
    assert autostart.status(appdata)["app_installed"] is False


def test_enable_asks_windows_for_a_shortcut_to_the_launcher(tmp_path):
    appdata = _appdata(tmp_path)
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        autostart.shortcut(appdata).write_text("lnk")  # what WScript.Shell would do

    out = autostart.enable(appdata, run=fake_run)
    assert out["enabled"] is True
    script = calls[0][-1]
    assert calls[0][:3] == ["powershell.exe", "-NoProfile", "-NonInteractive"]
    assert "-m basil.autostart" in script and "Basil app.lnk" in script
    assert "basil.supervise" not in script  # the supervisor's own shortcut is never touched


def test_quotes_survive_an_apostrophe_in_the_path():
    assert autostart._ps_quote("C:\\Users\\Public\\o'neil") == "'C:\\Users\\Public\\o''neil'"


def test_disable_removes_only_our_shortcut(tmp_path):
    appdata = _appdata(tmp_path)
    ours = autostart.shortcut(appdata)
    supervisor = ours.with_name("Basil.lnk")
    ours.write_text("lnk")
    supervisor.write_text("lnk")
    assert autostart.disable(appdata)["enabled"] is False
    assert supervisor.exists()
    assert autostart.disable(appdata)["enabled"] is False  # already off is fine


def test_wait_for_returns_once_basil_answers():
    replies = iter([False, False, True])
    slept = []
    assert autostart.wait_for("u", 60, answers=lambda u: next(replies), sleep=slept.append, clock=lambda: 0.0)
    assert slept == [2.0, 2.0]


def test_wait_for_gives_up_after_the_timeout():
    now = [0.0]

    def sleep(s):
        now[0] += s

    assert not autostart.wait_for("u", 10, answers=lambda u: False, sleep=sleep, clock=lambda: now[0])
    assert now[0] >= 10


def test_open_app_prefers_the_installed_app(tmp_path):
    appdata = _appdata(tmp_path)
    opened = []
    assert autostart.open_app(appdata, start=opened.append, url="http://x/") == "browser"
    app = autostart.app_shortcut(appdata)
    app.parent.mkdir(parents=True)
    app.write_text("lnk")
    assert autostart.open_app(appdata, start=opened.append, url="http://x/") == "app"
    assert opened == ["http://x/", str(app)]
