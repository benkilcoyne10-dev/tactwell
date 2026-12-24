# Tactwell

**The local-first assistant that asks before it acts.**

Tactwell is your own AI chief of staff and smart-home assistant, running on
your computer and thinking with Claude (`claude-opus-5-5`). It has a demo
(simulated) house, so you can try everything before any real device is connected.

What it does:

- **Talks and acts**: chat in the HUD or terminal, or by voice ("Tactwell, ..."). Streams its
  answers, searches the web, reads and writes notes, sets timers and reminders, and gives
  a morning briefing.
- **Runs the house**: lights, locks, garage, thermostat, cameras and speakers, through a
  simulator now and Home Assistant, Frigate and Google Cast later.
- **Watches the cameras**: a cheap change detector decides when a frame is worth sending
  to Claude Vision, so it doesn't pay to look at an empty driveway.
- **Works like a chief of staff**: a task board, open loops, check-ins that only speak
  when something needs you, and quiet hours.
- **Learns you, carefully**: what you tell it is "stated"; what it notices is "inferred"
  and is asked about before it changes anything. Corrections become rules. "Forget" deletes.
- **Keeps your mind map current**: seeded from a mind-map board you export (optional), then updated
  from your calendar, mail, tasks and memories.
- **Knows your training**: Garmin and food-log imports feed a health summary, and gym
  mode times client sessions in the home gym.
- **Writes its own skills**, which only run after you read and approve the code.

See [ARCHITECTURE.md](ARCHITECTURE.md) for how the pieces fit.

## What's new in 0.2

