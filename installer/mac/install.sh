#!/bin/bash
# Tactwell for Mac: install, start, uninstall.
#
#   curl -fsSL https://github.com/OWNER/tactwell/releases/download/TAG/install.sh | bash
#   curl -fsSL https://github.com/OWNER/tactwell/releases/download/TAG/install.sh | bash -s -- --uninstall
#
# What it does, in order:
#   1. Checks this Mac: macOS version, chip, free space, the port.
#   2. Downloads one file from Tactwell's own GitHub release over HTTPS and checks its SHA-256 against the value
#      written into this script when the release was built.
#   3. Unpacks it into ~/Library/Application Support/Tactwell. Tactwell brings its own Python; nothing goes
#      anywhere else and nothing needs your password (no sudo).
#   4. Makes ~/Applications/Tactwell.app on this Mac, so next time you can start it from Launchpad or the Dock.
#   5. Starts Tactwell and opens it in your browser.
# Running it again is safe: it repairs or updates the install and keeps your settings and data.
# It never changes your Mac's security settings and never removes the quarantine mark from anything.
#
# Everything is inside main(), called on the last line, so a download cut off halfway runs nothing.
set -u

# Written by scripts/build_mac_bundle.sh render when the release is built.
REPO="@REPO@"
VERSION="@VERSION@"
TAG="@TAG@"     # the release these files are attached to; a beta's tag is not "v" plus the version
SHA_ARM64="@SHA_ARM64@"
SHA_X86_64="@SHA_X86_64@"
MIN_MACOS_ARM64="@MIN_MACOS_ARM64@"
MIN_MACOS_X86_64="@MIN_MACOS_X86_64@"
NEED_MB="@NEED_MB@"

RELEASES="https://github.com/$REPO/releases/download"
# The tag, not GitHub's "latest" address: that one skips a release marked as a pre-release.
INSTALL_URL="$RELEASES/$TAG/install.sh"
ROOT="${TACTWELL_HOME_DIR:-$HOME/Library/Application Support/Tactwell}"
APP="${TACTWELL_APP_DIR:-$HOME/Applications}/Tactwell.app"
PORT="${TACTWELL_PORT:-8765}"

say() { printf '%s\n' "$*"; }
# Every stop names its cause in one sentence and leaves the Mac as it was.
die() { printf '\nTactwell was not installed: %s\n' "$*" >&2; exit 1; }

version_ge() {  # version_ge 14.2 13.0 -> true
  local a1 a2 b1 b2
  IFS=. read -r a1 a2 _ <<EOF
$1
EOF
  IFS=. read -r b1 b2 _ <<EOF
$2
EOF
  a1=${a1:-0} a2=${a2:-0} b1=${b1:-0} b2=${b2:-0}
  [ "$a1" -gt "$b1" ] || { [ "$a1" -eq "$b1" ] && [ "$a2" -ge "$b2" ]; }
}

check_mac() {
  [ "$(uname -s)" = "Darwin" ] || die "this installer is for a Mac, and this computer is $(uname -s)."
  ARCH="$(uname -m)"
  # Terminal running under Rosetta reports x86_64 on Apple silicon; the native build is the right one.
  [ "$ARCH" = "x86_64" ] && [ "$(sysctl -n sysctl.proc_translated 2>/dev/null)" = "1" ] && ARCH=arm64
  case "$ARCH" in
    arm64) SHA="$SHA_ARM64"; MIN="$MIN_MACOS_ARM64" ;;
    x86_64) SHA="$SHA_X86_64"; MIN="$MIN_MACOS_X86_64" ;;
    *) die "this Mac's chip ($ARCH) is not supported. Tactwell runs on Apple silicon and Intel Macs." ;;
  esac
  case "$SHA" in
    ''|@*) [ "$ARCH" = arm64 ] && die "this release has no build for Apple silicon Macs yet."
           die "this release has no build for Intel Macs yet. It runs on Apple silicon Macs (M1 and later)." ;;
  esac
  # SYSTEM_VERSION_COMPAT=1 in the shell makes macOS 11 and later say 10.16; ask for the real version
  MACOS="$(SYSTEM_VERSION_COMPAT=0 sw_vers -productVersion 2>/dev/null)"
  [ -n "$MACOS" ] || die "could not read the macOS version (sw_vers did not answer)."
  version_ge "$MACOS" "$MIN" || die "this Mac has macOS $MACOS, and Tactwell needs macOS $MIN or newer. Software Update in System Settings can update it."
}

