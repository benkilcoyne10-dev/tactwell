# Tactwell v0.1.3 (beta)

An early beta that runs on your own Windows PC and is used in your browser. Expect rough edges.

This is a fix release for 0.1.2. Please update.

## Security

- **Skills could get out of their sandbox.** A skill that passed the automatic check, and that you had approved, could
  still reach parts of your PC it was never given. This was true in every earlier beta. The skill's own process now
  refuses to open files, start programs, use the network or load more code (time zone data can still be read). If you
  approved a skill you did not write or read closely, delete it.
- The wrong-token lockout behind a proxy now counts the address the proxy saw, so made-up headers can't dodge it.

## New

- **Connect a phone.** One button under Connections, This phone sets up the API token and Tailscale's private HTTPS
  address, then shows a QR code with a key for that phone only. Tailscale has to be installed and signed in on the
  PC and the phone, with MagicDNS and HTTPS certificates on; the button says which of these is missing. Not yet
  tried on a real phone.
- **Updates itself.** From this version on, Tactwell checks GitHub once a day and installs signed updates the next
  time it starts. Settings has switches to stop the check or to choose when an update installs. Earlier versions need
  this one manual update.

## Fixed

- **Local models:** with a local model that can use tools and has 16k of context or more, a command the model
  writes out as text now runs, when it names one of its tools and your own words asked for what it changes.
  Settings it writes as text ("true", "30") now work. The free small setup in the README (4,096 context) still
  does not use tools.
- The assistant's personality no longer carries the developer's own jokes or assumes how to refer to you.
- The welcome screen has a link to tell us whether the install worked.
- Extracting a new one-click zip over the old folder left old app files behind. The installer now removes them. Your
  data, settings and voices stay.
- The help for Kasa, Tapo and the Supertonic voice now says how to add them on your kind of install. The one-click zip
  can't add them; use the PowerShell zip. Docker has an `EXTRA_PIP` setting.
- Spotify: "play" now opens Spotify on this PC when it is open nowhere, or when the PC is listed but the app is
  closed. Moving the music to the PC does the same.

## Updating

Close Tactwell, extract the new zip over the same folder (replace files), then run **Install Tactwell.cmd** again.

## Know this first

- The download is not code-signed, so Windows SmartScreen shows "Windows protected your PC" the first time. Check the
  file (below) first, then choose More info, then Run anyway. Don't turn Windows protections off for this app.
- The skill sandbox is a safety net, not a promise. Read a skill's code before you approve it.
- Hue, TP-Link, the phone view and weeny.cloud hosting are still only tested with stand-ins.

## Check the download

Run `Get-FileHash` on the zip in PowerShell and compare it with the SHA-256 published next to the download.

## Tell us

Fill in the first-day feedback form (FEEDBACK-FORM.html). It runs in your browser, sends nothing, and gives you a text
to copy or save. Then send that text to the person who gave you this beta. Never include your Garmin password.
