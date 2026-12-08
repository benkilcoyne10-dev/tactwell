# Privacy

Tactwell runs on your own machine. Your data (the database, workspace files, backups, logs) stays in the data
directory you choose. Nothing is sent anywhere unless you switch on a service that needs it.

## What can leave your machine

Each of these is off, or inert, until you set it up. The in-app Privacy page shows the real outbound log.
Setup also downloads Python and npm packages from their registries.

| Host | What goes there | When |
|---|---|---|
| anthropic.com (Claude) | What you ask, with the context needed to answer it | Only with an API key. Background jobs stop at your daily spend cap; what you ask for does not |
| Your browser's online voices (Microsoft, Google) | The words spoken aloud | Only if you pick a voice marked online |
| elevenlabs.io | The words Tactwell speaks aloud | Only if you pick that voice |
| googleapis.com, gmail.googleapis.com | Calendar, mail, sign-in | Only after you sign in to Google |
| garmin.com | Your email and password once (not saved), any code, then health downloads | Only after you connect Garmin. These requests are made by the unofficial garminconnect library and may not appear in the in-app outbound log |
| spotify.com | Playback control | Only after you connect it |
| open-meteo.com | A location, to get its forecast | Only after you set home coordinates |
| api.osv.dev | Names and versions of installed Python and npm packages | Weekly, only if you turn on the package vulnerability check |
| homeassistant.local (your own network) | One request, to see whether Home Assistant is there | Only when you press the button that looks for it |
| Your own network (multicast 224.0.0.251) | A question asking which Google Cast speakers are there | Only when you press the same button |
| huggingface.co | Speech-model downloads and update checks (see below) | Speech to text, except in the one-click zip |
| Your browser's push service (Google, Mozilla or Apple) | Encrypted notifications | Only after you turn on phone notifications |
| gstatic.com, cloudflare.com | An empty request every 5 minutes, and a connection every 5 seconds that sends nothing (offline mode), to see whether the internet is up | Only if you turn on the connectivity check |
| flightstats.com | A flight number and date | On the day of a flight found on your calendar |
| api.github.com, github.com (and GitHub's download hosts) | A request for the list of releases, then the update's files | Once a day on the one-click install, unless you turn off Check for updates (see below) |
| grants.gov, sba.gov, and pages you watch | Page and search requests | Only if you turn on the program radar or price watch |

## Speech model (Hugging Face)

The one-click Windows zip carries its own copy of Whisper `base.en` (77 MB, in `runtime\stt`) and never downloads a
speech model or checks for one: speech to text there makes no network request at all.

Elsewhere, speech to text uses the Whisper `base.en` model (Systran/faster-whisper-base.en, about 145 MB).

- **First run:** the model is downloaded from huggingface.co (served through a CDN). Only the request for the
  model files is sent. No audio, transcripts or personal data are sent.
- **Later runs:** the model library checks huggingface.co for a newer revision each time the model loads, even
  though the model is already on disk. Once the model is downloaded you can stop that check:
  - set the environment variable `HF_HUB_OFFLINE=1`, or
  - leave it to Tactwell: when the model is already in the local cache, Tactwell loads it with `local_files_only=True`
    and makes no request at all.
- **Fully offline install:** copy the model folder into the Hugging Face cache (`~/.cache/huggingface/hub`)
  before the first run, and set `HF_HUB_OFFLINE=1`.

## Updates

The one-click install checks for a new version once a day. It asks GitHub (api.github.com) for the list of
Tactwell releases and, when there is a newer one, downloads it from github.com and GitHub's download hosts
(objects.githubusercontent.com, release-assets.githubusercontent.com). Nothing about you or your data is sent: only
the requests for those files, with a user agent that names Tactwell's updater. An update is used only if its signature
checks out against the key built into the version you have.

To turn it off, open Settings and switch off **Check for updates**. **Install updates automatically** decides whether
a downloaded update installs the next time Tactwell starts, or waits until you choose **Install now**.

## Your controls

- Run with no API key and Tactwell makes no Claude calls.
- The Privacy page shows what is stored and lets you forget it.
- `config/` and the data directory are yours; delete them to remove everything.
