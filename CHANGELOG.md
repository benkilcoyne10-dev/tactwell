# Changelog

## v0.1.1-beta (not yet released)

- Garmin is included in both downloads. Connect it in the app (Settings, Garmin; this PC only), with the emailed code
  if Garmin asks; the password is not saved, and Disconnect deletes the sign-in token.
- Health, Import takes Garmin CSV and `.fit` files too, with the same preview before anything is saved.
- Garmin sync uses garminconnect, an unofficial library, not a Garmin API. It has only been tested with stand-ins.

## v0.1.0-beta

First beta, for people who are comfortable installing Python and Node.

- A download that includes its own Python installs with a double-click (`Install Tactwell.cmd`) and comes with
  an uninstaller. Nothing is installed or downloaded for the app itself.
- Third-party notices for everything the one-zip download carries are in `LICENSES/`.
- No town, state, school district or utility is built in. Features that need one use made-up names until you
  list your own in `data/local_places.yaml`.
- A local web app (HUD) and terminal chat, running a simulated house out of the box.
- Chat with Claude (your own API key) or, optionally, a local model through Ollama.
- The Anthropic API key can be pasted into the app (first run, or Assistant then Settings; this PC only) and removed there.
  It is saved to `.env`, applies without a restart and is never sent back to the screen.
- Fixed: without a key, summarising a long chat made the app think it had one, and local chat stopped.
- Without a key, Basil says what still works and how to get chat: your own key, or a free local model
  (README, "Free local chat").
- The free local chat on a small model answers and chats but does not use tools (adding tasks and reminders still
  works), and it can be wrong, especially at math.
- Music service is a setting (`BASIL_MUSIC_SERVICE`, default `spotify`, `none` turns music off). See
  `ADDING-A-SERVICE.md`.
- A new install starts with no one else's life on it: no campaign, move, licence, coaching, gym or coursework cards,
  tools, staff or answers. An install that already has data keeps what it had.
- Tasks, reminders, timers, notes, briefings and a mind map, stored on your own computer.
- Import an Apple Health or WHOOP export from the Health screen, with a preview before anything is saved. It reads comma
  decimals correctly, leaves out lone daytime naps, and refuses damaged files whole.
- Garmin: last night's sleep and HRV are asked for every 10 minutes until they arrive, not once an hour.
- Name your assistant and pick an avatar, on the first run or under Assistant, then Settings. The name is also the wake word.
- Eight new avatars: Sprout, Lantern, Owl, Moon, Kite, Pebble, Acorn and a new Wave drawing. Anyone who had picked
  Wave now sees the new one. The T-logo avatar is labelled Tact.
- A second start says the app is already running instead of printing an error trace.
- The install now includes `pypdf`, so the document vault can read PDFs on a fresh setup.
- The app's own fonts load again (the server answered 404 for them).
- While paid background jobs are off, words without the wake word are no longer sent to Claude to judge who they
  were for. They are not answered: say the wake word again.
- A new install asks whether you use Home Assistant. The house is off until you ask for the demo house; installs
  with data are unchanged.
- The four-point sparkle avatar is now a house; anyone who had picked it gets the default Tact avatar.
- A damaged Apple Health or WHOOP zip is refused with a message instead of crashing the import.
- Spoken replies in the browser use a voice on your device. Online voices are used only if you pick one.
- Forgetting conversations also deletes the recent microphone clips.
- A failed backup swap keeps the backup that was already there.
- `start.ps1` stops when an install step fails, and the supervisor's logs follow `BASIL_DATA_DIR`.
- `scripts/release_scan.py` looks through a release for secrets and personal data. Tester notes are in `beta/`.
- Home Assistant, cameras, speakers, Google and Garmin connections exist but are off until you set them up, and
  have not been checked against real devices or accounts for this release.
- The package vulnerability check and the school board agenda radar are off in a new install; each says what it sends.
- Unlocking and opening always need a second confirmation.
- A fresh install listens on this computer only and caps estimated API spend at $2 a day (see README).
- In a new install nothing nobody asked for costs money: paid background jobs, a timed briefing included, are off
  until you switch them on under Assistant, then Settings, and stop at the daily cap.

See "Known limitations" in the README before you install.
