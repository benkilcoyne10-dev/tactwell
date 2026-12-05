# Tactwell v0.1.2 (beta)

An early beta that runs on your own Windows PC and is used in your browser. Expect rough edges.

## New since 0.1.1

- **Linux and Docker** from source (`./start.sh` or `docker compose up --build`). See LINUX.md. Run in a Linux
  container only, not yet on a desktop Linux install.
- **Philips Hue without Home Assistant** (lights only), and **TP-Link Kasa and Tapo lamps and plugs** through
  `python-kasa`, which you install yourself.
- **Tactwell on your phone** from the browser. See PHONE.md. Any device other than this PC now needs your access token.
- **A better free voice**, the Supertonic model. `python -m basil voice-download` shows its license and asks before it
  downloads 267 MB. It is not included.
- **Use Haiku for scheduled write-ups**, off by default.
- **Hosting on weeny.cloud**, notes in HOSTING.md. The script sends nothing without `--push`.
- The first run offers the demo house in one press. The Tactwell mark replaces the old leaf logo.

## Fixed

- Switching the local model while it was being checked could mix up two models' readiness.
- The nightly Rewind batch could be paid for twice and counted once when it ran late.

## Know this first

- **Only tested with stand-ins:** nothing new here has been tried on real Hue or TP-Link hardware, a real phone or a
  weeny.cloud server, and the new voice has not been checked by ear.
- The download is not code-signed, so Windows SmartScreen shows "Windows protected your PC" the first time. Check the
  file (below) first, then choose More info, then Run anyway. Don't turn Windows protections off for this app.
- Garmin sync uses an unofficial library, not a Garmin API, and has only been tested with stand-ins.

## Check the download

Run `Get-FileHash` on the zip in PowerShell and compare it with the SHA-256 published next to the download.

## Tell us

Fill in the first-day feedback form (FEEDBACK-FORM.html). It runs in your browser, sends nothing, and gives you a text
to copy or save. Then send that text to the person who gave you this beta. Never include your Garmin password.
