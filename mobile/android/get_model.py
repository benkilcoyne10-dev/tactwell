"""Put the small speech model the Android app listens with into the app (40 MB download, 68 MB unpacked, Apache 2.0).
The same model, from the same place and with the same checks, as the hands-free mic on the PC.

    python mobile/android/get_model.py
"""
import runpy
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TO = Path(__file__).resolve().parent / "app" / "src" / "main" / "assets" / "model-en-us"

if __name__ == "__main__":
    # the one file, not the whole assistant with everything it needs
    download = runpy.run_path(str(ROOT / "basil" / "voice" / "wakemodel.py"))["download"]
    if not (TO / "am" / "final.mdl").exists():
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(download(tmp), TO, dirs_exist_ok=True)
    print("speech model ready")
