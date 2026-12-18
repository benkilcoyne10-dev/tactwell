"""One encrypted file holding the newest nightly backup, safe to keep somewhere that isn't this PC.

    python -m basil.offsite make <folder>          # writes <folder>\\basil-offsite-<date>.enc
    python -m basil.offsite open <file> <folder>   # unpacks it into an empty folder

The passphrase is typed each time and never stored: a copy of it kept on this PC would be lost with the PC, and
would open the file for anyone who got in. Basil uploads nothing; the user puts the file where they want it.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import io
import os
import sys
import zipfile
from pathlib import Path

from .backup import BackupError, _days

MAGIC = b"BASILOFF1"
SALT, NONCE = 16, 12
MIN_PASSPHRASE = 12


def _key(passphrase: str, salt: bytes) -> bytes:
    return hashlib.scrypt(passphrase.encode("utf-8"), salt=salt, n=2**15, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=32)


def _cipher():
    """AESGCM and InvalidTag. The Intel Mac package leaves out cryptography: that is said in a line, not a traceback."""
    try:
        from cryptography.exceptions import InvalidTag
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        raise BackupError("the encrypted copy needs the cryptography package, which this install doesn't have; "
                          "nothing was written") from None
    return AESGCM, InvalidTag


def make(backups: Path, out: Path, passphrase: str) -> Path:
    """Encrypt the newest backup day under ``backups`` into ``out``; returns the file."""
    if len(passphrase) < MIN_PASSPHRASE:
        raise BackupError(f"the passphrase needs at least {MIN_PASSPHRASE} characters; nothing was written")
    days = [d for d in _days(Path(backups)) if (d / "basil.db").is_file()]
    if not days:
        raise BackupError(f"there's no backup in {backups} to copy")
    day = days[-1]
    AESGCM, _ = _cipher()
    # shortcut: zipped and encrypted in memory; stream it in chunks if a backup reaches hundreds of MB
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(day.rglob("*")):
            if f.is_file():
                zf.write(f, f.relative_to(day).as_posix())
    salt, nonce = os.urandom(SALT), os.urandom(NONCE)
    sealed = AESGCM(_key(passphrase, salt)).encrypt(nonce, buf.getvalue(), MAGIC)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"basil-offsite-{day.name}.enc"
    tmp = target.with_name(target.name + ".partial")
    tmp.write_bytes(MAGIC + salt + nonce + sealed)
    tmp.replace(target)
    return target


def unpack(file: Path, into: Path, passphrase: str) -> Path:
    """Decrypt ``file`` into the empty folder ``into``; nothing is written unless the passphrase fits."""
    into = Path(into)
    if into.exists() and any(into.iterdir()):
        raise BackupError(f"{into} isn't empty; pick a new folder")
    blob = Path(file).read_bytes()
    head = len(MAGIC) + SALT + NONCE
    if not blob.startswith(MAGIC) or len(blob) <= head:
        raise BackupError(f"{file} isn't a Basil offsite backup")
    salt, nonce = blob[len(MAGIC):len(MAGIC) + SALT], blob[len(MAGIC) + SALT:head]
    AESGCM, InvalidTag = _cipher()
    try:
        data = AESGCM(_key(passphrase, salt)).decrypt(nonce, blob[head:], MAGIC)
    except InvalidTag:
        raise BackupError("wrong passphrase, or the file is damaged; nothing was written") from None
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        zf.extractall(into)
    return into


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m basil.offsite", description="Encrypted copy of Basil's newest backup.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make", help="write the encrypted file into a folder")
    m.add_argument("folder", type=Path)
    m.add_argument("--backups", type=Path, default=Path("data/backups"))
    o = sub.add_parser("open", help="unpack an encrypted file into an empty folder")
    o.add_argument("file", type=Path)
    o.add_argument("folder", type=Path)
    args = ap.parse_args(argv)
    try:
        _cipher()  # before the passphrase is asked for
        passphrase = getpass.getpass("Passphrase: ")
        if args.cmd == "make":
            if getpass.getpass("Same passphrase again: ") != passphrase:
                raise BackupError("the two didn't match; nothing was written")
            target = make(args.backups, args.folder, passphrase)
            print(f"Wrote {target}. Without that passphrase nobody can open it, you included.")
        else:
            print(f"Unpacked into {unpack(args.file, args.folder, passphrase)}.")
    except (BackupError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
