#!/bin/bash
# installer/mac/install.sh on a pretend Mac: fake uname, sw_vers, sysctl, df, lsof, open, and a fake download.
# Runs in Git Bash or on Linux. This is NOT a Mac: the real proof is installer/mac/ci/mac-install.yml.
#
#   bash installer/mac/tests/fake_mac_test.sh [PYTHON]
# PYTHON (any Python 3) plays Tactwell's server: a plain http.server on the install's port.
set -u
HERE="$(cd "$(dirname "$0")/../../.." && pwd)"
REAL_PY="${1:-python3}"
W="$(mktemp -d)"
PORT="${FAKE_PORT:-18779}"   # override if another program holds it
# curl on Windows reads file:///C:/..., not /tmp/...
FW="$(cygpath -m "$W" 2>/dev/null || echo "$W")"; case "$FW" in /*) ;; *) FW="/$FW" ;; esac
pass=0 fail=0
trap 'kill $(cat "$W"/home/Library/Application\ Support/Tactwell/tactwell.pid 2>/dev/null) 2>/dev/null; rm -rf "$W"' EXIT

# ---- fakes on PATH
mkdir -p "$W/bin"
REAL_CURL="$(command -v curl)"
cat > "$W/bin/uname" <<'EOF'
#!/bin/bash
case "$1" in -s) echo "${FAKE_OS:-Darwin}" ;; -m) echo "${FAKE_ARCH:-arm64}" ;; *) echo "${FAKE_OS:-Darwin}" ;; esac
EOF
cat > "$W/bin/sw_vers" <<'EOF'
#!/bin/bash
echo "${FAKE_MACOS:-26.2}"
EOF
cat > "$W/bin/sysctl" <<'EOF'
#!/bin/bash
echo "${FAKE_TRANSLATED:-0}"
EOF
cat > "$W/bin/df" <<'EOF'
#!/bin/bash
echo "Filesystem 1024-blocks Used Available Capacity Mounted"
echo "/dev/disk3 500000000 1 ${FAKE_FREE_KB:-90000000} 1% /"
EOF
cat > "$W/bin/open" <<'EOF'
#!/bin/bash
echo "$*" >> "$FAKE_OPENED"
EOF
# lsof: another program when FAKE_LSOF_CMD is set, else whoever answers on the port is the install's own server
cat > "$W/bin/lsof" <<'EOF'
#!/bin/bash
port="$(printf '%s\n' "$@" | sed -n 's/^-iTCP:\([0-9]*\)$/\1/p')"
if [ -n "${FAKE_LSOF_CMD:-}" ]; then printf 'p%s\nc%s\n' "${FAKE_LSOF_PID:-99999}" "$FAKE_LSOF_CMD"; exit 0; fi
if curl -fs -m 1 -o /dev/null "http://127.0.0.1:$port/"; then
  printf 'p%s\ncPython\n' "$(cat "$TACTWELL_HOME_DIR/tactwell.pid" 2>/dev/null)"; exit 0
fi
exit 1
EOF
# ps -p PID -o command=: the process's real command line, without the bash that runs the fake python3 script
cat > "$W/bin/ps" <<'EOF'
#!/bin/bash
[ -r "/proc/$2/cmdline" ] || exit 1
tr '\0' ' ' < "/proc/$2/cmdline" | sed -e 's/ $//' -e 's|^[^ ]*bash ||'; echo
EOF
cat > "$W/bin/curl" <<EOF
#!/bin/bash
[ -n "\${FAKE_CURL_EXIT:-}" ] && case "\$*" in *tactwell-*) exit "\$FAKE_CURL_EXIT" ;; esac
exec "$REAL_CURL" "\$@"
EOF
command -v shasum >/dev/null || printf '#!/bin/bash\nshift 2; sha256sum "$@"\n' > "$W/bin/shasum"
chmod +x "$W"/bin/*
export PATH="$W/bin:$PATH"   # the tactwell command run below needs the fake ps and lsof too

# ---- a fake release: two tarballs whose python3 serves the folder it runs in
make_release() {  # make_release VERSION
  local v="$1" a s
  s="$W/stage-$v"
  rm -rf "$s" && mkdir -p "$s/python/bin" "$s/app"
  cat > "$s/python/bin/python3" <<EOF
#!/bin/bash
[ "\$1" = "-c" ] && exit 0
# not exec: on Windows a kill of this shell must reach the native python too
"$REAL_PY" -m http.server --bind 127.0.0.1 "\$BASIL_PORT" & child=\$!
trap 'kill \$child; exit 0' TERM
wait \$child
EOF
  chmod +x "$s/python/bin/python3"
  echo "EXAMPLE=1" > "$s/app/.env.example"
  echo "$v" > "$s/app/version.txt"
  mkdir -p "$W/rel-$v"
  for a in arm64 x86_64; do
    tar -czf "$W/rel-$v/tactwell-$v-macos-$a.tar.gz" -C "$s" python app
    shasum -a 256 "$W/rel-$v/tactwell-$v-macos-$a.tar.gz" | awk '{print $1}' > "$W/rel-$v/$a.sha256"
    echo "13.0" > "$W/rel-$v/$a.min-macos"
    echo 1 > "$W/rel-$v/$a.mb"
  done
  REPO=example/tactwell bash "$HERE/scripts/build_mac_bundle.sh" render "$v" "$W/rel-$v" > "$W/install-$v.sh"
}
make_release 0.2.0
make_release 0.2.1

export HOME="$W/home" FAKE_OPENED="$W/opened" TACTWELL_TEST=1 TACTWELL_PORT=$PORT
export TACTWELL_HOME_DIR="$HOME/Library/Application Support/Tactwell"
mkdir -p "$HOME"
R="$TACTWELL_HOME_DIR"

# run NAME EXPECT_EXIT EXPECT_TEXT [VAR=VALUE ...] : installs 0.2.0 through a pipe, as curl | bash does
run() {
  local name="$1" want="$2" text="$3" out code
  shift 3
  out="$(cat "$W/install-${VER:-0.2.0}.sh" | env PATH="$W/bin:$PATH" \
         TACTWELL_DOWNLOAD_BASE="file://$FW/rel-${VER:-0.2.0}" "$@" bash ${ARGS:-} 2>&1)"
  code=$?
  if [ "$code" = "$want" ] && printf '%s' "$out" | grep -qF -- "$text"; then
    pass=$((pass + 1)); echo "ok   $name"
  else
    fail=$((fail + 1)); echo "FAIL $name (exit $code, wanted $want and \"$text\")"; printf '%s\n' "$out" | sed 's/^/     /'
  fi
}
check() {  # check NAME COMMAND...
  local name="$1"; shift
  if "$@"; then pass=$((pass + 1)); echo "ok   $name"; else fail=$((fail + 1)); echo "FAIL $name"; fi
}

# ---- scripts/build_mac_bundle.sh bundle runs to its exit (its EXIT trap once failed on an unset name)
# The pinned Python is faked: curl hands over a small tarball and shasum vouches for it. Nothing is downloaded.
mkdir -p "$W/bbin" "$W/btmp" "$W/pbs/python/bin" "$W/pbs/python/lib/python3.14/site-packages/x-1.dist-info" \
         "$W/bapp/hud/dist" "$W/bout"
printf '#!/bin/bash\nexit 0\n' > "$W/pbs/python/bin/python3"   # pip install: nothing to do
chmod +x "$W/pbs/python/bin/python3"
echo "Tag: cp314-cp314-macosx_14_0_arm64" > "$W/pbs/python/lib/python3.14/site-packages/x-1.dist-info/WHEEL"
tar -czf "$W/pbs.tar.gz" -C "$W/pbs" python
echo "<html></html>" > "$W/bapp/hud/dist/index.html"
: > "$W/bapp/lock.txt"
PIN="$(sed -n 's/^PBS_ARM64_SHA="\(.*\)"$/\1/p' "$HERE/scripts/build_mac_bundle.sh")"
cat > "$W/bbin/curl" <<EOF
#!/bin/bash
while [ \$# -gt 0 ]; do [ "\$1" = -o ] && out="\$2"; shift; done
cp "$W/pbs.tar.gz" "\$out"
EOF
cat > "$W/bbin/shasum" <<EOF
#!/bin/bash
f="\${!#}"
case "\$f" in *python.tar.gz) echo "$PIN  \$f" ;; *) sha256sum "\$f" 2>/dev/null || /usr/bin/shasum -a 256 "\$f" ;; esac
EOF
chmod +x "$W"/bbin/*
out="$(env PATH="$W/bbin:$PATH" TMPDIR="$W/btmp" FAKE_ARCH=arm64 \
       bash "$HERE/scripts/build_mac_bundle.sh" bundle "$W/bapp" "$W/bapp/lock.txt" 9.9.9 "$W/bout" 2>&1)"
code=$?
check "bundle exits 0" bash -c "[ $code = 0 ] || { printf '%s\n' \"\$1\"; false; }" _ "$out"
check "bundle wrote the tarball and its hash" test -s "$W/bout/tactwell-9.9.9-macos-arm64.tar.gz" -a -s "$W/bout/arm64.sha256"
check "bundle took the newest macOS a wheel needs" grep -qx 14.0 "$W/bout/arm64.min-macos"
check "bundle cleaned up its stage" bash -c "[ -z \"\$(ls -A '$W/btmp')\" ]"

# ---- every failure names its cause, and leaves nothing behind
run "not a Mac"            1 "this installer is for a Mac" FAKE_OS=Linux
run "unknown chip"         1 "chip (ppc) is not supported" FAKE_ARCH=ppc
run "macOS too old"        1 "has macOS 12.7, and Tactwell needs macOS 13.0 or newer" FAKE_MACOS=12.7
run "no disk space"        1 "not enough free disk space" FAKE_FREE_KB=40000
run "no network"           1 "no internet connection" FAKE_CURL_EXIT=6
run "network timeout"      1 "could not reach github.com" FAKE_CURL_EXIT=28
run "HTTPS intercepted"    1 "secure connection to github.com failed" FAKE_CURL_EXIT=60
run "release file missing" 1 "download is missing from GitHub" FAKE_CURL_EXIT=22
run "port in use"          1 "port $PORT is already used by another program (zoom.us)" FAKE_LSOF_CMD=zoom.us
run "not our download"     1 "only Tactwell's own GitHub release" TACTWELL_DOWNLOAD_BASE=https://example.com/x
run "file:// outside tests" 1 "for tests only" TACTWELL_TEST=
check "failures left no program files" test ! -e "$R/python" -a ! -e "$R/app"
sed 's/^SHA_ARM64=.*/SHA_ARM64="0000"/' "$W/install-0.2.0.sh" > "$W/install-bad.sh"
VER=bad run "damaged download" 1 "download is damaged or not the real Tactwell file" TACTWELL_DOWNLOAD_BASE="file://$FW/rel-0.2.0"
sed 's/^SHA_X86_64=.*/SHA_X86_64=""/' "$W/install-0.2.0.sh" > "$W/install-nointel.sh"
VER=nointel run "Intel not built" 1 "no build for Intel Macs yet" FAKE_ARCH=x86_64 TACTWELL_DOWNLOAD_BASE="file://$FW/rel-0.2.0"
half=$(( $(wc -c < "$W/install-0.2.0.sh") / 2 ))
cut="$(head -c "$half" "$W/install-0.2.0.sh" | env PATH="$W/bin:$PATH" TACTWELL_HOME_DIR="$W/cut" bash 2>&1)"
# bash may print "unexpected end of file"; nothing else may happen
check "a download cut in half runs nothing" bash -c "[ ! -e '$W/cut' ] && ! printf '%s' \"\$1\" | grep -q Installing" _ "$cut"

