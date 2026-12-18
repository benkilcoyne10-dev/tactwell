# Check before publishing the privacy page

Every line below is Not verified. Check each on the release build and change the page where it fails.

## Claims

- [ ] P1: With a local model, chats and voice are not sent off the PC
- [ ] P2: Cloud model use needs a key the user adds; nothing goes to a cloud model without one
- [ ] P3: Phone link traffic goes over Tailscale between the user's own devices
- [ ] P4: Smart home commands go only to the local Home Assistant or hub
- [ ] P5: Update checks send no personal data
- [ ] P6: Diagnostics files are made only on request and never sent by the app
- [ ] P7: No telemetry: no usage stats, crash reports or analytics
- [ ] P8: Removing the cloud key in Settings turns cloud use off
- [ ] P9: The uninstaller lists what it will delete before deleting

## Where each kind of data is kept (from the data map, for checking only)

- [ ] chat: data/chat, app/data/chat
- [ ] memory: data/memory, app/data/memory
- [ ] reminders: data/reminders, app/data/reminders
- [ ] health: data/health, app/data/health
- [ ] house: data/house, app/data/house
- [ ] voice: voices, app/voices
- [ ] phone: data/pairing, app/data/pairing
- [ ] logs: data/logs, data/status.json, app/data/logs, app/data/status.json
- [ ] update_copies: app.previous/data, app.previous/voices, app.failed/data, app.failed/voices, app.discard/data, app.discard/voices, app.new/data, app.new/voices
- [ ] settings: data/settings.json, .env, app/data/settings.json, app/.env, app.previous/.env, app.failed/.env, app.discard/.env, app.new/.env

Paths follow the one data layout (D12-2 LAYOUT.md): user data sits beside app in the install folder.
Installs that have not had a safe update yet keep it inside app, so each category lists both places.
The page itself shows no paths; it says "the folder the app is installed in".
