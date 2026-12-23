#!/bin/bash
# Build Tactwell's Mac download, on a Mac (a GitHub macOS runner). Two steps:
#
#   scripts/build_mac_bundle.sh bundle EXPORT LOCK VERSION OUTDIR
#       One tarball for this Mac's chip: tactwell-VERSION-macos-ARCH.tar.gz holding python/ (a standalone CPython
#       with Tactwell's packages installed from LOCK, hash-checked, wheels only) and app/ (EXPORT, with a built
#       hud/dist). Also writes ARCH.sha256 and ARCH.min-macos (the newest macOS any part needs) into OUTDIR.
#   [REPO=owner/name] [TAG=v0.2.3-beta.1] scripts/build_mac_bundle.sh render VERSION OUTDIR > install.sh
#       installer/mac/install.sh with the version, the SHA-256 of each tarball in OUTDIR, the minimum macOS and the
#       space it needs written in. A chip with no tarball is left blank, and install.sh says it isn't supported.
#
# The user's Mac downloads only the tarball, from our release. This script downloads at build time: the pinned
# Python below (checked against its SHA-256) and the wheels named in LOCK (checked by pip --require-hashes).
set -euo pipefail

# python-build-standalone 20261215, CPython 3.14.11, install_only_stripped. Hashes from the release's asset digests.
PBS="https://github.com/astral-sh/python-build-standalone/releases/download/20261215"
PBS_ARM64="cpython-3.14.11+20261215-aarch64-apple-darwin-install_only_stripped.tar.gz"
PBS_ARM64_SHA="31560ea435133f1f81691492e56a84471e618ce242a835eb87e24c79c57c993c"
PBS_X86_64="cpython-3.14.11+20261215-x86_64-apple-darwin-install_only_stripped.tar.gz"
PBS_X86_64_SHA="9e108fdb39f20ebcd1e618c3ece8d34e9b98731429e5f81729c867e94604b191"
# Lowest macOS python-build-standalone builds for (cpython-unix/targets.yml: -mmacosx-version-min).
PBS_MIN_ARM64="11.0"
PBS_MIN_X86_64="10.15"

HERE="$(cd "$(dirname "$0")/.." && pwd)"

newest() {  # the larger of two macOS versions
  printf '%s\n%s\n' "$1" "$2" | sort -t. -k1,1n -k2,2n | tail -n 1
}

bundle() {
  local app="$1" lock="$2" version="$3" out="$4" arch py py_sha min tarball tag
  # stage stays global: the EXIT trap reads it after this function has returned
  arch="$(uname -m)"
  case "$arch" in
    arm64) py="$PBS_ARM64"; py_sha="$PBS_ARM64_SHA"; min="$PBS_MIN_ARM64" ;;
    x86_64) py="$PBS_X86_64"; py_sha="$PBS_X86_64_SHA"; min="$PBS_MIN_X86_64" ;;
    *) echo "no Mac build for $arch" >&2; exit 1 ;;
  esac
  [ -f "$app/hud/dist/index.html" ] || { echo "$app/hud/dist is not built" >&2; exit 1; }
  mkdir -p "$out"
  stage="$(mktemp -d)"
  trap 'rm -rf "$stage"' EXIT

  curl -fsSL --proto '=https' -o "$stage/python.tar.gz" "$PBS/$py"
  [ "$(shasum -a 256 "$stage/python.tar.gz" | awk '{print $1}')" = "$py_sha" ] || { echo "Python download hash mismatch" >&2; exit 1; }
  tar -xzf "$stage/python.tar.gz" -C "$stage"   # makes $stage/python
  rm "$stage/python.tar.gz"
  "$stage/python/bin/python3" -m pip install --no-cache-dir --disable-pip-version-check --no-warn-script-location \
    --require-hashes --only-binary=:all: -r "$lock"

  # The newest macOS any installed wheel asks for (its macosx_X_Y tag) sets the minimum, with Python's own.
  for tag in $(cat "$stage"/python/lib/python3*/site-packages/*.dist-info/WHEEL 2>/dev/null |
               sed -n 's/^Tag: .*-macosx_\([0-9]*\)_\([0-9]*\)_.*/\1.\2/p' | sort -u); do
    min="$(newest "$min" "$tag")"
  done

  mkdir "$stage/app"
  (cd "$app" && tar --exclude .git --exclude .github --exclude node_modules --exclude .venv -cf - .) | tar -xf - -C "$stage/app"
  tarball="$out/tactwell-$version-macos-$arch.tar.gz"
  tar -czf "$tarball" -C "$stage" python app
  shasum -a 256 "$tarball" | awk '{print $1}' > "$out/$arch.sha256"
  echo "$min" > "$out/$arch.min-macos"
  # unpacked size in MB, for the free-space check
  du -sk "$stage" | awk '{print int($1 / 1024)}' > "$out/$arch.mb"
  echo "built $tarball ($(du -h "$tarball" | cut -f1)), needs macOS $min"
}

render() {
  local version="$1" out="$2" need=0 a mb tar_mb
  for a in arm64 x86_64; do
    [ -f "$out/$a.mb" ] || continue
    tar_mb=$(( $(wc -c < "$out/tactwell-$version-macos-$a.tar.gz") / 1048576 ))
    mb=$(( $(cat "$out/$a.mb") + tar_mb + 100 ))   # unpacked, plus the download, plus room for data
    [ "$mb" -gt "$need" ] && need=$mb
  done
  [ "$need" -gt 0 ] || { echo "no tarballs in $out" >&2; exit 1; }
  local repo="${REPO:-${GITHUB_REPOSITORY:-}}"
  [ -n "$repo" ] || { echo "set REPO=owner/name (the public repo whose releases install.sh downloads from)" >&2; exit 1; }
  sed -e "s|@REPO@|$repo|" -e "s/@VERSION@/$version/" -e "s|@TAG@|${TAG:-v$version}|" \
      -e "s/@SHA_ARM64@/$(cat "$out/arm64.sha256" 2>/dev/null)/" \
      -e "s/@SHA_X86_64@/$(cat "$out/x86_64.sha256" 2>/dev/null)/" \
      -e "s/@MIN_MACOS_ARM64@/$(cat "$out/arm64.min-macos" 2>/dev/null || echo 99)/" \
      -e "s/@MIN_MACOS_X86_64@/$(cat "$out/x86_64.min-macos" 2>/dev/null || echo 99)/" \
      -e "s/@NEED_MB@/$need/" \
      "$HERE/installer/mac/install.sh"
}

case "${1:-}" in
  bundle) shift; bundle "$@" ;;
  render) shift; render "$@" ;;
  *) echo "usage: $0 bundle EXPORT LOCK VERSION OUTDIR | render VERSION OUTDIR" >&2; exit 2 ;;
esac