out="$(env PATH="$W/bin:$PATH" bash "$HERE/installer/mac/install.sh" 2>&1)"
check "the unbuilt template refuses" bash -c "printf '%s' \"\$1\" | grep -q 'not made for a release'" _ "$out"

# ---- installs, opens, survives a second run, an update and an uninstall
run "install opens the browser" 0 "Tactwell is running at http://127.0.0.1:$PORT"
check "browser was opened at the app" grep -qx "http://127.0.0.1:$PORT" "$FAKE_OPENED"
check "server answers" curl -fs -o /dev/null "http://127.0.0.1:$PORT/"
check "launcher app made locally" test -x "$HOME/Applications/Tactwell.app/Contents/MacOS/Tactwell"
check "the launcher says why it wants the microphone" grep -q NSMicrophoneUsageDescription "$HOME/Applications/Tactwell.app/Contents/Info.plist"
AGENT="$HOME/Library/LaunchAgents/app.tactwell.login.plist"
check "nothing starts at sign-in unless asked" test ! -e "$AGENT" -a "$("$R/tactwell" login)" = off
"$R/tactwell" login on >/dev/null
check "login on writes the login item" bash -c "grep -q '/tactwell</string><string>start' '$AGENT' && [ \"\$('$R/tactwell' login)\" = on ]"
"$R/tactwell" login off >/dev/null
check "login off takes it away" test ! -e "$AGENT"
"$R/tactwell" login on >/dev/null
check "launcher has a plist" grep -q "<string>Tactwell</string>" "$HOME/Applications/Tactwell.app/Contents/Info.plist"
check "settings come from the example" grep -qx "EXAMPLE=1" "$R/settings.env"
run "second run is safe" 0 "already installed"
echo "MINE=1" >> "$R/settings.env"; echo kept > "$R/data/note.txt"
"$R/tactwell" stop >/dev/null
check "stop stops it" bash -c "! curl -fs -m 1 -o /dev/null http://127.0.0.1:$PORT/"
out="$(env PATH="$W/bin:$PATH" TACTWELL_NO_OPEN=1 "$HOME/Applications/Tactwell.app/Contents/MacOS/Tactwell")"
check "launcher app starts it again" bash -c "curl -fs -o /dev/null http://127.0.0.1:$PORT/ && [ \"$out\" = 'Tactwell is running at http://127.0.0.1:$PORT' ]"
# a pid file left from before a restart, its number now another program's: never ours to end
"$R/tactwell" stop >/dev/null
sleep 300 & other=$!
echo "$other" > "$R/tactwell.pid"
out="$(env PATH="$W/bin:$PATH" "$R/tactwell" stop)"
check "stop leaves another program with our old pid alone" bash -c "kill -0 $other && [ \"$out\" = 'Tactwell was not running.' ]"
echo "$other" > "$R/tactwell.pid"
run "another program with our old pid on the port is not ours" 1 "already used by another program (sleep)" FAKE_LSOF_CMD=sleep FAKE_LSOF_PID=$other
kill $other
out="$(env PATH="$W/bin:$PATH" TACTWELL_NO_OPEN=1 "$R/tactwell" start)"
check "start works after a stale pid" bash -c "curl -fs -o /dev/null http://127.0.0.1:$PORT/ && [ \"$out\" = 'Tactwell is running at http://127.0.0.1:$PORT' ]"
VER=0.2.1 run "update to 0.2.1" 0 "Installing Tactwell 0.2.1"
check "update replaced the app" grep -qx 0.2.1 "$R/app/version.txt"
check "update kept settings" grep -qx "MINE=1" "$R/settings.env"
check "update kept data" test -f "$R/data/note.txt"
FAKE_ARCH=x86_64 FAKE_TRANSLATED=1 VER=0.2.1 run "Rosetta Terminal gets the Apple silicon build" 0 "(arm64)"
ARGS="-s -- --uninstall" run "uninstall keeps data" 0 "settings and data are kept"
check "uninstall removed the login item" test ! -e "$AGENT"
check "uninstall removed the program and the app" test ! -e "$R/python" -a ! -e "$HOME/Applications/Tactwell.app"
check "uninstall stopped the server" bash -c "! curl -fs -m 1 -o /dev/null http://127.0.0.1:$PORT/"
check "uninstall kept settings and data" test -f "$R/settings.env" -a -f "$R/data/note.txt"
ARGS="-s -- --uninstall --delete-data" run "uninstall with --delete-data" 0 "with its settings and data"
check "nothing left" test ! -e "$R"

echo "$pass passed, $fail failed (pretend Mac, not a real one)"
[ "$fail" = 0 ]