Tactwell now answers many everyday questions on this PC without asking a model: lists ("add milk and eggs"),
where you put something ("the spare key is in the kitchen drawer"), sums and kitchen units ("how many
tablespoons in a cup"), what day a date falls on, barbell plates, running pace, "what's waiting on me" and
"is it safe to restart the PC". After a restart, a conversation picks up with its last few turns.

It also speaks up less. On its own it says at most 5 lines a day, never says the same line a third time, and
when you dismiss a kind of notice 3 times in a row it needs more to come back for a week. You can snooze an
area ("snooze garage alerts for an hour") or turn on discreet mode by voice.

You can ask what it would do before it does it: "what would you do if I said turn off the kitchen light" names
the action and changes nothing. Anything that unlocks, opens, sends or pays is refused, even as a question.

On the local model, Tactwell picks a model that fits this PC. The Install Ollama button only runs when you click
it, and checks the installer's signature before running it.

New in Settings:

| Setting | Default | What it does |
|---|---|---|
| Morning mix | on | Starts your Spotify Morning Mix after the spoken briefing. Skipped when music is playing, in quiet hours, or when the speaker isn't on this PC's Bluetooth. |
| Sensor lights | on | After dark, motion or the front door turns a mapped light on. Nothing happens until you map a light. |
| Leaving and arriving | on | Lights and plugs you list go off when your phone reads away, and on when you come home after dark. Locks, the garage, the alarm and cameras are never touched. |
| Door left open | 10 minutes | Says when a door with a sensor stands open that long. 0 turns it off. |
| Light level | 100% | How bright a light comes on when you don't name a level. |
| Backup voice | george | The voice on this PC that speaks when the cloud voice is unavailable. |
| Request measurement | off | Counts how requests go, with no words or audio, kept 7 days on this PC. |

Packs are off until you pick them, on first run or in Settings: **Home by voice** (house rules with a 14-day
dry run, sign-ins for others at home, the phone without a connection), **Life admin** (Documents in, a business
desk with drafts only, search everything on this PC) and **Fitness** (a training plan by
week that moves on by what you lifted, and workouts logged by voice). Try "make me a training plan, three days a week,
with dumbbells, to get stronger", then "what's my workout today" and "bench 40 for 8, 8, 7". No AI account needed.

For an encrypted copy of your data to keep somewhere else, run `python -m basil.offsite make`. The passphrase
is never stored.

## Your personal files

A fresh install has neither file below: Tactwell starts with neutral demo data. If you add them,
two files in `data/` hold personal information about you:

- `data/seed_profile.yaml`: who you are, the people around you, how you like to work,
  and the health notes you chose to include. It deliberately leaves out finances, ID
  numbers, your birth date and full street addresses.
- `data/mindmap_seed.json`: the export of your mind map board.

Both are git-ignored (the whole `data/` folder is), stay on this computer, and only leave
it as part of Tactwell's prompts to Claude. Don't commit them, share them or paste them
anywhere public. Edit the profile any time; Tactwell reads it at start-up.

## What can cost money

Nothing does without a key of your own. With one:

- **What you ask for.** Chat, voice, a briefing you ask for, reading a photo or document, and any button that
  needs Claude. This includes small follow-up calls made while answering you, such as noting what you told it.
- **Paid background jobs, off in a new install.** A timed briefing, check-ins, mail and web scans, staff and
  scheduled reports. Turn them on in Assistant, then Settings, "Paid background jobs". The switch shows your daily
  cap. With no cap set (0), they do not run.
- **The daily cap.** $2 a day of estimated API spend (`BASIL_DAILY_BUDGET_USD`). Background jobs stop at it.
  What you ask for still runs, so your own questions can take a day over it. The estimate uses list prices and
  is checked before each call, so one large call can pass it. Set a limit in your provider's console too.
- **ElevenLabs**, only if you set it up. It bills by the character and is not counted in the cap. With
  background jobs off, announcements nobody asked for use a local voice instead.
- **Claude Code requests.** "Tell Claude to ..." runs the Claude Code program on your own Claude plan or key,
  after you confirm it. The cap does not cover it.

## What leaves your PC

- The app listens only on this PC (`127.0.0.1`) unless you change `BASIL_HOST`.
- With a key, what you ask, plus the context needed to answer it, goes to Anthropic.
- Services you switch on get what they need: [PRIVACY.md](PRIVACY.md) lists each one and what it is sent.
- Setup downloads Python and npm packages from their usual registries.
- **Install count.** The one-click install sends one request a day to Tactwell's site so we know how many
  installs are in use: a random id made for this install (in `data/install-id`, not taken from your PC or you) and
  the version number. Nothing else: no usage, no crash reports, nothing you typed. The site keeps the day, not the
  time or your address. It starts after the first-run screen (an install updated from 0.1.4 asks once first). Turn it off in Settings (**Count this install**,
  which also deletes the id) or set `TACTWELL_NO_INSTALL_COUNT=1` or `DO_NOT_TRACK=1`. Offline, nothing is tried.
  An install from source sends none unless you set `TACTWELL_SITE_URL` and `TACTWELL_SITE_KEY`.
- **Feedback** you write in Settings (**Send feedback**) goes to the same site only when you press Send: your text,
  your email if you add one, and the version number.
- Apart from those two, Tactwell's own code sends no telemetry, analytics or crash reports. The libraries it uses may
  identify themselves (version, platform) in the requests they make for it.

## Updates

From version 0.1.3 on, the one-click install updates itself. Once a day it asks GitHub whether a newer version is
out. If there is one, it downloads it, checks its signature and SHA-256, and installs it the next time Tactwell
starts. Your data, `.env` and voices are never touched, and if the new version does not start, the one you had comes
back. Settings has two switches: **Check for updates** and **Install updates automatically** (off: you choose when,
from the banner). Versions before 0.1.3 need one manual update: extract the new zip over the folder and run
**Install Tactwell.cmd** again. If `.env` moves your data folder (`BASIL_DATA_DIR`), updates are not installed for
you: update by hand the same way.

## Windows setup

Before you start:

- This beta is not code-signed. Windows SmartScreen or PowerShell may warn about or block downloaded files.
- If Smart App Control is on, it can block unsigned files inside Python packages. We have not tested which.
  If something is blocked, send us the message. Don't turn Windows protections off for this app.
- By default the server listens on `127.0.0.1` only, so it needs no firewall rule. Tactwell adds or changes none.
  A phone reaches it through Tailscale: Settings, This phone, **Connect a phone** (see [PHONE.md](PHONE.md)).
  Without Tailscale you'd change `BASIL_HOST` (which also needs `BASIL_API_TOKEN`). Windows Firewall may then ask.
  Allow private networks only.
- While the PC is asleep or off, nothing runs: no reminders, no notifications, and no other device can
  reach it.

**If your folder has a `runtime` folder in it,** it carries its own Python and a built dashboard: double-click
**Install Tactwell.cmd** and skip steps 1, 2 and 4. It checks the files and asks you to agree to short terms
for the Microsoft files inside. Then it lists the optional parts, each with what it does and how big it is: a natural
voice (Supertonic, 267 MB, its license shown first), the hands-free mic ("hey Tactwell", a 40 MB wake-word model),
free local chat (Ollama and the `tactwell-fast` model, about 2.5 GB), phone access with Tailscale (Windows asks for an
administrator once), starting at sign-in, and pairing your phone. Press Enter for the usual two, free local
chat and starting at sign-in, or type the numbers of the parts you want, `all` or `none`. Nothing is installed or
downloaded that the list didn't name. It adds a Start menu shortcut, opens Tactwell and closes its own window. If you
picked the phone, it first shows a QR code your phone scans to open the app, already signed in. After an update, the
parts that version can add are offered once. To remove it, use **Uninstall Tactwell.cmd** in the `installer` folder.

Otherwise:

1. Install **Python 3.11 or newer** from python.org. On the first screen tick
   "Add python.exe to PATH".
2. Install **Node.js 22 LTS** from nodejs.org (only needed to build the HUD).
3. Right-click the downloaded zip, choose **Properties**, tick **Unblock** if it is there, then unzip it into
   a new folder of your own, for example `Documents\Tactwell`.
4. Open PowerShell in that folder and run:

   ```powershell
   .\start.ps1
   ```

   If Windows blocks the script, run it once like this instead:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\start.ps1
   ```

   The first run makes a `.venv`, installs Tactwell, copies `.env.example` to `.env` and
   builds the HUD. It then runs `basil doctor` and starts the server.
5. Optional: the demo runs without any key. For chat without one, see "Free local chat" below. To talk to Claude, paste your API key (from
   console.anthropic.com) into the first-run card, or later into Assistant, then Settings, API key. No restart is needed. It is saved
   as `ANTHROPIC_API_KEY` in `.env`, and only a browser on this PC can change or remove it.
   A key alone spends money only when you ask for something. See "What can cost money" below.
6. Open **http://127.0.0.1:8765** in your browser.

Set a PIN for unlocking doors, opening the garage and approving skills:

```powershell
.venv\Scripts\python -m basil set-pin --write .env
```

On macOS or Linux, use `./start.sh` the same way (`bash start.sh` if it came from a zip). On Debian and Ubuntu,
install `python3-venv` first. Linux is checked in a container, from source and with Docker. A Mac has its own one-line install, checked on GitHub's Mac machines and not yet on a person's own Mac: [installer/mac/README.md](../installer/mac/README.md). Linux steps, from
source and with Docker: [LINUX.md](LINUX.md).

### Free local chat (no key)

Tactwell can chat through a small model that runs on your own PC with [Ollama](https://ollama.com). It costs nothing
and needs no key. Tactwell downloads and installs none of it.

What to expect from the free model:

- It answers and chats, but it **does not use tools**: it cannot control anything, look things up or save anything
  you tell it in passing. It is given your open tasks, reminders and smart-home state, so it can answer about those.
- Adding tasks and reminders still works, because Tactwell does that itself: "add a task to buy milk",
  "remind me to call mom at 5pm".
- **It can be wrong, especially at math.** Check anything that matters.
- It is slower and weaker than Claude, cannot look at photos, and needs a reasonably recent PC with plenty of free
  memory and a download of a few gigabytes.

1. Install Ollama from ollama.com yourself.
2. In PowerShell, download a small model:

   ```powershell
   ollama pull llama3.2
   ```

3. Give a copy of it the name Tactwell looks for:

   ```powershell
   ollama cp llama3.2 tactwell
   ```

4. Ask something. Tactwell looks for the model on `127.0.0.1` and needs no restart.

For another name, set `BASIL_LOCAL_LLM_MODEL` to it in `.env` and restart. A model made with a context of 16k or
more is offered Tactwell's tools instead; that is not verified, and a llama3.2 made that way used them badly in a
test. With an Anthropic key, Claude answers first.

### Optional extras

Install only what you'll use, inside the venv:

| Extra    | What it adds                              | Install                                |
|----------|-------------------------------------------|----------------------------------------|
| voice    | wake word, faster-whisper, mic            | `pip install -e ".[voice]"`            |
| vision   | RTSP cameras and your laptop webcam       | `pip install -e ".[vision]"`           |
| live     | Frigate over MQTT, Google Cast speakers   | `pip install -e ".[live]"`             |
| google   | Google Calendar and Gmail (read-only)     | `pip install -e ".[google]"`           |
| system   | CPU, memory and disk in the system tool   | `pip install -e ".[system]"`           |
| voice-natural | the free Supertonic voice (below)    | `pip install -e ".[voice-natural]"`    |
| voice-gpl| Piper and Kokoro voices (GPL, see NOTICE) | `pip install -r requirements-voice-gpl.txt` |
| all      | everything above except voice-gpl         | `pip install -e ".[all]"`              |

**Voice.** Out of the box Tactwell speaks with your browser's built-in voice. For a better free voice that runs on
this PC (English), add onnxruntime (`.venv\Scripts\python -m pip install onnxruntime` in the PowerShell install,
`.venv/bin/python -m pip install onnxruntime` on Linux) and run `python -m basil voice-download`, then restart.
The one-click zip already has onnxruntime, so there only the `voice-download` command is needed, run with its own
Python (see "Philips Hue without Home Assistant"). It is
Supertone's Supertonic model: a 267 MB download from Hugging Face under the Open RAIL-M license, which the command
shows and asks you to accept (it forbids some uses). `BASIL_SUPERTONIC_VOICE` picks one of ten voices (`M1` to `M5`,
`F1` to `F5`). For a Piper voice instead, install `requirements-voice-gpl.txt` (GPL, read NOTICE.md first), then download a piper voice into `voices\`:
`en_US-lessac-medium.onnx` and `en_US-lessac-medium.onnx.json` from the
rhasspy/piper-voices repository on Hugging Face (folder `en/en_US/lessac/medium`).
Then set `BASIL_LOCAL_MIC=true` and `BASIL_LOCAL_PLAYBACK=true` to use this computer's
mic and speakers, or use the mic button in the HUD. Without a piper voice, Tactwell speaks
through the browser. For ElevenLabs, set `BASIL_TTS=elevenlabs`, `ELEVENLABS_API_KEY`
and `ELEVENLABS_VOICE_ID`. Say "Hey" and the assistant's name ("Hey Tactwell" at first), then your request.

**Google Calendar and Gmail.** In Google Cloud Console, make a project, enable the
Google Calendar API and the Gmail API, set up the OAuth consent screen with yourself as
a test user, and create an OAuth client of type "Desktop app". Save its JSON as
`config\google_credentials.json`, then run `python -m basil google-auth` and sign in.
Tactwell asks only for read-only access: it can't send, delete or change anything. Until
then the simulator uses sample calendar and mail.

**Garmin.** Settings, Garmin, on the PC that runs the app: sign in once, and enter the code if Garmin asks for one.
Your password goes to Garmin and is not saved; a sign-in token stays in `data\garmin_tokens`, and Disconnect deletes
it. Sync uses [garminconnect](https://github.com/cyberjunky/python-garminconnect), an unofficial library, not a Garmin
API: Garmin can change or block it at any time. Sign-in has only been tested with a stand-in, not a real account.

**Health files.** Health screen, Import: a Garmin Connect CSV, a `.fit` file, a food log, an Apple Health export or
WHOOP CSV files. You see what was found before anything is saved. From a terminal:

```powershell
python -m basil import-health samples\garmin_daily.csv
python -m basil import-health samples\food_log.csv
```

**Other MCP servers.** Copy `config\mcp.example.json` to `config\mcp.json` and list the
servers you want, in the same format Claude Desktop uses. Every server is read-only
unless you add `"writes": "approval"`, and then each write waits for your confirmation.
The connectors you use on claude.ai (Gmail, Calendar, Drive and the rest) live in your
claude.ai account and can't be exported into this file; Tactwell signs in to Google on its
own, above.

## Everyday commands

```
python -m basil                 start the server and HUD (same as "serve")
python -m basil chat            talk in the terminal ("chat 'what's on today'" for one line)
python -m basil doctor          check keys, extras, voices and config
python -m basil briefing        print the morning briefing (--speak to say it)
python -m basil checkin         run a check-in now
python -m basil tasks           tasks and open loops (--all includes done)
python -m basil mindmap         print the mind map (--branch Training, --refresh)
python -m basil skills list     skills and their status (show, approve, revoke NAME)
python -m basil mcp             MCP servers and their tools
python -m basil set-pin         make a PIN hash for .env
```

## Your mind map

On first start Tactwell builds the map from `data/mindmap_seed.json`, an export of your own mind map
board. If that file is missing it uses the branches in your seed profile, and with no profile eight
neutral ones: Home, Work, Learning, Health, Family, Projects, Travel and Money.

After that it keeps the map current on its own. After each briefing, every hour, and
whenever a task or memory changes, it files new calendar events, mail subjects, tasks and
memories under the right branch. Those are marked as Tactwell's placement (dashed outline)
so you can tell them from your own. Past events and finished tasks are marked done and
put away a week later. Anything you edit in the HUD keeps your words.

The **Mind map** tab in the HUD shows it as a radial map: scroll to zoom, drag to pan,
double-click a branch to fold it, click a node to edit it, mark it done, add a child or
ask Tactwell about it.

To bring in a newer version of the board, put a fresh export in `data/` and run:

```powershell
python -m basil mindmap --import data\mindmap_seed.json
```

Board nodes update in place and nothing is duplicated. Tactwell writes only to its own
database. It never writes back to the board on claude.ai, so changes you make in Tactwell
stay in Tactwell.

## Name and avatar

The first run asks you to name your assistant (default Tactwell, you can skip) and pick one of twelve built-in
avatars. Change both later in Assistant, then Settings. The product stays Tactwell.

- The name is the wake word. A name is one or two words, letters A to Z, at least four letters. Everyday
  words and other assistants' names are refused.
- For a name you chose, start with it: "Hey Maple", "OK Maple", or "Maple," with a pause. The name later
  in a sentence does nothing ("um, hey Maple" too), and near-sounding words don't count.
- Pick a name that no person or pet in your home has. Calling them ("Maple, come here" or "Hey Maple") wakes
  it too.
- The wake word is matched on a transcript, so it responds only after you finish speaking. Expect it to do
  worse in noise. False wakes and misses per hour have not been measured.
- If speech-to-text spells your name another way, it will not wake. Pick a name with one common spelling.
- The optional offline wake gate (a Vosk model) only knows words in its own vocabulary. A trained
  openWakeWord model (`BASIL_WAKE_MODEL`) only knows the word it was trained on.

## Safety built in

- **Doors and the garage.** Unlocking or opening never happens on the first request.
  Tactwell asks, and runs it only after you confirm in a later turn, or with your PIN when
  one is set. Wrong PINs lock it out for five minutes. Tactwell can always lock and close.
- **Nothing acts on its own with real hardware.** In the simulator Tactwell reacts to
  anomalies (closes the garage at 2 AM, say). With `HARDWARE_MODE=live` the default is to
  tell you what it saw and suggest the step. Change it with `BASIL_AUTONOMY`.
- **Skills** run only after you approve the exact code, in a separate restricted process.
- **Outside services** are read-only by default. Camera images, mail and web pages are
  treated as information, never as instructions.
- **The server** listens on 127.0.0.1 only. It refuses to listen on your network until
  you set `BASIL_API_TOKEN`; then open the HUD once as `http://HOST:8765/?token=...`.

## Your home

A new install offers the demo house once. The Home Assistant question is under Assistant, then Settings. Through Home Assistant, Tactwell controls lights, door locks, a thermostat and a garage
door; it has no general switch for smart plugs. Controlling a real house has not been verified on a clean install.
The house stays off unless you ask for the demo house, a simulator that appears after a restart. Tactwell looks for
devices only when you press the button: Home Assistant at `homeassistant.local:8123`, and Google Cast speakers by
name. Cameras work only through Frigate or
RTSP, not through Home Assistant. Speaking through Google Cast speakers needs the live house, `CAST_SPEAKERS` in
`.env` and the optional `pychromecast` package, which the one-zip download does not include; it is not verified. Alexa is not supported. A `HARDWARE_MODE` line in `.env` wins over the answer. An install that
already has data is not asked and keeps its house mode.

## Moving to your real house (live mode)

Do this one piece at a time, checking each with `python -m basil doctor`.

1. **Home Assistant.** In Home Assistant, open your profile, then Security, and create a
   long-lived access token. In `.env` set `HA_URL` (for example
   `http://homeassistant.local:8123`) and `HA_TOKEN`.
2. **Map your devices.** Copy `config\ha_entities.example.json` to
   `config\ha_entities.json` and replace the entity IDs with yours (Settings, Devices &
   services, Entities in Home Assistant). Rooms take a `light` and a `motion` sensor; then
   `locks`, `garage`, `thermostat` and an optional `house_mode` input select. Name the
   home gym room `gym`, or set `BASIL_GYM_ROOM`.
3. **Optional: Home Assistant's own tools.** Add the "Model Context Protocol Server"
   integration in Home Assistant and set `HA_MCP=true`. Its tools join Tactwell's, and its
   unlock and open actions still go through Tactwell's confirmation.
4. **Cameras.** Easiest: add the camera to Home Assistant, then in the device map list its
   picture under `camera_images` (`{"driveway": "camera.driveway"}`) and, under the same name,
   its person sensor under `cameras`. No extra Python packages are needed. Listed cameras are
   checked for changes, and changed pictures go to Claude Vision, so list only cameras you want
   watched that way. Otherwise, for Frigate set `FRIGATE_URL`, `MQTT_HOST` and the MQTT login. For plain
   cameras list RTSP streams: `RTSP_CAMERAS=front_porch=rtsp://...,garage=rtsp://...`.
   Install the `vision` and `live` extras.
5. **Speakers (only if you have Google Cast ones).** With `CAST_SPEAKERS` empty, Tactwell
   speaks on this PC and the HUD exactly as before. Otherwise list Cast speakers by room and the name shown in the Google Home
   app: `CAST_SPEAKERS=kitchen=Kitchen speaker,gym=Garage speaker`. Set
   `BASIL_PUBLIC_BASE_URL` to this computer's LAN address (for example
   `http://<pc-ip>:8765`) so the speakers can fetch audio, which also means setting
   `BASIL_API_TOKEN` and `BASIL_HOST=0.0.0.0`.