check_space() {
  local parent free_kb
  parent="$ROOT"
  while [ ! -d "$parent" ]; do parent="$(dirname "$parent")"; done
  free_kb="$(df -Pk "$parent" 2>/dev/null | awk 'NR==2 {print $4}')"
  case "$free_kb" in ''|*[!0-9]*) return 0 ;; esac  # unknown: let the unpack find out
  [ "$((free_kb / 1024))" -ge "$NEED_MB" ] ||
    die "not enough free disk space. Tactwell needs about $NEED_MB MB and this Mac has $((free_kb / 1024)) MB free."
}

# Who holds the port: our own Tactwell (fine), another program (stop), or nobody.
port_owner() { lsof -nP -iTCP:"$PORT" -sTCP:LISTEN -Fc 2>/dev/null | sed -n 's/^c//p' | head -n 1; }
port_pid() { lsof -nP -iTCP:"$PORT" -sTCP:LISTEN -Fp 2>/dev/null | sed -n 's/^p//p' | head -n 1; }
# A pid file can outlive its process, and macOS reuses pids: the process must also be a Tactwell server. Only the
# end of the command is compared: ps may write a folder name with an accent in an escaped form.
ours() { case "$(ps -p "${1:-0}" -o command= 2>/dev/null)" in *"/python/bin/python3 -m basil serve"*) return 0 ;; esac; return 1; }
ours_running() {
  local pid; pid="$(port_pid)"
  [ -n "$pid" ] && [ "$pid" = "$(cat "$ROOT/tactwell.pid" 2>/dev/null)" ] && ours "$pid"
}

# lsof without sudo lists only this account's programs; a connection attempt also finds other accounts' and the
# system's. curl's 7 is "nobody answered": the port is free.
port_taken() { curl --noproxy '*' -s -m 2 -o /dev/null "http://127.0.0.1:$PORT/"; [ $? != 7 ]; }

check_port() {
  local who
  who="$(port_owner)"
  if [ -z "$who" ]; then
    port_taken || return 0
    die "port $PORT is already used by a program this Mac account cannot see (Tactwell in another account on this Mac, perhaps). Quit it, or install on another port: curl -fsSL $INSTALL_URL | TACTWELL_PORT=8766 bash"
  fi
  ours_running && return 0
  die "port $PORT is already used by another program ($who). Quit it, or install on another port: curl -fsSL $INSTALL_URL | TACTWELL_PORT=8766 bash"
}

# The SHA-256 of a file: shasum (a Perl script) first, then openssl. Nothing printed means neither ran.
sha256_of() {
  local sum
  sum="$(shasum -a 256 "$1" 2>/dev/null | awk '{print $1}')"
  [ -n "$sum" ] || sum="$(openssl dgst -sha256 -r "$1" 2>/dev/null | awk '{print $1}')"
  printf '%s\n' "$sum"
}

