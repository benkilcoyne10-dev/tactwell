# Tactwell v0.1.4 (beta)

An early beta that runs on your own Windows PC and is used in your browser. Expect rough edges.

This release adds voice input to the one-click install. Update if you want to talk to Tactwell.

## New

- **Voice input with nothing to install.** The one-click zip now carries a small speech model (OpenAI's Whisper
  base.en, English only) and Microsoft's onnxruntime to run it. Press the mic button and Tactwell hears you on this
  PC. Your voice is never sent anywhere to be turned into text, and no speech model is downloaded. If voice can't
  start, the chat bar says so in plain words, and typing still works.
- **The download is bigger: about 119 MB, up from 51 MB.** The speech model and what runs it are most of that.

- **Voice is more careful about what it hears and says.**
  - With the hands-free mic on: if Tactwell can't check whether words without the wake word were meant for it (no
    connection, or the check fails), it ignores them instead of answering room talk.
  - It never says it did something ("Done.", "Opening...", "I've sent...") unless a tool actually worked in that
    turn. Otherwise it says "I didn't do that, something went wrong."
  - It only says music is playing once Spotify shows it playing on that device.
- **An honest offline mode** (when the connectivity check in Settings is on; new installs start with it off).
  - Tactwell checks the connection every 5 seconds (a connection that sends nothing), and after two misses in a row
    it counts itself offline.
  - Offline, it stops trying the cloud, so there's no long wait.
  - Ask for email, Docs, the calendar, Spotify or the web, and it says at once that it's offline and what still
    works.
- **Times the way speech-to-text writes them.** "330 pm" and "3.30pm" are read as 3:30 PM. If Tactwell just asked
  for a time, that's your answer. A time on its own otherwise sets an alarm, and "undo" takes it back.
- **A faster local model for laptops (optional).** A 4k-context Qwen3-4B model now gets a compact set of offline
  tools. Set it up with `config/ollama/tactwell-fast.Modelfile`, then pick it in Systems. gpt-oss also thinks less on
  spoken turns.
- **Better turn ending (optional).** Point `BASIL_SILERO_VAD_MODEL` at Silero's `silero_vad.onnx`, and the mic
  starts listening on a voice instead of on any loud sound, and stops when the voice does.

## Security

- **Without a token, more proxies are refused.** 0.1.2 refused Tailscale serve and proxies that add the usual
  forwarding headers. Now every common proxy and tunnel mark is refused too (nginx, Caddy, Traefik, IIS, Cloudflare
  Tunnel, ngrok and others), as is nginx's plain `proxy_pass`, and any caller not on this PC. A bare port forward
  (`ssh -L`, `netsh portproxy`, socat) still can't be told apart from this PC, so set `BASIL_API_TOKEN` before you
  forward Tactwell's port anywhere (SECURITY.md, T13).
- **One device's wrong guesses no longer lock everyone out.** During a wrong-token lockout, the right token still gets
  in if it is 32 characters or longer (what Connect a phone makes), and so does a phone's own key. A shorter token
  still waits out the lockout.
- **Quick model switches don't pay for Claude.** Switching local models back and forth on Systems while a chat was
  starting could send that one turn to Claude, at a cost, with fallback on. The turn now uses the model you picked
  last.

## Changed

- **The free local model is now called `tactwell` in Ollama.** Up to 0.1.3 the installer gave its copy of llama3.2 a
  short generic name that a model of your own could have too. After this update Tactwell finds that copy, but only if
  it is still identical to llama3.2, and also names it `tactwell`. Nothing is downloaded or deleted, and any other
  model of yours is left alone. If you removed llama3.2 since, run `ollama pull llama3.2` and then
  `ollama cp llama3.2 tactwell` once.

## Fixed

- **Updates replace everything the app uses.** From the next update on, an update also replaces the helper scripts,
  the Ollama settings files, `.env.example` and `SECURITY.md`. Your data, `.env`, voices and your own settings files
  are still never touched.
- **A failed update never starts a half-old app.** If the new version doesn't start and some files can't be put back
  because they are still in use, Tactwell asks you to restart the PC and finishes putting your old version back at
  the next start.
- **A moved data folder is updated by hand.** If `.env` sets `BASIL_DATA_DIR` to another folder, updates are no
  longer installed for you, because only the default data folder is backed up first.
- A voice clip with a sample rate no microphone records at is refused, instead of using up the PC's memory.

## Updating

- **From 0.1.3:** Tactwell installs this update by itself the next time it starts (or from the banner, if you turned
  automatic installs off). Your data and settings stay.
- **From 0.1.2 or earlier:** close Tactwell, extract the new zip over the same folder (replace files), then run
  **Install Tactwell.cmd** again.

## Know this first

- **Moved your data folder?** 0.1.3 installs this update with 0.1.3's rules, which back up only the default data
  folder. If `.env` sets `BASIL_DATA_DIR`, copy that folder somewhere safe before Tactwell next starts, or turn off
  **Install updates automatically** in Settings and update by hand.
- Voice was tried with computer voices and recordings of one speaker on one desk mic. It can mishear names, and music
  with singing in the room confuses it. Clips longer than 30 seconds are cut to their first 30 seconds.
- The download is not code-signed, so Windows SmartScreen shows "Windows protected your PC" the first time. Check the
  file (below) first, then choose More info, then Run anyway. Don't turn Windows protections off for this app.
- Hue, TP-Link, the phone view and weeny.cloud hosting are still only tested with stand-ins.

## Check the download

Run `Get-FileHash` on the zip in PowerShell and compare it with the SHA-256 published next to the download.

## Tell us

Fill in the first-day feedback form (FEEDBACK-FORM.html). It runs in your browser, sends nothing, and gives you a text
to copy or save. Then send that text to the person who gave you this beta. Never include your Garmin password.
