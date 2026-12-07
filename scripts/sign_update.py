"""Signs a one-click release zip for the app's updater (basil/updates.py).

    python scripts/sign_update.py RELEASE.zip --version 0.1.4 --min-from 0.1.3 --key KEY.pem

Writes update.json and update.json.sig next to the zip; upload both to the GitHub release with the zip. The key is
the release key's private half (ed25519, PEM): keep it off every repository. Prints one line with the zip's SHA-256.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys


def sign(zip_path: str, version: str, min_from: str | None, key_path: str) -> str:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    if not re.fullmatch(r"\d+(?:\.\d+){1,3}", version) or (min_from and not re.fullmatch(r"\d+(?:\.\d+){1,3}", min_from)):
        raise ValueError("versions look like 0.1.4")
    h = hashlib.sha256()
    with open(zip_path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    with open(key_path, "rb") as f:
        key = load_pem_private_key(f.read(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("the key is not an ed25519 private key")
    info = {"version": version, "zip": os.path.basename(zip_path), "size": os.path.getsize(zip_path),
            "sha256": h.hexdigest(), "min_from": min_from}
    data = (json.dumps(info, indent=1) + "\n").encode()
    folder = os.path.dirname(os.path.abspath(zip_path))
    with open(os.path.join(folder, "update.json"), "wb") as f:
        f.write(data)
    with open(os.path.join(folder, "update.json.sig"), "wb") as f:
        f.write(key.sign(data))
    return info["sha256"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Write update.json and update.json.sig next to a release zip.")
    ap.add_argument("zip")
    ap.add_argument("--version", required=True)
    ap.add_argument("--min-from")
    ap.add_argument("--key", required=True)
    a = ap.parse_args(argv)
    try:
        sha = sign(a.zip, a.version, a.min_from, a.key)
    except (OSError, ValueError) as exc:
        print(f"not signed: {exc}", file=sys.stderr)
        return 1
    print(f"signed {os.path.basename(a.zip)} {a.version}: sha256 {sha}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