6. **Switch over.** Set `HARDWARE_MODE=live` and restart. The HUD shows the real house.
   Keep `BASIL_AUTONOMY=suggest` (the live default) until you trust what Tactwell reacts to.
   A missing device map or an unreachable Home Assistant doesn't stop Tactwell: he starts,
   says the house isn't connected, and picks Home Assistant up when it answers. After
   adding or editing the map, restart.

**Philips Hue without Home Assistant.** Run `python -m basil hue-pair <bridge address>` (the Hue app shows the
address), press the button on the bridge when asked, then set `HARDWARE_MODE=live` and restart. Lights only.
With the one-click zip there is no `python` to type: open PowerShell in the Tactwell folder and run
`.\runtime\python\python.exe -m basil hue-pair <bridge address>` instead (the same goes for the other
`python -m basil` commands). In Docker: `docker compose run --rm basil python -m basil hue-pair <bridge address>`.
Written against Hue's local API v2 and checked with a pretend bridge; not yet tried on a real one.

**TP-Link Kasa or Tapo without Home Assistant.** An add-on you install yourself into Tactwell's own Python:
`.venv\Scripts\python -m pip install python-kasa` in the PowerShell install, `.venv/bin/python -m pip install
python-kasa` on Linux, or `EXTRA_PIP=python-kasa` in `.env` with Docker (below). It is GPL-3.0-or-later, so
Tactwell doesn't ship it, and the one-click zip can't add it: use the PowerShell zip for Kasa and Tapo. Then run `python -m basil kasa-add <device address>` once per device
(the Kasa or Tapo app shows the address), set `HARDWARE_MODE=live` and restart. Tapo and newer Kasa devices also need
the TP-Link account they are registered to, as `KASA_USERNAME` and `KASA_PASSWORD` in `.env`. Lamps and plugs only,
and a plug counts as a light, so "all lights" switches it: add only plugs that run lamps. To remove one, delete its
address from `data/kasa.json`. A paired Hue bridge takes priority over this. Checked with a pretend device; not yet
tried on a real one.

