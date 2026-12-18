"""The Intel Mac package leaves out cryptography: ``python -m basil.offsite make`` says so in a line, asks for no
passphrase and writes nothing."""
import sys

from basil import offsite


def test_without_cryptography_the_offsite_copy_says_so_and_asks_nothing(tmp_path, monkeypatch, capsys):
    for name in [m for m in sys.modules if m == "cryptography" or m.startswith("cryptography.")] + ["cryptography"]:
        monkeypatch.setitem(sys.modules, name, None)  # every import of it now fails, as on that Mac
    asked = []
    monkeypatch.setattr(offsite.getpass, "getpass", lambda prompt="": asked.append(prompt) or "x" * 20)
    assert offsite.main(["make", str(tmp_path / "out"), "--backups", str(tmp_path)]) == 1
    err = capsys.readouterr().err
    assert "needs the cryptography package" in err and "Traceback" not in err
    assert asked == [] and not (tmp_path / "out").exists()
