# Tactwell on a Mac: the one-line install

```bash
curl -fsSL https://github.com/OWNER/tactwell/releases/download/TAG/install.sh | bash
```

Uninstall (keeps settings and data; add `--delete-data` to remove those too):

```bash
curl -fsSL https://github.com/OWNER/tactwell/releases/download/TAG/install.sh | bash -s -- --uninstall
```

## Why a Terminal line and not a double-click

A browser marks a downloaded file with the quarantine attribute. When an unsigned, quarantined file is opened,
Gatekeeper stops it with "Apple cannot check it for malicious software" (support.apple.com/en-us/102445). Since
macOS 15 the Control-click way around it is gone (developer.apple.com/news/?id=saqachfa). That is very likely what
stopped the zip of `.command` files. `curl` doesn't add that mark, and the launcher app is written on the Mac itself,
so Gatekeeper never has a downloaded file to check. Nothing is switched off, and no mark is removed from anything.

## What the real-Mac run showed (Dec 16 2026)

Public run 49951945197 on GitHub's runners, with Gatekeeper on: macOS 26.7.3 on Apple silicon and macOS 15.8.3 on
Intel. Both chips installed, in 7 s and 11 s from a local file. A second run was safe. The chat answered and the
app started Tactwell. Uninstall left nothing, and no file had a quarantine mark. `codesign -v` found 0 of 131
compiled files bad on Apple silicon. On Intel, 106 of 131 were unsigned, and Tactwell still ran.

What that run did not cover:

- **The real download.** The install read the tarball from a `file://` address. `curl` fetching the release from
  GitHub was not run, so neither were the HTTPS and redirect path and the download time.
- **A browser download.** A browser sets the quarantine mark on what it downloads. Nobody is told to download
  anything in a browser, but nothing tested what happens if a person does.
- **Security software** on a person's Mac (antivirus, a "malware" blocker like the one the tester has).
- **A managed Mac** (Jamf, MDM profiles), which can block unsigned code whatever Gatekeeper does.
- **The test suite.** It never ran in that run: two test files failed to import `cryptography`, and the step
  stayed green because the shell had no `pipefail`. Fixed since; see the next run.

`cryptography` is for the tests only. The Mac app does not need it: the updater stops at
`if not one_click(self.root)` in `basil/updates.py` (an install with no `runtime/` folder never checks for
updates), and phone notifications answer 503 without it. The locked version has Apple silicon wheels only, so
the Intel run skips `tests/test_updates.py` and `tests/test_d15_15_update_check_full_disk.py`.

## Known risks without signing (checked Dec 16 2026)

- **Apple silicon needs a valid signature on all native code**; an ad-hoc one is enough. The linker ad-hoc signs
  arm64 builds, so the standalone Python and the wheels should carry one. The CI runs `codesign -v` on every compiled
  file to check.
- **Device management or security software** (Jamf Protect, corporate antivirus) can kill unsigned binaries whatever
  Gatekeeper does. See openai/codex#5787. Only a real managed Mac shows this. Signing and notarization are the fix.
- **Same-host integrity.** `install.sh` and the tarball both come from the GitHub release, so the SHA-256 guards against
  a damaged or swapped tarball, not against a compromised release. anthropics/claude-code#106686 makes the same point
  about its installer.
- **Not risks:**
  - CVE-2026-28954 fixed a crafted disk image that slipped past Gatekeeper.
  - CVE-2025-43321 blocks unsigned services an app launches on Intel Macs. Tactwell's launcher declares none.
  - Neither changes files fetched by curl.

## Files

| File | What |
|---|---|
| `install.sh` | The script a person runs. The release build writes the version, SHA-256s, minimum macOS and space needed into it. |
| `../../scripts/build_mac_bundle.sh` | Run on a Mac. `bundle` builds `tactwell-VERSION-macos-ARCH.tar.gz` (standalone CPython 3.14 with the packages, plus the app). `render` writes the `install.sh` for a release. |
| `ci/mac-install.yml` | The end-to-end run on macOS runners. Not active here; the public repo's `mac-install-test` branch runs its copy. |
| `ci/fake_model.py` | A pretend local model for the chat check. |
| `tests/fake_mac_test.sh` | The script on a pretend Mac (Linux or Git Bash). It covers each failure, two runs in a row, an update and an uninstall. It is not a Mac. |