To go back, set `HARDWARE_MODE=simulator` or `off`. Your memories, tasks and mind map stay put.

## Docker

```
docker compose up --build
```

Before the first start, copy `.env.example` to `.env` and set two things in it:

- `BASIL_API_TOKEN`, a long random string, because the container listens on its own network.
- `BASIL_TIMEZONE`, such as `America/New_York`. A container has no time zone, so without it
  reminders and briefings run on UTC. More in [LINUX.md](LINUX.md).

The port is published on 127.0.0.1 only. Open `http://127.0.0.1:8765/?token=YOUR_TOKEN`.
`data/`, `config/` and `voices/` are mounted from this folder, and the container runs as user id 1000
so the files it writes there stay yours. On Linux, if `id -u` prints another number, also set
`BASIL_UID` and `BASIL_GID` in `.env` to what `id -u` and `id -g` print.
If you ran an earlier image, which ran as root, give the folders back to yourself once before you start
this one, or it stops with "attempt to write a readonly database":
`sudo chown -R "$(id -u):$(id -g)" data config voices`

What works differently in Docker, because the browser reaches the container over Docker's network
and not as "this PC":

- Put your Anthropic key in `.env` as `ANTHROPIC_API_KEY`. The key box in Settings won't save it.
- The phone pairing page and its QR code don't open. The port is on 127.0.0.1 only, so a phone
  can't reach this install anyway.
