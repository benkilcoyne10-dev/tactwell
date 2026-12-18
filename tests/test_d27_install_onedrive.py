"""D27-8: OneDrive is found from its own folders, and the note says what would sync.

A Desktop moved into OneDrive, or a sync folder named "OneDrive - Company", is synced too; the old check only
looked for "\\OneDrive" in the path and only mentioned the settings file, though the data folder (the
database) syncs as well. PowerShell can't run here: this reads the script.
"""
from __future__ import annotations

from pathlib import Path

INSTALL = Path(__file__).resolve().parent.parent / "installer" / "install.ps1"


def test_onedrive_folders_from_the_environment_count():
    text = INSTALL.read_text(encoding="ascii")
    line = next(l for l in text.splitlines() if l.startswith("$oneDrives = "))
    for name in ("$env:OneDrive,", "$env:OneDriveConsumer", "$env:OneDriveCommercial"):
        assert name in line


def test_note_names_data_and_a_way_out():
    text = INSTALL.read_text(encoding="ascii")
    note = text[text.index("if ($synced) {"):]
    note = note[:note.index("\n}\n")]
    assert "data folder" in note and "$env:USERPROFILE" in note and "lock" in note
