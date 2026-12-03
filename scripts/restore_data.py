"""Put a nightly backup of Basil's data back. Stop Basil and his supervisor first.

    python scripts/restore_data.py                       # list the backups
    python scripts/restore_data.py 2026-11-29            # the database
    python scripts/restore_data.py 2026-11-29 --files    # and the files saved beside it

What it replaces is moved to data/replaced-<time>/, never deleted.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from basil.backup import BackupError, backup_files, restore  # noqa: E402
from basil.config import Settings  # noqa: E402
from basil.supervise import basil_up  # noqa: E402


def main(argv: list[str], settings: Settings | None = None) -> int:
    settings = settings or Settings.from_env()
    folder = Path(settings.data_dir) / "backups"
    days = [a for a in argv if not a.startswith("-")]
    if not days:
        print("\n".join(sorted(p.name for p in folder.glob("????-??-??") if p.is_dir())) or f"no backups in {folder}")
        return 0
    if basil_up(settings.port):
        print("Basil is running. Stop him (and his supervisor) first; nothing was changed.")
        return 1
    try:
        aside = restore(folder / days[0], settings.db_path, backup_files(settings) if "--files" in argv else [])
    except (BackupError, OSError) as exc:
        print(f"restore stopped: {exc}")
        return 1
    print(f"restored {days[0]}. What it replaced is in {aside}")
    return 0


if __name__ == "__main__":
    os.chdir(ROOT)  # settings paths are relative to the project
    raise SystemExit(main(sys.argv[1:]))
