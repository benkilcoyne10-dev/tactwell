# Tactwell v0.1.0 (first beta)

This is the first beta. It runs on your own Windows PC and you use it in your browser. Expect rough edges, and
please tell us what breaks.

## What's in it

- **Today screen** in your browser: the day at a glance, tasks and a sample home.
- **Name your assistant** and pick an avatar on the first run. The name you choose is also the wake word.
- **Chat** with your own Anthropic API key. Without a key the app still starts; chat says it needs one.
- **Health import (preview):** bring in an Apple Health export or WHOOP CSV files. You see what it found before
  anything is saved, and importing the same file twice adds nothing. WHOOP import has been tested on made-up
  data only.
- **Spending stays in your hands:** paid background jobs are off until you turn them on, and stop at a
  daily cap ($2 unless you change it). What you ask for yourself still runs past the cap.

## Before you start

- Check the download: run `Get-FileHash` on the zip in PowerShell and compare it with the SHA-256 published
  next to the download.
- Windows, Python 3.11 or newer, and Node.js. There's no one-click installer yet; the README has the steps.
- The app only listens on this PC. Don't change that to reach it from a phone: see the phone check list.
- Set a spending limit in your Anthropic account before you add your key.

## Known issues

- Health import hasn't seen a tester's own export yet (Apple: one public sample; WHOOP: made-up data only). If numbers look wrong, don't import; send us the preview text
  (check it for anything personal first).
- Wake word and voice haven't been tested with real voices. The microphone is off by default.
- The first start takes a while: it installs Python packages and builds the dashboard.
- Nothing has been tested on a real phone yet.

## Tell us

Fill in the first-day feedback form (FEEDBACK-FORM.html). It runs in your browser, sends nothing, and gives
you a text to copy or save. Then send that text to the person who gave you this beta.