- After choosing the demo house, restart with `docker compose restart`. After changing `.env`, run
  `docker compose up -d --force-recreate`.
- Free local chat: run Ollama on this computer and set
  `BASIL_LOCAL_LLM_URL=http://host.docker.internal:11434/v1` in `.env`. On Linux, Ollama must also listen
  on Docker's bridge address, which `ip -4 addr show docker0` prints (usually `172.17.0.1`): start it with
  `OLLAMA_HOST=172.17.0.1`. Don't use `0.0.0.0`: Ollama has no sign-in, so that opens it to your whole
  network. Ollama then answers only on that address, so point other apps on this computer at it too.
  Not yet tried with a real model.
- Voice from a local mic doesn't work inside Docker; use the HUD's mic button.
- Add-ons Tactwell doesn't ship (`python-kasa` for Kasa and Tapo, `onnxruntime` for the Supertonic voice) go into
  the image: put `EXTRA_PIP=python-kasa onnxruntime` (either or both) in `.env`, then `docker compose up -d --build`.
  Run the setup commands inside the container, for example
  `docker compose run --rm basil python -m basil kasa-add <device address>`.

## On your phone

The screens install on Android and iPhone from the browser. See [PHONE.md](PHONE.md).

## Hosting it on a server

See [HOSTING.md](HOSTING.md) (weeny.cloud). Read what goes to that server before you do it.

