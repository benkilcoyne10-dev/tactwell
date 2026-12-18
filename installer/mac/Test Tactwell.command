#!/bin/bash
# The one file to double-click: sets Tactwell up if needed, tests it, saves a report to the Desktop, then opens it.
# Safe to double-click again.
cd "$(dirname "$0")" || exit 1
HERE="$(pwd)"
REPORT="$HOME/Desktop/Tactwell test report.txt"
PAGE="https://www.python.org/downloads/macos/"

pause() { [ -n "${TACTWELL_TEST_ONLY:-}" ] && return 0; printf '\nPress Return to close. '; read -r _ || true; }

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

echo "Tactwell test. This takes a few minutes. Keep this window open."

PY="$(find_python)" || {
  # Nothing here names the Mac or its owner: version, chip and the one problem.
  { printf 'Tactwell test report (Mac)\nmacOS %s, chip %s\n\n' "$(sw_vers -productVersion 2>/dev/null)" "$(uname -m)"
    printf 'RESULT: something failed (Python found)\n\nFAIL  Python found: this Mac has no Python 3.12, 3.13 or 3.14\n'
    printf '\nPlease email this file to the person who gave you Tactwell.\n'; } > "$REPORT" 2>/dev/null
  echo
  echo "This Mac needs Python first: install the \"macOS 64-bit universal2 installer\" from the page that opens, then double-click Test Tactwell.command again."
  echo "Installing Python needs an administrator's name and password. Without one, ask the person who gave you Tactwell for the one-line install, which brings its own Python and needs no password."
  open "$PAGE" 2>/dev/null || echo "Page: $PAGE"
  pause
  exit 2
}

SETUP=ok
if [ ! -f .venv/installed-ok ] || [ ! -x .venv/bin/python ]; then
  TACTWELL_NO_PROMPTS=1 /bin/bash "./Install Tactwell.command" || SETUP="setup stopped with an error (see the last lines of setup below)"
  sleep 2  # let setup's log finish writing
fi

echo
echo "Testing ..."
WHERE="$HERE/.report-path"
rm -f "$WHERE"
"$PY" selftest.py --package "$HERE" --report "$REPORT" --where "$WHERE" --setup "$SETUP"
RESULT=$?
SAVED="$(cat "$WHERE" 2>/dev/null)"
rm -f "$WHERE"

if [ -z "$SAVED" ]; then
  NOTE="The report could not be saved. Take a screenshot of this window and email it to the person who gave you Tactwell."
else
  NOTE="Report saved: $(basename "$SAVED")$([ "$SAVED" = "$REPORT" ] && echo " (on your Desktop)" || echo " (in the Tactwell-Mac folder)"). Please email this file to the person who gave you Tactwell."
fi

if [ -n "${TACTWELL_TEST_ONLY:-}" ]; then
  echo "$NOTE"
  exit "$RESULT"
fi

if [ -f .venv/installed-ok ]; then
  # Start opens the browser, then shows the report in Finder, and keeps Tactwell running in this window.
  TACTWELL_NOTE="$NOTE" TACTWELL_REPORT="$SAVED" exec /bin/bash "./Start Tactwell.command"
fi
[ -n "$SAVED" ] && open -R "$SAVED"
echo
echo "$NOTE"
pause
exit "$RESULT"
