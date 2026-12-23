# Changelog

## v0.2.4

Training plans, and answers that only say what really happened.

- **Training plans** (Fitness pack): say your goal, days a week, equipment and limits, or fill in the short form on the Workouts page. You get eight weeks with sets, reps, effort and rest. Ask "what's my workout today", and log what you did by voice or typing: "bench 185 for 5, 5, 4". A coach can make one for one other person.
- **It moves by a rule you can read:** when every set reaches the top of its rep range, the next time goes up one small step. In between, the weight stays. Two times short of the range, and it drops about 10 percent. A lift goes up once a week at most, every fourth week is easier, and after ten days or more away the first session is lighter. A missed day changes nothing.
- **If something hurts, the plan stops** and suggests a doctor or physical therapist, until you say you were cleared. These are general training habits, not medical advice.
- **Plans stay on your PC** and need no AI account: rules make them, not a model. Swap any exercise by saying so.
- **Said means done:** an answer says something was locked, switched, sent or saved only when that really happened in the same turn. Otherwise it says plainly that it was not done. A sentence worded in a way the check doesn't know can still slip through, so check what matters.
- **The guides** for the phone, Linux, hosting, music services and privacy were checked against the app and now live in `docs/`. The privacy list names two download sites it had left out.
- **Updates:** a new Windows PC could fail to reach the update check; the app now brings its own list of certificate authorities. A check without internet is tried again in an hour, and a slow line has six hours for the download.
- **Phone:** "Handled for you" shows finished work again, a note written while the PC was off is filed without an AI model, and "tomorrow" or "in 10 minutes" in it counts from when you wrote it. A reminder whose time passed while the PC was off rings as soon as the message arrives.
- **Installing** asks less: after the short terms, one Enter sets up free local chat and starting at sign-in, and the other parts are there to pick. The window closes itself when all went well. The unzipped folder is called `Tactwell`. It also works on a PC where the account always runs as administrator.
- **The first minute:** the welcome screen asks for a name and nothing else you have to decide. Say hello before a model is set up and you get an answer, with one button that takes you to the free one. A new install no longer shows a note about what is new in this version. "What should I call you?" and the short tour now come one after the other, and messages about settings use plain words.

**If you have 0.2.2.1 or 0.2.3:** after you press "Restart now" for this update, open Tactwell from the Start menu. In those two versions the app closes and does not come back by itself. Nothing is lost, and the update is installed when you open it. If the app never offers it, download 0.2.4 and install it over the old one; your data stays. From 0.2.4 on, "Restart now" opens it again for you.

The training plans were checked by automated tests and in a browser, not yet by people training with them for weeks.

## v0.2.3

A phone screen made for a phone, and a first install for the Mac.

- **A home screen on your phone:** your assistant's picture, the one next step, and what was handled in the last day. Hold to talk and see your words as you say them, or type one line to capture a thought.
- **Works with the PC off:** Tactwell on your phone's Home Screen opens from its own copy, once it has been opened with the PC on, and says the PC can't be reached. The iPhone app in the source doesn't do this. Photos and notes you add wait on the phone and go to the PC when it is back, also across an app update.
- **Done and Not now on notifications**, and sharing from another app into your assistant (Android, with the app installed from the browser).
- **A clearer phone sign-in:** a link is tried once, and a wrong or used link says why.
- **Mac, first version:** one Terminal line installs Tactwell, adds an app with its icon, and can start it when you sign in. The same line with `--uninstall` removes it. Checked on GitHub's Mac machines, Apple silicon and Intel, not yet on a person's own Mac. It is not signed, and it does not update by itself.
- **A model on your PC** has the common jobs (lights, timers, reminders, your day) on offer in every answer. It says less often that something is on or off after only looking. In 44 test orders with one model, a false "done" went from 16 to 1, so it can still happen: check what matters. Asked to lock a door, that model asked for a yes in its own words and locked nothing, so check the lock.
- **Safety and repairs:** some attempts by an email or invite to change a setting or a memory, or to set up a send, are now blocked. Most still depend on your assistant asking before it acts, so read what it asks before you say yes. A drafted reply gets a blank for most codes, long numbers, addresses and links the mail itself didn't hold; read it before you send it. A link made for pictures and sound opens nothing else. A PC clock that was wrong and is right again no longer holds up reminders, backups or updates, and a full disk is said in plain words.
- **An update that is cut short** (the power goes) now puts the databases back together with the app files. This was tested by script, not by pulling the plug. A database held open by another program no longer makes the same update start over every time.
- **"Forget this"** now also overwrites the saved facts it deletes in the database file. What you asked it to forget stays on a short list so it isn't learned again, and past chats and older backups can still hold it.
- **The fixes of 0.2.2.1** are in it too; they are listed below.