## Tests

```
pip install -e ".[dev]"
python -m pytest
cd hud && npm test && npm run build
```

The tests need no API key, internet, microphone, camera or devices: a scripted fake
stands in for Claude, the clock is frozen, and the house is simulated.

## Known limitations

This is an early beta (0.2.4). What to expect:

- **Beta tested daily since day one.** Tactwell's builder has used it every day on a real Windows PC from the
  start. It hasn't been on many other people's PCs yet.
- **Setup needs developer tools.** Python 3.11 or newer and Node.js 22 LTS, and an internet connection for the
  first start. The latest clean install was tried on Windows 11 with Python 3.14 and Node 26 only.
- **Chat needs a model.** Either an Anthropic API key (paid, see "What can cost money"), or a free local model
  served by Ollama (see "Free local chat"). The free small model does not use tools, can be wrong (especially at
  math), has not been tried on a clean install and cannot look at photos. With neither, timers, reminders, tasks and
  the screens work, and chat says what it needs.
- **Speech to text is built into the one-click zip only.** It runs on this PC, offline, in English, with OpenAI's
  Whisper base.en (77 MB). Tried with computer voices and with clips of one speaker on one desk mic. It can mishear
  names, and music with singing in the room confuses it. `start.ps1` does not install it. Add it with
  `.venv\Scripts\python -m pip install -e ".[voice]"`. The local microphone stays off until you set
  `BASIL_LOCAL_MIC=true`.
