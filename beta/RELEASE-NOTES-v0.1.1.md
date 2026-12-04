# Tactwell v0.1.1 (beta)

An early beta that runs on your own Windows PC and is used in your browser. Expect rough edges.

## New since 0.1.0

- **Garmin, included.** Settings, Garmin: sign in once on the PC that runs the app, and enter the code if Garmin asks.
  Your password goes to Garmin and is not saved. A sign-in token stays on your PC; Disconnect deletes it.
- **Garmin files.** Health, Import: Garmin Connect CSV and `.fit` files, previewed before anything is saved.
- **Avatars.** Twelve to pick from: Sprout, Lantern, Owl, Moon, Kite, Pebble and Acorn are new, and Wave has a new
  drawing. The T-logo avatar is labelled Tact.

## Know this first

- Sync uses **garminconnect, an unofficial library, not a Garmin API**. Garmin did not make or approve it, can change
  or block it at any time, and may limit or question sign-ins. Use it at your own risk.
- **Only tested with stand-ins:** no real Garmin sign-in, emailed code, rate limit or sync has been run on this build,
  and no real Garmin CSV or `.fit` export has been imported. The test files were made up.
- Garmin's requests may not appear in the in-app outbound log.

## Check the download

Run `Get-FileHash` on the zip in PowerShell and compare it with the SHA-256 published next to the download.

## Tell us

Fill in the first-day feedback form (FEEDBACK-FORM.html). It runs in your browser, sends nothing, and gives you a text
to copy or save. Then send that text to the person who gave you this beta. Never include your Garmin password.