The phone screens were checked in a browser at phone size and the Android app on an emulator, not yet on a real phone. The Android and iPhone apps are in the source (`mobile/`). They build on GitHub and are not in a store yet.

Three older notes below say more than our tests show: that an invite can't make your assistant act (0.1.6), that it never says an action was done unless a tool worked (0.1.4), and that nothing is called done when it isn't (0.2.2.1). Those fixes made it rarer. It can still happen.

## v0.2.2.1

Fixes only, most of them for reminders.

- **Starts again:** after its window was closed or the PC restarted, Tactwell could wait 30 minutes for a start nobody had made. It starts now.
- **Reminders ring on the day you said:** "remind me to file the taxes on April 10 at 9 am", "on the 1st" and "on Christmas" were set for today. "Every morning at 8" now repeats, and "next week" gets a question back.
- **Reminders past a clock change** ring at the hour you asked for, not an hour off.
- **Nothing is called done when it isn't:** a model on your PC could say "reminder set" with nothing saved. Now it sets it, or says it didn't and how to ask.
- **Prep notes:** two meetings with the same title keep their own people, and the Handled card shows every note.
- **Other people's names stay as they are** in mail and other answers.
- **Smaller ones:** a question asked after "undo" is not taken for the undone request, typed chat never answers "[silent]", and the demo's sample appointments leave the map with the demo.

## v0.2.2

It comes alive when it talks, and it gets small things ready before you ask.

- **The living core:** when your assistant thinks or talks, the clock on Today turns into the picture you chose for it, then settles back into the clock. With reduced motion on, or without WebGL 2, you see the rings from before.
- **Handled for you:** with Google connected, replies, follow-ups and meeting notes are written ahead of time and wait on Today. Nothing is sent. Without Google, the card does not show.
- **A clearer Projects page:** one next step for each project, with the most pressing one first.
- **Still asks before it acts:** two new choices under "What it does without asking" on the Projects page, both set to ask: adding an event you asked for (say "undo" to take it back), and saving drafts in your Gmail. Changing an event, sending mail and unlocking always ask.

## v0.2.0

More answers from this PC, and fewer unasked ones.

- **Answers without a model:** lists, where you put things, sums, kitchen units, dates, barbell plates, running pace, what's waiting on you, and whether it's safe to restart the PC.
- **Picks up where you left off:** a conversation's last turns come back after a restart.
- **Quieter by default:** at most 5 unasked lines a day, none said a third time, and a kind of notice dismissed 3 times must matter more for a week.
- **Ask before it acts:** "what would you do if I said turn off the kitchen light" names the action and does nothing. Unlocking is refused.
- **Snooze and discreet mode** by voice.
- **Safer reminders:** a reminder's time has to come from your own words.
- **Local model help:** picks a model for your hardware. Install Ollama runs only on a click and checks the installer's signature.
- **Heads-ups** when a sensor or camera goes quiet.
- **New settings:** Morning mix (on), Sensor lights (on), Leaving and arriving (on), Door left open (10 min), Light level (100%), Backup voice and Request measurement (off).
- **Packs, off until you pick them:** Home by voice, Life admin and Fitness.
- **Encrypted off-site backup:** `python -m basil.offsite make`.

Sensor lights and Leaving and arriving do nothing until you list their lights. Morning mix needs Spotify and a speaker on this PC's Bluetooth.

## v0.1.6-beta

Fixes only: nothing new to set up, and nothing you set up changes.

**Safety**

