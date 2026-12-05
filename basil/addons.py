"""How to add an optional Python package (python-kasa, onnxruntime) to the install that is running now.

"pip install x" on its own reaches whichever Python is first on PATH, which is rarely the one Tactwell runs on:
* the one-click Windows zip runs on its own Python in runtime\\python, which has no pip and only reads the
  packages inside the zip, so nothing can be added to it;
* Docker runs as an ordinary user on the image's own Python, so a package goes in when the image is built
  (EXTRA_PIP in .env, see the Dockerfile);
* everywhere else (start.ps1's or start.sh's .venv, a plain install) it is this Python's own pip.
"""
from __future__ import annotations

import sys
from pathlib import Path

ONE_ZIP_MANIFEST = "MANIFEST.sha256"


def one_zip(executable: str | None = None) -> bool:
    """True on the Python that came inside the one-click zip: <folder>\\runtime\\python\\python.exe, with the
    release's file list next to the runtime folder."""
    exe = Path(executable or sys.executable)
    runtime = exe.parent
    return (runtime.name.lower() == "python" and runtime.parent.name.lower() == "runtime"
            and (runtime.parent.parent / ONE_ZIP_MANIFEST).is_file())


def in_docker() -> bool:
    return Path("/.dockerenv").exists()


def how_to_add(package: str, what: str, executable: str | None = None) -> str:
    """One sentence on adding ``package`` (needed for ``what``) to this install, or saying it can't be."""
    exe = executable or sys.executable
    if one_zip(exe):
        return (f"{what} needs {package}, which the one-click zip can't add: its Python only uses the packages that "
                f"came in the zip. Use the PowerShell zip (README, The PowerShell way) for {what}.")
    if in_docker():
        return (f"{what} needs {package}. In Docker, add it to the image: put EXTRA_PIP={package} in .env "
                "(several go in one line, with spaces), then run: docker compose up -d --build")
    return f"{what} needs {package}. Run: \"{exe}\" -m pip install {package}"
