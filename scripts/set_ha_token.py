"""The user pastes his Home Assistant token at a hidden prompt; it goes into .env with HA_URL. Nothing is printed back."""
from __future__ import annotations

import getpass
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from basil import atomic  # noqa: E402

URL = "http://homeassistant.local"  # port 80: this Green stopped answering on :8123 after its first updates
ENV = Path(__file__).resolve().parent.parent / ".env"


def looks_like_token(token: str) -> bool:
    return len(token) > 100 and token.count(".") == 2 and re.fullmatch(r"[\w.-]+", token) is not None


def put(env: Path, token: str) -> None:
    """Replace any HA_URL / HA_TOKEN lines; every other line stays as it was."""
    lines = env.read_text(encoding="utf-8").splitlines() if env.exists() else []
    lines = [x for x in lines if not re.match(r"\s*HA_(URL|TOKEN)\s*=", x)]
    atomic.write_text(env, "\n".join([*lines, f"HA_URL={URL}", f"HA_TOKEN={token}"]) + "\n")


def clipboard() -> str:
    out = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"], capture_output=True, text=True)
    return out.stdout.strip()


def clear_clipboard() -> None:
    """The token doesn't stay on the clipboard for the next paste (security review, SR23)."""
    subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value $null"], capture_output=True,
                   text=True)


def set_url(env: Path) -> None:
    """Point Basil at URL; the token and every other line stay as they were."""
    lines = env.read_text(encoding="utf-8").splitlines()
    lines = [x for x in lines if not re.match(r"\s*HA_URL\s*=", x)]
    atomic.write_text(env, "\n".join([*lines, f"HA_URL={URL}"]) + "\n")


def main() -> None:
    if "--url-only" in sys.argv:
        input(f"Press Enter to point Basil at {URL} (your token stays as it is). ")
        set_url(ENV)
        input("\nSaved. Tell Claude: address fixed. Press Enter to close.")
        return
    print("Copy your Home Assistant token, then just press Enter here.\n")
    # Ctrl+V doesn't paste into a hidden prompt in every Windows console, so Enter alone reads the clipboard
    token = getpass.getpass("Press Enter: ").strip()
    if not looks_like_token(token):
        token = clipboard()
    if looks_like_token(token):
        put(ENV, token)
        clear_clipboard()
        print("\nSaved, and the clipboard is cleared. Tell Claude: token in")
    else:
        print(f"\nThat doesn't look like a token ({len(token)} characters). Nothing changed. Run it again.")
    input("Press Enter to close.")


if __name__ == "__main__":
    main()