- **A calendar invite can't make your assistant act.** Event titles ride along in almost every turn. A title that
  says "set the heat to 50" can no longer change the house, the music, files on this PC, reminders or tasks, or send
  work to Claude Code on a turn where you asked for none of that ("good morning", "what's the weather?"). Your own
  words still work as before: "good night", "it's cold in here", "turn it off", or just "the bedroom" when it asks
  which light. After a mail is read, "draft a reply saying thanks" no longer counts as asking to speak on the
  speakers.
- **Links after a mail or web page.** Once a turn has read a mail or a page, a link, picture or email address in
  the reply has to be one it read or you said. Any other link shows as its label and the site's name, without the
  address, so a mail can't hide your data in a link you might tap. Turns that read nothing from outside are not
  changed.
- **Other programs' pages on this PC.** Until now, a page from any port on this PC was trusted like the app's own
  page. Now only the app's own page (and the dashboard's dev server on port 5173) is; any other local page needs the
  token, like any website. `BASIL_DEV_ORIGIN_PORTS=3000,4173` in `.env` allows more ports. The phone, a tablet and
  scripts on this PC work as before.
- **Feedback never sends a key.** A key, token or password pasted into **Send feedback** is blanked before it
  leaves the PC.

**Fixed**

- **Updates survive a closed window or a full disk.** If the window was closed or the power went out right after an
  update started, the next start keeps the new version instead of putting the old files back. With too little disk
  space, an update waits and installs at a later start instead of being skipped. A full disk no longer stops the
  daily update check for good.
- **A light that isn't responding says so.** A bulb Home Assistant can't reach is reported as not responding
  instead of "done". "Turn off all the lights", scenes and undo skip it, finish the rest and name it. The
  thermostat does the same.
- **A wrong number in `.env` names the setting** (for example "BASIL_PORT must be a whole number"), so the log says
  what to fix.
- **Deleting is all or nothing.** Removing a person, a client or a kind of kept data never leaves half of it
  behind.
- **Daily and weekly reminders keep their time** across a daylight saving change when no time zone is set.
- **Phone notices** that are too long are cut at a word and end in "…", and emoji no longer push a notice over the
  size limit.
- **Workouts with impossible numbers** (negative calories, a heart rate no one has) keep the workout and leave the
  number out.
- **Stopping the app stops everything it started:** a voice answer still being worked out, the surround speakers
  coming back, and the mic's small jobs.
- **Free local chat** no longer stops when a model server sends a tool's details in a different format.
- **A malformed request to the app's API** gets a plain reason back instead of a server error.

## v0.1.5-beta

**After updating:** refresh any open Tactwell tab once. A tab opened on 0.1.4 doesn't check for a new version by
itself; from 0.1.5 every tab does.

**New**

- **One step sets up everything.** After the short terms, **Install Tactwell.cmd** lists the optional parts, each with
  what it does and how big it is: a natural voice (Supertonic, 267 MB, its license shown first), the hands-free mic
  ("hey Tactwell", a 40 MB wake-word model), free local chat (Ollama and the `tactwell-fast` model, about 2.5 GB),
  phone access with Tailscale, starting at sign-in, and pairing your phone. Press Enter to set them all up, or type
  the numbers of the ones to leave out. Nothing is installed or downloaded that the list didn't name. It ends with a
  QR code your phone scans to open the app, already signed in. After an update, the parts that version can add are
  offered once.
- **Tailscale for phone access** is one of those parts. winget installs Tailscale's own signed package (Windows asks
  for an administrator once, because Tailscale installs for the whole PC), or the installer opens Tailscale's download
  page. It never signs in for you, never runs `tailscale serve` or `funnel`, and Tactwell works the same without it.
  `-NoTailscale` skips it.
- **A guide and a short tour.** Your assistant's avatar sits above the chat box, and a six-step tour runs once after
  first-run setup (Today, Plan, Home, Chat, Settings). Quiet tips come at most once a day, never while you type or
  talk, and each has "Don't show again". Settings turns tips or the guide off. Reduced motion keeps it still.
- **Pick how close your assistant is.** Reserved (the work and nothing personal), Warm (the default) or Close, at
  first run and in Settings. Personal remarks only go where you alone see or hear them; a voice station stays
  practical unless it's sure you're alone. Crisis words on any channel get care first: real people and a crisis line.
  The memory panel is now "What I know about you", with edit and forget on each row.
