#!/bin/bash
# Tactwell setup for Mac. Everything it installs stays inside this folder. What it prints is kept in install-log.txt.
cd "$(dirname "$0")" || exit 1
exec 3>&1 4>&2
exec > >(tee install-log.txt) 2>&1

# TACTWELL_NO_PROMPTS: Test Tactwell.command runs setup by itself, with no questions and no waiting.
pause() { [ -n "${TACTWELL_NO_PROMPTS:-}" ] && return 0; printf '\nPress Return to close. '; read -r _ || true; }
fail() { printf '\nSetup stopped: %s\nSend install-log.txt (in this folder) to the person who gave you Tactwell.\n' "$1"; pause; exit 1; }

# Python 3.12 to 3.14. Never plain "python3": on a Mac without developer tools that name only opens Apple's prompt.
find_python() {
  local v p
  for v in 3.14 3.13 3.12; do
    for p in "/Library/Frameworks/Python.framework/Versions/$v/bin/python$v" "/opt/homebrew/bin/python$v" \
             "/usr/local/bin/python$v" "$(command -v "python$v" 2>/dev/null)"; do
      # TACTWELL_PYTHON names the one Python to use (for the build's own tests, or an unusual install)
      [ -n "${TACTWELL_PYTHON:-}" ] && p="$TACTWELL_PYTHON"
      if [ -n "$p" ] && "$p" -c 'import venv, ensurepip' >/dev/null 2>&1; then printf '%s\n' "$p"; return 0; fi
    done
  done
  return 1
}

echo "Tactwell setup (Mac test build, experimental)"
echo "Folder: $(pwd)"
echo "macOS: $(sw_vers -productVersion 2>/dev/null)   chip: $(uname -m)"

PY="$(find_python)" || {
  echo
  echo "Tactwell needs Python 3.12, 3.13 or 3.14, and this Mac does not have one yet."
  echo "1. A web page opens now (python.org). Download the \"macOS 64-bit universal2 installer\"."
  echo "2. Open the downloaded file and click through it."
  echo "3. Double-click Install Tactwell.command again."
  echo "Installing Python needs an administrator's name and password. Without one, ask the person who gave you Tactwell for the one-line install, which brings its own Python and needs no password."
  open "https://www.python.org/downloads/macos/" 2>/dev/null || echo "Page: https://www.python.org/downloads/macos/"
  pause
  exit 2
}
echo "Python: $PY ($("$PY" -c 'import platform; print(platform.python_version())'))"

echo
echo "Making Tactwell's own Python folder (.venv) ..."
rm -f .venv/installed-ok
"$PY" -m venv --clear .venv || fail "could not make the .venv folder"

echo "Downloading the packages Tactwell needs (a few minutes) ..."
.venv/bin/python -m pip install --no-cache-dir --disable-pip-version-check --require-hashes --only-binary=:all: \
  -r requirements-mac.lock || fail "a package did not install (is the internet on?)"

if [ ! -f app/.env ]; then
  cp app/.env.example app/.env || fail "could not make the settings file"
  # A new install starts with the house off; this test build has things to try only with the pretend one on.
  printf '\n# Mac test build: the pretend house is on. Delete the next line to choose in Settings instead.\nHARDWARE_MODE=simulator\n' >> app/.env
fi
echo ok > .venv/installed-ok

# Optional free chat on this Mac, only if Ollama is already here and only with a yes.
OLLAMA="$(command -v ollama 2>/dev/null)"
[ -z "$OLLAMA" ] && [ -x /Applications/Ollama.app/Contents/Resources/ollama ] && OLLAMA=/Applications/Ollama.app/Contents/Resources/ollama
if [ -n "$OLLAMA" ] && [ -z "${TACTWELL_NO_PROMPTS:-}" ]; then
  echo
  echo "Ollama is on this Mac. Tactwell can use it for free chat that runs on this Mac."
  printf 'Download the model now (about 2 GB)? Type y and press Return, or just press Return to skip: '
  read -r answer || answer=""
  if [ "$answer" = "y" ] || [ "$answer" = "Y" ]; then
    { "$OLLAMA" pull llama3.2 && "$OLLAMA" cp llama3.2 tactwell; } || echo "The model did not download. Open the Ollama app and run setup again."
  fi
fi

echo
[ -n "${TACTWELL_NO_PROMPTS:-}" ] && { echo "Setup finished."; exit 0; }
echo "Setup finished. Starting Tactwell ..."
exec 1>&3 2>&4
exec /bin/bash "./Start Tactwell.command"
