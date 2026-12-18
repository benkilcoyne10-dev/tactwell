# Your data and {NAME}

{NAME} runs on your PC. By default it uses a local model, so your chats and voice stay on this computer.

Some things can leave your PC, but only when you turn them on. This page lists each one.

## What stays on your PC

| What | Removed by Remove everything |
|---|---|
| Chats and voice transcripts | yes |
| Things you asked it to remember | yes |
| Reminders | yes |
| Health summary notes | yes |
| Your smart home devices and rooms | yes |
| Voice samples and your speaker profile | yes |
| Phone pairing records | yes |
| App logs | yes |
| Copies of the above kept by updates | yes |
| Settings, including a cloud key if you add one | only if you also pick Settings |

All of it is kept in the folder the app is installed in, on this PC.

## What can leave your PC, and when

| What | When | Where it goes |
|---|---|---|
| Your message and the context sent with it | Only if you add a cloud key and pick a cloud model | The model company you chose, under its own privacy terms |
| Chats and your house view | Only if you set up the phone link | Your own phone, over an encrypted Tailscale link |
| Device commands | When you ask it to change a device | Your Home Assistant or hub on your own network |
| A request for the latest version number | When it checks for updates | The release page |
| Redacted logs and settings | Only if you make a diagnostics file and send it yourself | Whoever you send it to |

## No telemetry

{NAME} has no telemetry. It does not send usage stats, crash reports or analytics anywhere.

## About cloud models

A cloud model can be smarter than a local one, but your words leave your PC to reach it.

It is off until you add a key. To turn it off, remove the key in Settings.

## How to delete everything

1. Close {NAME} first.
2. Run the uninstaller and pick Remove everything. It shows what it will delete first.
3. Local models live in Ollama's own folder. Remove each one with the ollama rm command.
4. If you set up the phone link, log out of Tailscale or uninstall it from Tailscale itself.
5. If you used a cloud model, deleting files on your PC can't remove what the model company already got. Ask that company under its own terms.
6. If your data is in OneDrive or a folder like it, look there for a copy online too.
