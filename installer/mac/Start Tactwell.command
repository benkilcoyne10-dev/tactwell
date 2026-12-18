#!/bin/bash
# Starts Tactwell and opens it in your browser. Close this window to stop it. What it prints is kept in tactwell-log.txt.
cd "$(dirname "$0")" || exit 1
HERE="$(pwd)"
URL="http://127.0.0.1:8765"
PY="$HERE/.venv/bin/python"
# curl --noproxy below: a proxy set in the shell (http_proxy, ALL_PROXY) must not get this Mac's own address

pause() { printf '\nPress Return to close. '; read -r _ || true; }
# only Tactwell's own answer counts: another program on this port never gets the browser
is_tactwell() { curl --noproxy '*' -fs -m 3 "$URL/api/ping" 2>/dev/null | grep -q '"hardware"'; }

if [ ! -f .venv/installed-ok ]; then
  echo "Tactwell is not set up yet. Double-click Install Tactwell.command first."
  pause
  exit 1
fi
if curl --noproxy '*' -s -m 3 -o /dev/null "$URL/"; then
  if ! is_tactwell; then
    echo "Another program is using $URL, which Tactwell needs. Close it and try again."
    pause
    exit 1
  fi
  echo "Tactwell is already running at $URL. Opening it."
  open "$URL"
  # from Test Tactwell.command: show its report too
  [ -n "${TACTWELL_REPORT:-}" ] && { sleep 2; open -R "$TACTWELL_REPORT"; }
  [ -n "${TACTWELL_NOTE:-}" ] && { echo "$TACTWELL_NOTE"; pause; }
  exit 0
fi

[ -f tactwell-log.txt ] && mv -f tactwell-log.txt tactwell-log.previous.txt
export PYTHONNOUSERSITE=1 PYTHONUNBUFFERED=1
# python.org's Python has no certificate list of its own until told; use the one that came with the packages.
CERTS="$("$PY" -c 'import certifi; print(certifi.where())' 2>/dev/null)"
[ -n "$CERTS" ] && export SSL_CERT_FILE="$CERTS"
cd app || exit 1

( i=0; while [ $i -lt 90 ]; do if is_tactwell; then open "$URL"; break; fi; i=$((i+1)); sleep 1; done
  [ -n "${TACTWELL_REPORT:-}" ] && { sleep 2; open -R "$TACTWELL_REPORT"; } ) &
WAITER=$!

echo "Starting Tactwell. Your browser opens at $URL in a few seconds."
echo "Keep this window open. Close it to stop Tactwell."
[ -n "${TACTWELL_NOTE:-}" ] && printf '\n%s\n\n' "$TACTWELL_NOTE"
{
  echo "macOS $(sw_vers -productVersion 2>/dev/null), $(uname -m)"
  "$PY" -m basil doctor || echo "The health check reported a problem; starting anyway."
  "$PY" -m basil serve --host 127.0.0.1 --port 8765
  echo "Tactwell stopped (code $?)."
} 2>&1 | tee -i "$HERE/tactwell-log.txt"

kill "$WAITER" 2>/dev/null
pause