What it puts on the Mac:

- `~/Library/Application Support/Tactwell/` holds `python/`, `app/`, `settings.env`, `data/`, `logs/` and the `tactwell` start/stop command.
- `~/Applications/Tactwell.app` is the launcher.

No sudo is needed and nothing goes anywhere else. Nothing starts at sign-in unless the person asks for it:

```bash
"$HOME/Library/Application Support/Tactwell/tactwell" login on
```

That writes one file, `~/Library/LaunchAgents/app.tactwell.login.plist`. `login off` and the uninstall delete it.

**The microphone.** Talking in the browser uses the browser's own microphone permission, asked at the first tap. The
hands-free mic runs inside Tactwell, so macOS asks for Tactwell; the launcher's `NSMicrophoneUsageDescription` is the
sentence it shows. Not proven on a real Mac: a launcher that is a script may have the question asked in another
program's name (Terminal's, or Python's), and a Tactwell started as a login item may not be asked about at all. If
hands-free stays silent, look in System Settings, Privacy & Security, Microphone.

**Not run yet:** the login item, the app icon and the microphone sentence were added after the run described above. The
workflow now checks the first two; nobody has started it since.

## A release

1. On each chip's runner: `scripts/build_mac_bundle.sh bundle EXPORT requirements-mac.lock VERSION out/`
2. On one runner, with both chips' `out/` files together: `scripts/build_mac_bundle.sh render VERSION out/ > install.sh`
3. Attach `tactwell-VERSION-macos-arm64.tar.gz`, `...-x86_64.tar.gz` and `install.sh` to the GitHub release `vVERSION`.

The `latest/download/install.sh` address then points at it. A chip with no tarball is left blank in `install.sh`, and
the script says that chip isn't supported yet.

## What signing would take (written down only; nothing bought or set up)

Signing is what makes a double-click work. Without it, the one-line install is the way in.

1. **Apple Developer Program, $99 a year** (developer.apple.com/programs). Enrol with an Apple ID that has two-factor
   sign-in. An individual account takes about a day. An organisation also needs a D-U-N-S number.
2. **Certificates.** Make a "Developer ID Application" certificate (and "Developer ID Installer" for a `.pkg`). Then
   make an App Store Connect API key for `notarytool`.
3. **GitHub secrets.** Store the `.p12` (base64) and its password, plus the API key id, issuer id and `.p8`. Only the project owner
   can do this.
4. **Build changes:**
   - `scripts/build_mac_bundle.sh`: a `sign` step. It runs `codesign --force --options runtime --timestamp` on every
     Mach-O file in `python/` (the `python3.14` binary, `*.dylib`, `*.so`), innermost first, then on `Tactwell.app`.
     Python with the hardened runtime probably needs the entitlement
     `com.apple.security.cs.allow-unsigned-executable-memory` (ctypes). Not tested.
   - A new `scripts/notarize_mac.sh`. It runs `xcrun notarytool submit --wait`, then `xcrun stapler staple` on a
     `.dmg` or `.pkg`. A zip can be notarized but not stapled. A bare `.command` script can't carry a signature, so
     the double-click download becomes a `.dmg` holding a signed `Tactwell.app` that contains `python/` and `app/`.
   - `ci/mac-install.yml`: a temporary keychain from the secrets, then sign, notarize, and `spctl -a -vv` to check.
   - `install.sh`: no change. It keeps working, signed or not.
   - The old `Install`/`Start`/`Test Tactwell.command` zip (`scripts/build_mac_zip.py`) retires.
5. Expected work: about a day once the account exists. Apple's notary service usually answers in minutes.
