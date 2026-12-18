# Privacy data map

What the app keeps on your PC, what leaves it and when, and how to remove your data.

**Status:** this map follows the one data layout (D12-2 LAYOUT.md): user data sits beside `app` in the install
folder. Installs that have not had a safe update yet keep it inside `app`, so each category lists both places and
the script removes whichever exists. It is **Not verified** against the live app's code.

## What stays on your PC

Paths are under the install folder (the folder that holds `app`). Category names are the ones
`delete_my_data.ps1 -Only` takes.

| Category | What it holds | Where | Removed by default |
|---|---|---|---|
| `chat` | Chat history, including voice transcripts and the demo chat | data/chat, app/data/chat | yes |
| `memory` | Things you asked the assistant to remember | data/memory, app/data/memory | yes |
| `reminders` | Reminders and their history | data/reminders, app/data/reminders | yes |
| `health` | Health summary notes and their cache | data/health, app/data/health | yes |
| `house` | Smart home devices, rooms and last known states | data/house, app/data/house | yes |
| `voice` | Voice samples and the speaker profile | voices, app/voices | yes |
| `phone` | Phone link pairing records (codes are stored only as hashes) | data/pairing, app/data/pairing | yes |
| `logs` | App logs and the watchdog status file | data/logs, data/status.json, app/data/logs, app/data/status.json | yes |
| `update_copies` | Copies of the above kept by updates | app.previous/data, app.previous/voices, app.failed/data, app.failed/voices, app.discard/data, app.discard/voices, app.new/data, app.new/voices | yes |
| `settings` | Settings (settings.json and .env), including any cloud key you added | data/settings.json, .env, app/data/settings.json, app/.env, app.previous/.env, app.failed/.env, app.discard/.env, app.new/.env | only with -IncludeSettings |

Also on your PC, but not removed by the script, because they aren't personal data or belong to another app:
- **Ollama models** (in Ollama's own folder). Remove one with `ollama rm <model>`.
- **Tailscale** keeps its own login and device keys. Log out or uninstall it from Tailscale itself.
- **Diagnostics zips** you made (D10-13) are on your Desktop, named `*-diagnostics-*.zip`. Delete them yourself.
- **The app's code** in app, and old code in app.previous and the like.

## What leaves your PC, and when

With a local model, your chats, memory, reminders, health notes and voice never leave your PC: speech, the
model and storage all run on it *(Not verified: check the live app has no other outbound calls)*. These do
send data elsewhere:

| When | What goes | To whom |
|---|---|---|
| You add a cloud key and use a cloud model | Your messages and the context the app sends with them | The model provider you chose, under its own privacy terms |
| You use the phone link | Your chats and house view, between your phone and PC | Your own devices, over Tailscale's encrypted network. Tailscale's coordination servers see device names and addresses, not your messages *(Not verified)* |
| You control smart home devices | Device commands | Your Home Assistant or hub on your own network |
| The app checks for updates | A request for the latest version | The update channel (D10-14); no personal data *(Not verified)* |
| You share a diagnostics zip | Redacted logs and settings | Only whoever you send it to; the app never sends it |

Removing data on your PC can't remove what a cloud provider already received. Ask the provider, under its own
terms, if you used a cloud key.

## How to remove your data

The script lists first and removes only after you type a word. From the app's scripts folder:

```
powershell -NoProfile -File .\delete_my_data.ps1
```

1. That's a dry run: it lists every file it would remove and their total size, and removes nothing.
2. Close the app. The script refuses to remove anything while the app is answering.
3. Run it again with `-Delete`. It lists the files again and asks you to type DELETE (capitals). Anything
   else cancels.
4. It writes `delete-report-<date>-<time>.txt` in the install folder, listing each file and folder removed
   or not, with paths relative to the install folder.

Options:
- `-Only chat,voice` removes only those categories.
- `-IncludeSettings` also removes `settings.json` and `.env`, which holds any cloud key. The app then needs setting up again.

What it won't do: follow a link or junction out of the install folder (it reports those as skipped), delete
a folder that still has something in it, or touch anything outside the install folder.

## Not verified
- The category paths, against the live app (the layout itself is settled in D12-2 LAYOUT.md).
- That nothing else in the live app sends data out.
- What Tailscale's servers see, and what update checks send.
- delete_my_data.ps1 has not been run on Windows; its Pester tests are written but not run.