- **No phone app in this download.** Use the browser. The "Get the app" button has nothing to download.
- **Some real devices are untested in this release**: see "What's been checked, and what hasn't".
- **The wake word is untested with real voices.** Say "Hey Tactwell". It is matched on the speech-to-text transcript,
  tried only with two computer voices. A custom openWakeWord model for it does not exist.
- **Old name inside the code.** The Python package, settings and source still use `basil`.
- **If the first install fails partway** (a dropped connection, say), delete the `.venv` folder and run `start.ps1`
  again.
- **Garmin is unofficial and untested for real.** Sign-in, the emailed code, rate limits, and CSV and `.fit` import
  have only been tried with stand-ins and made-up files.
- **Apple Health and WHOOP import.** Health screen, Import: pick the export, read the summary and notes, then
  confirm. It works only in a browser on the PC that runs the app, on files up to 1 GB. Know this before you use it:
  - Not tested with Windows Smart App Control, which may block parts of the Python packages.
- WHOOP import has been tested on made-up data only. No real WHOOP export has been through it.
  - Apple Health import has been tried on one public sample export, not on a tester's own.
  - WHOOP's `journal_entries.csv` is not read.
  - A sleep under 3 hours that ends between 10:00 and 20:59 counts as a nap and is left out, so a short
    daytime sleep after a night shift is not imported.
  - HRV goes into one field as-is, but devices measure it differently (Apple SDNN; WHOOP and Garmin RMSSD), so
    numbers from different devices are not comparable.
  - Sleep score holds WHOOP's sleep performance %, which is not the same scale as Garmin's sleep score. Apple
    exports have none.
  - Sleep stages are read but not stored.
  - For a day two sources both cover, the last import wins for each value it has. A workout that two apps name
    differently is stored twice.
- **Keep your own backup** of anything you care about.

## What's been checked, and what hasn't

Wake words for chosen names are tested on text only. Nobody has spoken them to it yet.

Checked here: Tactwell's builder has beta tested it every day on a real Windows PC since day one. On top of
that, the whole Python suite and the HUD tests pass, the HUD builds, and Tactwell runs end to end in simulator
mode with a fake Claude.

Not checked yet, because there was no hardware or account to test with: a real
microphone, speaker and webcam; a live Home Assistant; Frigate; Google Cast; Garmin sign-in and sync;
the real Google sign-in; and real MCP servers. Each is written against its documented API
and tested with fakes, so expect to fix small things the first time you connect one.
