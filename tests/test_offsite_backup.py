import pytest

pytest.importorskip("cryptography")  # the Intel Mac package leaves it out; test_offsite_no_crypto.py covers that

from basil import offsite
from basil.backup import BackupError

PASS = "correct horse battery"


def _backups(tmp_path):
    for day, text in (("2026-12-09", "old"), ("2026-12-10", "new")):
        d = tmp_path / "backups" / day
        (d / "records").mkdir(parents=True)
        (d / "basil.db").write_bytes(text.encode())
        (d / "records" / "lease.txt").write_text("private words", encoding="utf-8")
    return tmp_path / "backups"


def test_newest_backup_round_trips_and_is_unreadable_without_the_passphrase(tmp_path):
    sealed = offsite.make(_backups(tmp_path), tmp_path / "out", PASS)
    assert sealed.name == "basil-offsite-2026-12-10.enc"
    blob = sealed.read_bytes()
    assert b"private words" not in blob and b"lease.txt" not in blob
    back = offsite.unpack(sealed, tmp_path / "back", PASS)
    assert (back / "basil.db").read_bytes() == b"new"
    assert (back / "records" / "lease.txt").read_text(encoding="utf-8") == "private words"


@pytest.mark.parametrize("damage", ["passphrase", "flip", "not-ours"])
def test_a_bad_open_writes_nothing(tmp_path, damage):
    sealed = offsite.make(_backups(tmp_path), tmp_path / "out", PASS)
    if damage == "flip":
        blob = bytearray(sealed.read_bytes())
        blob[-1] ^= 1
        sealed.write_bytes(bytes(blob))
    if damage == "not-ours":
        sealed.write_bytes(b"hello")
    with pytest.raises(BackupError):
        offsite.unpack(sealed, tmp_path / "back", "wrong passphrase!" if damage == "passphrase" else PASS)
    assert not (tmp_path / "back").exists()


def test_refuses_a_short_passphrase_no_backup_and_a_full_folder(tmp_path):
    with pytest.raises(BackupError, match="at least"):
        offsite.make(_backups(tmp_path), tmp_path / "out", "short")
    with pytest.raises(BackupError, match="no backup"):
        offsite.make(tmp_path / "nothing", tmp_path / "out", PASS)
    assert not (tmp_path / "out").exists()
    sealed = offsite.make(tmp_path / "backups", tmp_path / "out", PASS)
    with pytest.raises(BackupError, match="isn't empty"):
        offsite.unpack(sealed, tmp_path / "backups", PASS)


def test_command_asks_twice_and_stops_on_a_mismatch(tmp_path, monkeypatch, capsys):
    typed = iter([PASS, PASS + "x", PASS, PASS])
    monkeypatch.setattr(offsite.getpass, "getpass", lambda _prompt: next(typed))
    argv = ["make", str(tmp_path / "out"), "--backups", str(_backups(tmp_path))]
    assert offsite.main(argv) == 1
    assert not (tmp_path / "out").exists()
    assert offsite.main(argv) == 0
    assert "basil-offsite-2026-12-10.enc" in capsys.readouterr().out