download() {  # download URL FILE
  local url="$1" out="$2" code
  case "$url" in
    "$RELEASES"/*) ;;
    file://*) [ -n "${TACTWELL_TEST:-}" ] || die "a local download address is for tests only." ;;
    *) die "refusing to download from $url: only Tactwell's own GitHub release is used." ;;
  esac
  # --speed-limit/--speed-time: a connection that stops sending mid-download ends after 30 s instead of hanging
  curl -fL --proto '=https,file' --tlsv1.2 --retry 2 --connect-timeout 15 --speed-limit 1024 --speed-time 30 \
    -o "$out" "$url" 2>/dev/null
  code=$?
  case $code in
    0) return 0 ;;
    6) die "no internet connection (could not find github.com). Connect to the internet and run the same line again." ;;
    7|28) die "could not reach github.com, or the download stalled (no network, or it timed out). Check the internet connection and run the same line again." ;;
    18|56|92) die "the internet connection dropped during the download. Run the same line again; it starts the download over." ;;
    22) die "the Tactwell $VERSION download is missing from GitHub ($url). Try again later." ;;
    23) die "could not save the download (is the disk full?)." ;;
    35|51|58|60|77) die "the secure connection to github.com failed. Check the Mac's date and time, or a network filter that inspects HTTPS." ;;
    *) die "the download stopped (curl error $code). Run the same line again." ;;
  esac
}

install() {
  check_mac
  check_space
  check_port
  say "Installing Tactwell $VERSION for macOS $MACOS ($ARCH) into $ROOT"
  mkdir -p "$ROOT" || die "could not make $ROOT."
  mkdir "$ROOT/.lock" 2>/dev/null || die "another Tactwell install is running. Wait for it, or delete $ROOT/.lock if none is."
  trap 'rm -rf "$ROOT/.lock" "$ROOT/.new"' EXIT

  if [ "$(cat "$ROOT/VERSION" 2>/dev/null)" = "$VERSION $ARCH" ] && "$ROOT/python/bin/python3" -c '' 2>/dev/null; then
    say "Tactwell $VERSION is already installed; checking the launcher and starting it."
  else
    local file="tactwell-$VERSION-macos-$ARCH.tar.gz" got
    rm -rf "$ROOT/.new" && mkdir "$ROOT/.new" || die "could not write in $ROOT."
    say "Downloading $file ..."
    download "${TACTWELL_DOWNLOAD_BASE:-$RELEASES/$TAG}/$file" "$ROOT/.new/$file"
    got="$(sha256_of "$ROOT/.new/$file")"
    [ -n "$got" ] || die "could not check the download: neither shasum nor openssl ran on this Mac. Nothing was changed."
    [ "$got" = "$SHA" ] || die "the download is damaged or not the real Tactwell file (SHA-256 $got, expected $SHA). Nothing was changed."
    tar -xzf "$ROOT/.new/$file" -C "$ROOT/.new" 2>/dev/null ||
      die "could not unpack the download (is the disk full?)."
    [ -x "$ROOT/.new/python/bin/python3" ] && [ -d "$ROOT/.new/app" ] || die "the download has the wrong contents."
    # Swap in the new program; settings.env, data and logs stay where they are. An older Tactwell still running
    # would be using the files about to go.
    [ -x "$ROOT/tactwell" ] && "$ROOT/tactwell" stop >/dev/null 2>&1
    rm -rf "$ROOT/python" "$ROOT/app" &&
      mv "$ROOT/.new/python" "$ROOT/.new/app" "$ROOT/" || die "could not replace the old program files in $ROOT."
    printf '%s %s\n' "$VERSION" "$ARCH" > "$ROOT/VERSION"
  fi

  mkdir -p "$ROOT/data" "$ROOT/logs"
  [ -f "$ROOT/settings.env" ] || cp "$ROOT/app/.env.example" "$ROOT/settings.env" 2>/dev/null || : > "$ROOT/settings.env"
  ln -sf "$ROOT/settings.env" "$ROOT/app/.env"
  printf '%s\n' "$PORT" > "$ROOT/port"
  make_tools
  make_app
  "$ROOT/tactwell" start || exit 1
  say "Next time, open Tactwell from Launchpad. To start it when you sign in: \"$ROOT/tactwell\" login on"
}

# The start and stop command, written here on this Mac.
make_tools() {
  cat > "$ROOT/tactwell" <<'TOOL'
#!/bin/bash
# Tactwell's start, stop and status (made by the installer). Logs: logs/tactwell.log beside this file.
ROOT="$(cd "$(dirname "$0")" && pwd)"
PORT="$(cat "$ROOT/port" 2>/dev/null || echo 8765)"
URL="http://127.0.0.1:$PORT"
AGENT="$HOME/Library/LaunchAgents/app.tactwell.login.plist"
# ours: the pid is still a Tactwell server (after a restart the number can belong to another program). Only the end
# of the command is compared: ps may write a folder name with an accent in an escaped form.
ours() { case "$(ps -p "${1:-0}" -o command= 2>/dev/null)" in *"/python/bin/python3 -m basil serve"*) return 0 ;; esac; return 1; }
# up: our own server (the pid we started) answers on the port
# --noproxy: a proxy set in the shell (http_proxy, ALL_PROXY) must not get this Mac's own address
up() { ours "$(cat "$ROOT/tactwell.pid" 2>/dev/null)" && curl --noproxy '*' -fs -m 2 -o /dev/null "$URL/"; }
case "${1:-start}" in
  start)
    if up; then [ -n "${TACTWELL_NO_OPEN:-}" ] || open "$URL"; echo "Tactwell is running at $URL"; exit 0; fi
    who="$(lsof -nP -iTCP:"$PORT" -sTCP:LISTEN -Fc 2>/dev/null | sed -n 's/^c//p' | head -n 1)"
    [ -z "$who" ] || { echo "Tactwell cannot start: port $PORT is used by another program ($who). Quit it and start Tactwell again." >&2; exit 1; }
    # lsof sees only this account's programs; curl's 7 means nobody at all answers on the port
    curl --noproxy '*' -s -m 2 -o /dev/null "$URL/"
    [ $? = 7 ] || { echo "Tactwell cannot start: port $PORT is used by a program this Mac account cannot see (Tactwell in another account on this Mac, perhaps). Quit it and start Tactwell again." >&2; exit 1; }
    cd "$ROOT/app" || exit 1
    [ -f "$ROOT/logs/tactwell.log" ] && mv -f "$ROOT/logs/tactwell.log" "$ROOT/logs/tactwell.previous.log"
    BASIL_DATA_DIR="$ROOT/data" BASIL_PORT="$PORT" BASIL_HOST=127.0.0.1 PYTHONNOUSERSITE=1 PYTHONUNBUFFERED=1 \
      nohup "$ROOT/python/bin/python3" -m basil serve > "$ROOT/logs/tactwell.log" 2>&1 &
    echo $! > "$ROOT/tactwell.pid"
    i=0
    while [ $i -lt 90 ]; do
      if up; then [ -n "${TACTWELL_NO_OPEN:-}" ] || open "$URL"; echo "Tactwell is running at $URL"; exit 0; fi
      kill -0 "$(cat "$ROOT/tactwell.pid")" 2>/dev/null || break
      i=$((i + 1)); sleep 1
    done
    echo "Tactwell did not start. The last lines of $ROOT/logs/tactwell.log:" >&2
    tail -n 15 "$ROOT/logs/tactwell.log" >&2
    exit 1 ;;
  stop)
    pid="$(cat "$ROOT/tactwell.pid" 2>/dev/null)"
    if ours "$pid" && kill "$pid" 2>/dev/null; then echo "Tactwell stopped."; else echo "Tactwell was not running."; fi
    rm -f "$ROOT/tactwell.pid" ;;
  status) if up; then echo "running at $URL"; else echo "not running"; exit 1; fi ;;
  login)
    # one small file macOS reads when you sign in; it shows up in System Settings, General, Login Items too
    case "${2:-}" in
      on)
        mkdir -p "$(dirname "$AGENT")" || exit 1
        # & and < mean something in this file, and a home folder's name may hold them
        tool="$(printf '%s' "$ROOT/tactwell" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g')"
        cat > "$AGENT" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>app.tactwell.login</string>
  <key>ProgramArguments</key><array><string>/bin/bash</string><string>$tool</string><string>start</string></array>
  <key>EnvironmentVariables</key><dict><key>TACTWELL_NO_OPEN</key><string>1</string></dict>
  <key>RunAtLoad</key><true/>
  <key>AbandonProcessGroup</key><true/>
</dict></plist>
PLIST
        echo "Tactwell will start when you sign in to this Mac." ;;
      off) rm -f "$AGENT"; echo "Tactwell will not start by itself." ;;
      "") if [ -f "$AGENT" ]; then echo "on"; else echo "off"; fi ;;
      *) echo "usage: $0 login on|off" >&2; exit 2 ;;
    esac ;;
  *) echo "usage: $0 start|stop|status|login on|login off" >&2; exit 2 ;;
esac
TOOL
  chmod 755 "$ROOT/tactwell"
}

# A small app made on this Mac. It is not a download, so macOS has no quarantine mark on it and opens it like
# anything else you made yourself. It only runs the tactwell command above.
make_app() {
  mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources" || { say "Could not make $APP; start Tactwell with: \"$ROOT/tactwell\" start"; return 0; }
  # the icon, made from the dashboard's own picture by a tool every Mac has; without it the app has a plain one
  sips -s format icns "$ROOT/app/hud/dist/icon-512.png" --out "$APP/Contents/Resources/Tactwell.icns" >/dev/null 2>&1
  cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Tactwell</string>
  <key>CFBundleIdentifier</key><string>app.tactwell.launcher</string>
  <key>CFBundleExecutable</key><string>Tactwell</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleIconFile</key><string>Tactwell</string>
  <key>NSMicrophoneUsageDescription</key><string>Tactwell listens when you talk to it. Your voice is turned into words on this Mac.</string>
  <key>LSUIElement</key><true/>
</dict></plist>
PLIST
  # Opened from Finder the app has no window, so when Tactwell can't start, an alert gives the first line of why.
  {
    printf '#!/bin/bash\nTOOL="%s/tactwell"\n' "$ROOT"
    cat <<'LAUNCHER'
why="$("$TOOL" start 2>&1)"
code=$?
printf '%s\n' "$why"
[ "$code" = 0 ] && exit 0
osascript -e 'on run argv' -e 'display alert (item 1 of argv) message (item 2 of argv) as critical' -e 'end run' \
  "Tactwell did not start" "$(printf '%s\n' "$why" | head -n 1)" >/dev/null 2>&1
exit 1
LAUNCHER
  } > "$APP/Contents/MacOS/Tactwell"
  chmod 755 "$APP/Contents/MacOS/Tactwell"
}

uninstall() {
  local keep=1
  [ "${1:-}" = "--delete-data" ] && keep=0
  [ -x "$ROOT/tactwell" ] && "$ROOT/tactwell" stop >/dev/null 2>&1
  rm -f "$HOME/Library/LaunchAgents/app.tactwell.login.plist"
  rm -rf "$APP" "$ROOT/python" "$ROOT/app" "$ROOT/tactwell" "$ROOT/tactwell.pid" "$ROOT/port" "$ROOT/VERSION" \
    "$ROOT/.new" "$ROOT/.lock" "$ROOT/logs"
  if [ "$keep" = 0 ]; then
    rm -rf "$ROOT/data" "$ROOT/settings.env"
    rmdir "$ROOT" 2>/dev/null
    say "Tactwell is uninstalled, with its settings and data."
  else
    say "Tactwell is uninstalled. Your settings and data are kept in $ROOT."
    say "To delete those too, run the same line with: --uninstall --delete-data"
  fi
}

main() {
  case "$REPO$VERSION$TAG" in *@*) die "this copy of install.sh was not made for a release (use the one attached to a GitHub release)." ;; esac
  case "${1:-}" in
    --uninstall) shift; uninstall "$@" ;;
    ""|--install) install ;;
    *) die "unknown option $1 (use --uninstall, or nothing to install)." ;;
  esac
}

main "$@"