- **The sample house on Home moves.** Before you connect a house, Home shows a made-up evening: doors open, motion
  shows up, and lights follow people from room to room. Tap a room to switch its light. With reduced motion on, it
  starts paused.
- **Open tabs pick up an update.** Any tab, not only a wall tablet, now checks for a new version every few minutes
  and when you come back to it, and reloads then (never while you're talking or a confirmation is open).
- **Send feedback from the app.** Settings has a **Send feedback** box: type what broke or what you want, add an email
  if you want a note when a new version is out, and press Send. It goes to the same place as the web page's form,
  with the version number added. Nothing is sent until you press Send. An install without the site address (from
  source) shows a link to GitHub issues instead.
- **Install count.** So we know how many installs are in use, the one-click install sends one request a day with a
  random id made for this install and the version number, and nothing else. It starts after the first-run screen
  (which says so; an install updated from 0.1.4 shows a one-time note first and sends nothing until it is answered),
  skips days spent offline, and stops with Settings, **Count this install** (which also deletes the id),
  `TACTWELL_NO_INSTALL_COUNT=1` or `DO_NOT_TRACK=1`. Details in PRIVACY.md.

**Local models and offline mode**

- **Offline, Tactwell only uses what it can actually do.** The local model can no longer run a tool it wasn't given,
  such as email or Spotify while the internet is down. If it tries, Tactwell says it can't do that, rather than
  passing on the model's guess. An unlock it wasn't offered is refused, not queued for your yes.
- **Offline, it says what actually happened.** After an action, the reply comes from the action itself, or "That
  didn't work:" and the reason. The local model's own wording is kept for questions.
- **"Remind me to..." with no time asks when.** A local model no longer picks a time you didn't say.
- **The local model is ready right after boot**, and `tactwell-fast` is used whenever Ollama has it and you haven't
  picked a model. Small llama models (llama3.2 and the old `tactwell` copy) just chat: they're offered no tools.
- **Smart Turn v3 (optional) cuts you off less.** It reads audio the way the model was trained, so it is better at
  telling a pause from the end of a sentence.

**Fixed**

- **An update reaches the browser.** The dashboard page is now tagged by its contents, so the first page opened after
  an update is the new one, with no Ctrl+F5.
- **Uninstall Tactwell.cmd** hands back the uninstaller's exit code, and no longer prints "The system cannot find the
  path specified." after removing everything.

**Changed**

- Small labels across the app are in sentence case instead of spaced-out capitals.

**Know this first**

- Voice is English only.
- Offline mode needs the connectivity check turned on, and it takes about 10 seconds to notice the line is down.
- The Tailscale and phone-pairing steps were not tried with a real Tailscale sign-in or a real phone in testing.

## v0.1.4-beta

**New**

- **Voice input works in the one-click Windows install with nothing to add.** The zip now carries a small speech
  model (OpenAI's Whisper base.en, 77 MB, English only) and Microsoft's onnxruntime to run it, so the mic button
  hears you on this PC, offline. Before, it said speech to text was off and pointed at a developer command. If it
  ever can't start, the chat bar says so in plain words, and typing still works. Tried with computer voices and a
  few recordings of one speaker; loud music with singing still confuses it. The one-click zip grows from 51 MB to
  about 119 MB because of it.

- **Voice reliability.**
  - Words without the wake word are ignored when Tactwell can't check who they were meant for.
  - It never says an action was done unless a tool worked that turn.
  - Music is called playing only once Spotify shows it.
  - Each turn gets one fresh clock, and earlier turns' context leaves the history.
  - Times like "330 pm" are read as 3:30 PM, and a bare time is an answer or an alarm you can undo.
- **Offline mode** (with the connectivity check on). A 5-second connection check (two misses means offline). Offline
  there are no cloud calls and no cloud tools, and cloud asks get one honest line.

**Security**

- Without a token, every common proxy and tunnel mark is refused (nginx, Caddy, Traefik, IIS ARR, Cloudflare Tunnel,
  ngrok and others), as are HTTP/1.0 (nginx's bare `proxy_pass`) and any caller not on this PC. A bare port forward
  still needs a token (SECURITY.md T13).
- During a wrong-token lockout, a token of 32+ characters and a device's own key still get in, so devices that share
  one address (Docker, a proxy that names no device) aren't all locked out by one. A shorter token still waits.
- Quick A->B->A model switches while a turn starts no longer fall back to Claude: the turn uses the model picked last.
- **Optional:**
  - a compact local tier for 4k Qwen3-4B (`config/ollama/tactwell-fast.Modelfile`);
  - low reasoning effort for gpt-oss on voice;
  - Silero VAD for turn ending (`BASIL_SILERO_VAD_MODEL`);
  - openWakeWord needs two frames in a row, with a default threshold of 0.7.

**Changed**

- **The free local model is now called `tactwell` in Ollama.** Up to 0.1.3 the installer gave its copy of llama3.2 a
  short generic name that a model of your own could have too. After the update Tactwell finds that copy (only if it
  is still identical to llama3.2) and names it `tactwell` too, with nothing downloaded or deleted. Any other model of
  yours is left alone. If you removed llama3.2 since, run `ollama pull llama3.2` and `ollama cp llama3.2 tactwell`
  once (the pull is quick: the copy still holds its files).

**Fixed**

- **Updates replace everything the app uses** (from the next update on): also the helper scripts, the Ollama settings
  files, `.env.example` and `SECURITY.md`. Your data, `.env`, voices and your own settings files are never touched.
- **A failed update never starts a half-old app.** If the new version doesn't start and some files are still in use,
  Tactwell asks for a restart and finishes putting the old version back at the next start.
- **A moved data folder is updated by hand.** If `.env` moves your data folder (`BASIL_DATA_DIR`), updates are not
  installed for you, because only the default data folder is backed up first. The update from 0.1.3 to this version
  still follows 0.1.3's rules: copy a moved data folder somewhere safe first, or turn off automatic installs.
- A voice clip with a sample rate no microphone records at is refused instead of using up memory.

## v0.1.3-beta

A fix release. Update if you use skills, run Tactwell behind a proxy, or upgraded by extracting a new zip over the
old folder. These fixes have automated tests; nothing in this release has been tried on real hardware.

**Security**

- **Skills could get out of their sandbox.** A skill that passed the automatic check, and that you had approved,
  could still reach parts of your PC it was never given. This was true in every earlier beta. The sandbox now also
  refuses, inside the skill's own process, to open files, start programs, use the network or load more code, however
  the skill got there. Time zone data can still be read. If you approved a skill you did not write or read closely,
  delete it.
- **Wrong-token lockout behind a proxy.** The lockout now counts the address your proxy saw, so made-up forwarding
  headers can't dodge it or lock someone else out.

**New**

- **Connect a phone.** One button under Connections, This phone sets up the API token and Tailscale's private HTTPS
  address, then shows a QR code with a key for that phone only. Tailscale has to be installed and signed in on the
  PC and the phone, with MagicDNS and HTTPS certificates on; the button says which of these is missing. Automated
  tests only; not yet tried on a real phone. See PHONE.md.
- **Updates itself.** From this version on, the one-click install checks GitHub once a day, downloads a newer
  version, and installs it the next time Tactwell starts, only if its signature checks out. Settings has switches
  to stop the check or to choose when it installs. Earlier versions need one manual update to get here.

**Fixed**

- **Local models:** with a local model that can use tools and has 16k of context or more, a command the model
  writes out as text now runs, when it names one of its tools and your own words asked for what it changes.
  Settings it writes as text ("true", "30") now work. The free small setup in the README (4,096 context) still
  does not use tools.
- The assistant's personality no longer carries the developer's own jokes or assumes how to refer to you.
- The welcome screen has a link to tell us whether the install worked.
- Upgrading the one-click zip by extracting over the old folder left the older version's files behind. The installer
  now removes app files the new release no longer ships. Your data, settings and voices are not touched.
- The help for the add-ons (Kasa and Tapo, the Supertonic voice) now says how to add them on your kind of install.
  The one-click zip can't add them; use the PowerShell zip for those. Docker has an `EXTRA_PIP` setting.
- Spotify: "play" now opens Spotify on this PC when it is open nowhere, or when Spotify still lists the PC but the
  app is closed. Moving the music to the PC does the same.

## v0.1.2-beta

Every item below has automated tests, which use stand-ins for devices, accounts and servers. Nothing here has been
tried on real Hue or TP-Link hardware, a real phone, a weeny.cloud server or a Mac, and voice has not been checked
by ear.

**Windows download: the SmartScreen warning**

- The Windows download is not code-signed, so SmartScreen shows "Windows protected your PC" the first time you run
  it. That means Windows does not know the publisher. It is not a virus finding.
- Check the file first: run `Get-FileHash` on the zip in PowerShell and compare it with the SHA-256 published next to
  the download. If they differ, don't run it.
- If they match, choose More info, then Run anyway. Don't turn SmartScreen or other Windows protections off for this
  app.

**New**

- **Linux and Docker.** `./start.sh` sets up and starts Tactwell from source, and `docker compose up --build` runs it
  in Docker, reachable from this computer only and only with your access token. See [LINUX.md](docs/LINUX.md). Both were
  run from a clean copy in a Linux container; not yet on a desktop Linux install.
- **Philips Hue without Home Assistant.** Pair the bridge with `python -m basil hue-pair <bridge address>` and a press
  of its button. Lights only. Tactwell pins the bridge's certificate and only talks to addresses on your home network.
- **TP-Link Kasa and Tapo lamps and plugs without Home Assistant**, through `python-kasa`, which you install yourself
  (it is GPL, so Tactwell doesn't ship it). Add each device with `python -m basil kasa-add <address>`. A plug counts
  as a light, so add only plugs that run lamps.
- **Tactwell on your phone** from the browser, on Android and iPhone, with install steps for both in
  [PHONE.md](docs/PHONE.md). Any device other than this PC now needs your access token, a Tailscale address included.
- **A better free voice** that runs on your PC: the Supertonic model. `python -m basil voice-download` shows its
  license (Open RAIL-M, which forbids some uses) and asks before it downloads 267 MB. Tactwell never ships it.
- **Use Haiku for scheduled write-ups**, a switch under Systems where you choose the brain. Rewind, the weekly review
  and the other scheduled write-ups get much cheaper and plainer. Your conversations keep the chat model. Off by
  default.
- **Hosting on weeny.cloud**, for people who want Tactwell on a server: notes in [HOSTING.md](docs/HOSTING.md) and a script
  that shows what it would upload and sends nothing without `--push`. It never signs up, pays or handles a key.
  Read what lives on that server before you do it.
- **A test package for Mac** (experimental): one double-click file that sets up Tactwell, checks it and saves a report
  with personal details taken out. It has never run on a Mac: its tests drive the scripts with stand-in tools. Phone notifications
  and `.fit` import are left out on Mac.

**Fixed**

- Switching the local model while it was being checked could give one model's readiness or size to another, or
  answer a turn on a model that had not passed its check. A turn now runs only on a model that passed its own check,
  and stays on one model from start to finish.
- The nightly Rewind batch could be paid for twice and counted once when it ran late. Tactwell now waits for the batch
  it already sent instead of asking again, and counts a batch that finishes after its day is over. Rewind follows the
  paid background jobs switch and the daily cap.

**Also**

- The first run offers the demo house in one press. The Home Assistant question moved to Assistant, then Settings.
- Home Assistant: when its live connection drops, Tactwell reads the state another way until it is back, then says
  what changed in the gap. Not tried against a real Home Assistant.
- Looking for devices on your network also finds Google Cast speakers, and says so in one line when it finds nothing.
- Dates follow the app's time zone.
- The Tactwell mark replaces the old leaf logo in the screens.

## v0.1.1-beta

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
- A new install starts with no one else's life on it: no move, licence, coaching, gym or coursework cards,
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
- The package vulnerability check is off in a new install; it says what it sends.
- Unlocking and opening always need a second confirmation.
- A fresh install listens on this computer only and caps estimated API spend at $2 a day (see README).
- In a new install nothing nobody asked for costs money: paid background jobs, a timed briefing included, are off
  until you switch them on under Assistant, then Settings, and stop at the daily cap.

See "Known limitations" in the README before you install.
