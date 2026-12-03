# Basil architecture

Basil (BAH-zil) is one Python process with an aiohttp server and a React HUD. Every part
talks through an in-process event bus, and every piece of hardware sits behind an
interface with a simulator and a live version. Tests build the whole app with a fake
Anthropic client, so the suite needs no API key, network, microphone, camera or devices.

```
              ┌──────────── HUD (React, TypeScript, Tailwind) ────────────┐
              │ chat · house · cameras · tasks · mind map · health · gym   │
              └───────────────▲──────────────────────────┬────────────────┘
                     WebSocket│events            REST /api│
┌─────────────────────────────┴──────────────────────────▼────────────────────────┐
│ server.py (aiohttp)          optional BASIL_API_TOKEN, refuses 0.0.0.0 without one│
├──────────────────────────────────────────────────────────────────────────────────┤
│ app.py  BasilApp: builds everything from Settings and wires it to the EventBus     │
│                                                                                   │
│  brain/        streaming tool loop on the Messages API                            │
│  memory/       SQLite + vectors, learning memory, seed profile                    │
│  skills/       registry, create_new_skill, approval gate, sandbox                 │
│  tools/        files, notes, system, reminders, briefing, house, memory           │
│  cos/          task board, open loops, check-ins, quiet hours, notifier           │
│  mindmap/      local graph, importer, updater, tools                              │
│  integrations/ Google (read-only), health, gym mode, MCP client                   │
│  vision/       scene-change gate → Claude Vision                                  │
│  voice/        wake word → faster-whisper → brain → piper / ElevenLabs            │
│  autonomy/     anomaly rules → reactor (off / suggest / act)                      │
│  security.py   PIN hashing and the confirmation gate                              │
│  hal/          SmartHome · Camera · Speaker  (simulator | live)                   │
└──────────────────────────────────────────────────────────────────────────────────┘
```

## Startup and lifecycle

`python -m basil` (or `serve`) loads `.env` into `Settings`, makes the data folders, and
builds `BasilApp`. `start()` opens the SQLite database, seeds the mind map on first run,
loads the seed profile, connects MCP servers, and starts the background loops: skills
folder polling, reminders, the briefing and check-in schedule, vision polling, the
mind-map refresh, gym mode, the anomaly reactor and (if enabled) the local microphone.
`stop()` cancels them in reverse order. `HARDWARE_MODE` picks the simulator or the live
adapters in `hal/factory.py`; nothing else in the code knows which one it is talking to.

## Event bus (`events.py`)

`EventBus.publish(topic, data)` fans out to async subscribers that match a glob
(`device.*`, `brain.*`). Recent events are kept in a ring buffer so a HUD that connects
late can catch up. The WebSocket sends every event to the HUD; the HUD refetches the
panels whose topics changed (`device`, `tasks`, `mindmap`, `confirmation`, ...).

## Brain (`brain/engine.py`, `brain/persona.py`)

* Streaming on `claude-opus-5-5` with adaptive thinking. `output_config.effort` is low
  for voice, high for planning, medium otherwise.
* The system prompt (persona, the chief-of-staff habits, the profile) and the tool list
  are static and sorted, with a cache breakpoint on the system block plus automatic
  caching, so each turn after the first reads the prefix from the cache.
* Live context (time, house state, recalled memories, open tasks) is added after each
  user turn as a system message. History is append-only so the cache stays valid; long
  conversations are compacted into a summary.
* Client tools run in parallel with `asyncio.gather`, and each input is validated against
  its JSON schema first. Web search is a server tool, so `pause_turn` is handled.
* `refusal` and `max_tokens` are reported honestly; a stream whose tool JSON could not be
  parsed is retried once.
* Every turn carries a `ToolContext` with its source (`user`, `voice`, `autonomous`,
  `scheduler`, `skill`), which the tools use to refuse what that source may not do.
* `taint.py`: once a turn has read outside text (mail, invites, web, MCP, staff reports), the
  result is fenced as `<untrusted_content>` and later calls that change something are held
  unless the user asked for that kind of thing in his own words (both engines). SECURITY.md has the
  full threat model.

## Memory (`memory/`)

* `store.py`: memories in SQLite with an embedding per row. `embeddings.py` hashes word
  unigrams, bigrams and character trigrams into a vector (no download), so recall works
  offline; `BASIL_EMBEDDER=sentence-transformers` swaps in a neural model if installed.
* `learning.py`: each memory is `stated` (you said it) or `inferred` (Basil noticed it).
  An inferred memory is `proposed` to you before it shapes anything; your yes makes it
  `confirmed`. A correction becomes a `rule` in your words. "Forget" deletes the row and
  archives anything in the mind map that came from it.
  `review_queue` is the weekly "is this still true?" (Basil → Memory, `GET /api/memories/review`): up to
  five answers a week, on facts unchanged for 30 days, the most used in context first.
* `insights.py`: "What I've noticed". Detectors find patterns in the user's real data (sleep,
  training window and days, which notice kinds he marks useful or dismisses, when he talks
  to Basil, when he answers mail, travel rhythm); demo, simulator, fixture and `zz-test`
  rows never count. Each pattern is an inferred memory (tag `insight`) plus a row in
  `insights` with confidence and first-seen date. Only confirmed ones act: the notifier
  holds non-urgent notices in the training window, the briefing leads with the kinds he
  acts on, and the brain gets them as live context. `/api/insights`, Basil → Memory, and the
  `what_basil_noticed` / `answer_noticed` tools (person sources only). `detect_recovery`
  compares resting HR and HRV in the window's last two weeks against its first two. Usual
  training days have to beat chance (spread-out training makes no "usually"). Each scan
  withdraws a still-`proposed` guess that no longer holds; answered ones (yes or no) stay.
  The history comes from the Garmin job's full pull (`GarminSync.pull`, also `app._garmin_round`):
  the last 3 days each round, but once, while fewer than 21 of the last 42 days are on file, the
  whole 42 (`HealthStore.sync_window`, marker `garmin.backfilled`), then a forced scan.
* `profile.py`: reads `data/seed_profile.yaml` into the system prompt and the health
  context. Health facts are only used when the conversation makes them relevant.

## Skills (`skills/`)

1. `create_new_skill` writes `<skills_dir>/<name>.py`. `safety.py` parses it with `ast`
   and rejects imports outside an allow list, `exec`/`eval`/`open`/`__import__`, dunder
   access, network or process modules and attributes that lead to them. The child gets copies of the
   allowed modules with no other modules inside. This narrows what a skill can reach; it is not a sandbox
   (see SECURITY.md). The skill is saved **pending**.
2. You read and approve it in the HUD, with `python -m basil skills approve NAME`, or by
   voice (with your PIN if one is set). Approval stores the file's SHA-256.
3. Approved skills register as tools and run through `sandbox.py`: a separate
   `python -I` process (`_child.py`) with a 768 MB address-space limit and 64 open files (not on Windows),
   a timeout (`BASIL_SKILL_TIMEOUT`), no inherited environment and JSON over stdin/stdout.
4. Editing the file changes its hash, so it drops back to pending. The folder is polled,
   so new, edited and deleted skills hot-reload.
5. `cos/skillwriter.py` reads the house action log (the user's own taps and words only). The same lights,
   thermostat or house mode set together on three days becomes one pending skill; locks, the garage and
   plugs are never included, and approving it runs nothing.

## Confirmation gate (`security.py`)

Unlocking a door, opening the garage, approving a skill and any MCP write never run on
the first request. They become a pending action with a time limit (`BASIL_CONFIRM_TTL`).

* With `BASIL_PIN_HASH` set (PBKDF2-SHA256, 200,000 rounds), confirming needs the PIN in
  the same message as the yes. Wrong PINs count toward a lockout.
* Without a PIN, the confirmation has to come in a later turn than the request and has to
  be an explicit yes (`said_yes`), so one sentence can never both ask and confirm.
* Only a person can unlock or open: `PERSON_SOURCES` (chat, voice, hud, hud_button, user,
  cli). For autonomous, scheduled and skill sources, `tools/house.py` refuses the request,
  `ConfirmationManager.confirm` refuses the yes, and `hal/homeassistant.py`
  (`_person_only`) refuses at the device. Home Assistant's own MCP tools pass through
  `hal/ha_mcp.py` (`needs_confirmation`), which sends lock and cover writes to this gate.
* `tests/test_unlock_gate.py` pins all of this; a change that touches it keeps those
  tests green.

## Hardware layer (`hal/`)

| Interface  | Simulator                                | Live                                                    |
|------------|------------------------------------------|---------------------------------------------------------|
| SmartHome  | `SimulatedHome`: rooms, locks, garage, thermostat, motion, house mode | `HomeAssistantHome`: REST for state and services, WebSocket for live changes, an entity map file; `HA_MCP=true` adds HA's MCP server tools |
| Camera     | `SimulatedCameras`: rendered frames (`render.py`), uploads, optional webcam | `FrigateCameras`: RTSP snapshots with OpenCV, Frigate snapshots and MQTT events |
| Speaker    | `SimulatedSpeakers`: plays in the HUD, optional local playback | `CastSpeakers`: Google Cast via pychromecast, audio served from `/media` |

`scenarios.py` scripts simulator stories for the HUD's Simulate menu: a porch delivery,
the garage left open at 2 AM, a visitor, the back door unlocked at night, motion while
away, a client arriving at the garage gym, and a reset.

## Vision (`vision/`)

`detector.py` keeps a 96×54 grey fingerprint per camera and scores each new frame
against it. Only a score over `BASIL_VISION_THRESHOLD`, outside the cooldown, reaches
`analyzer.py`, which sends the JPEG to Claude Vision with a JSON schema (summary,
objects, events, severity, should_alert). Camera text in the frame is treated as data.
Results go on the bus (`vision.analysis`), feed the anomaly rules and show in the HUD.

`tools/screen.py` ("look at my screen") captures every monitor once, in memory, and asks the vision model
The user's question. It runs only when his own words this turn name the screen, once a turn, from a person's chat or
voice; its answer is marked untrusted (`taint.py`) and nothing is stored.

## Voice (`voice/`)

`local_mic.py` (or the HUD's mic button) → energy-based endpointing (`audio.py`) →
faster-whisper (`stt.py`) → the wake word check (`wakeword.py`: Basil, Bazil, Bahzil,
Bazel, with a follow-up window) → the brain at low effort → `tts.py` (piper locally, or
ElevenLabs). TTS respells "Basil" as "Bahzil" so it is said right.

Stations (`voice/stations.py`): a wall tablet opened with `?station=upstairs` is a kiosk that starts on
the ambient display and always listens for "Basil". Its clips go to `/api/voice?station=…&wake=1`;
`StationArbiter` holds clips that arrive within 0.6 s and only the loudest is handled (the rest get
`handled_by: other_station`). The station that answered becomes active (`station.heard`, `/api/stations`),
and announcements nobody asked for play only there for 20 minutes, then on every station again.

## Chief-of-staff mode (`cos/`)

* `board.py`: tasks move through `working`, `waiting_on_you` (one question, with a
  default), `blocked` and `done`; open loops track what you owe and what's owed to you.
* `checkins.py`: at `BASIL_CHECKIN_TIMES`, looks at tasks, loops, reminders, calendar
  and mail, and says something only when something needs you. Repeat items are skipped.
* The notifier holds non-urgent messages during quiet hours.
* `headsup.py`: the morning and evening heads-up lines (weather, recovery, what arrives
  tomorrow). Every proactive line must carry something the user can't easily see himself;
  `tests/test_not_naggy.py` pins that.
* `packages.py`: reads shipping emails by rules (no model call), keeps one row per
  package with its status and a late flag, and rescans every 30 minutes. It serves
  `/api/packages`, the `arriving` list on `/api/today`, and the `packages` and
  `package_dismiss` tools.
* `warroom.py`: the campaign war room readout (filing countdown, signatures vs target and pace, volunteers,
  campaign key dates, next three moves) from candidacy, supporters, key dates and the school-board mission;
  "Basil, war room" in the fast path, `/api/warroom`, `campaign_war_room` tool. Flag `23-campaign-war-room`.
* `pipeline.py`: the coaching lead pipeline on top of the CRM: a `channel` column (YMCA, lacrosse, veterans,
  referral, gym, online, other), one-sentence capture in the fast path ("talked to Mike at the YMCA about
  coaching, follow up Tuesday", person only), the trial funnel moving CRM stages (a passed trial never demotes a
  client), and stalled leads (no next touch, no contact in 7 days). `/api/pipeline`, `lead_pipeline` /
  `lead_capture` tools, a strip on `ClientsCard.tsx`. Flag `23-lead-pipeline`.
* `clientreport.py`: a client's month from the completed gym sessions (sessions, time, lifts written in session
  notes as "squat 3x5 at 185", top set against last month, gaps of a week or more, the user's two sentences), built as a
  self-contained escaped page the HUD opens in its own tab. A session name that fits two clients counts for neither; CRM notes, goals and other
  note lines never reach the page. `/api/client-report/{id}`, `client_report` tool, `ClientReport.tsx` (the user saves
  the PDF from the print dialog; nothing is sent). Flag `23-client-progress-reports`.
* `clientcheckins.py`: the CSV responses of the user's per-client Google Forms (downloaded into `data/checkins`) beside
  the gym log: newest answer, sessions this week, who to look at. Read only; Basil makes and sends no form. A file
  that fits two clients counts for neither. `client_checkins` tool (person only, marked untrusted: the answers are
  clients' words); the instant reply says names and scores, never their text. Only the user's screen board (`/api/crm`,
  `decorate`) carries each client's answers and their form link (table `client_forms`; set by saving a Google Form
  link as that client's note); the model's `crm.board()` stays bare.
* `testimonials.py`: clients at a milestone (8 weeks paying, or alumni), the ask drafted for the user to send, and each
  answer with its permission (table `testimonials`; new words never inherit a yes). Person-only tools
  `testimonials` (untrusted: clients' words) and `testimonial_save`; instant replies never repeat the words.
  The same milestones drive referral asks (table `referral_asks`, one per client; tool `referral_asked`).
* `season.py`: lacrosse practices and games as `routine` key dates (`upcoming()` leaves them out, so no
  countdown or crunch week) and district paperwork as open loops (todo, sent, done).
* `terms.py`: the coming school term (table `terms`). VA certification counts when a VA or school email about it
  arrived near the term (date and domain only) or the user says so; one heads-up in the last 14 days if mail was checked
  and none came.
* `taxwatch.py`: assessment, property tax and insurance renewal amounts from real mail (sender, date and numbers
  only) against the year before; heads-up for a week, only when there is a change.
* `protein.py`: The user's own daily protein target (said to Basil, settings `protein_target_g`) against the food log.
  One heads-up between 3 and 9 PM, only on a day with a real logged session, every food item numbered, nothing
  logged from 5 PM on and 20 g or more short. Instant: "my protein target is 180", "how's my protein?".
* `offer.py`: the Acme Coaching offer page (who it's for, promise, packages, what's included, the trial, how
  to start), drafted in code from the client CRM's goals, the trial funnel and the user's own active memories; each
  part says whether it's "your data", "starting point" or "you". The user's edits survive a redraft; prices are only
  ever his. `/api/offer`, `coaching_offer` / `offer_update` tools, export to `coaching/offer.md`; HUD
  `OfferCard.tsx` under Health. Flag `23-offer-builder`.
* `revenue.py`: coaching revenue math on the user's own numbers: clients × price × sessions minus costs, the client
  count a monthly target needs at each price he names, and the months to it at his pace of new (and leaving)
  clients. Missing numbers come from his saved ones (`coaching.math` setting), paying clients on the CRM and the
  offer page's priced packages, and the answer names each source; with no price it says so and never fills one
  in. `coaching_math` tool (figure / save).
* `instant.py`: instant commands. The first fast path after "status" in `protocol_runner`: whole-sentence
  matchers for the time, the date, timers (set, left, cancel), "remind me in/at … to …", "add … to my tasks",
  lights by room and the thermostat, answered in code (no model call). Writes are person-only and journaled for
  undo; locks and the garage aren't in it; with no house connected it says so. Hits in `instant.hits`
  (`/api/instant`). Flag `23-instant-commands`.
* `thread.py`: one conversation everywhere. Phone voice (`voice:phone`), HUD chat (`console`) and the wall
  stations (`voice:<station>`) keep their own brain conversations (fast voice, valid caches) but read as one
  thread: each person turn's live context carries the other surfaces' turns newer than its own last one
  (`Brain` sets `TURN_SESSION` for the context provider), and `/api/thread` lets a HUD that just opened show
  the last 12 hours, tagged "on phone". Background sessions and `zz-test` never join. Flag
  `23-one-conversation-everywhere`.
* `keydates.py`: the key dates Today counts down to (deadlines, the election, return
  windows).
* `lifegraph.py`: the life graph. People, coaching clients, contacts (an open loop's other party with no people
  card), missions, open loops and decisions as nodes, rebuilt from the stores on each ask; links by name matching
  (The user's own name stripped first) and `missionhours.classify`. `around()` gives one node's links (each with why)
  and the second ring; instant answer for "how is X connected?", the `life_graph` tool, `/api/lifegraph`. Client
  names never go in the spoken line.
* `lessons.py`: The user's lessons (situation, what worked, what didn't, mission), filed and deleted only from person
  sources; `relevant()` by stemmed word overlap; the pre-mortem closes with matching ones ("Last time: …");
  `awaiting()` lists the last two weeks' milestones (`milestones.seen`) with no lesson yet.
* `trainingposts.py`: a Acme Coaching post draft from the lift log's latest session (top sets, change since
  last time, PRs), template text with one bracketed line for the user, written to `workspace/drafts/`; never posted.
* `quarterly.py`: the quarter's retro from the missions board, decisions and lessons, and next quarter's proposals
  (a target only from a measured pace); changes nothing on the board. `quarterly_reset` tool.
* `push.py` (top level): web push to the user's phone. `/api/notify` lets scripts and
  scheduled tasks send a `note`, which is titled Basil, opens Today and is never spoken.

## Mind map (`mindmap/`)

* `store.py`: nodes and edges in SQLite. A node has a branch, label, notes, due date,
  status (`active`, `done`, `archived`), provenance (`stated` or `inferred`) and a
  `source_ref` like `calendar:<id>` or `board:<element id>` so updates never duplicate.
* `importer.py`: seeds from the export of your claude.ai board ("the user's mind map") in
  `data/mindmap_seed.json`, or from the eight branches in the seed profile.
* `updater.py`: after each briefing, every `BASIL_MINDMAP_REFRESH_S` seconds, and on task
  and memory events, files new calendar events, mail subjects, tasks and memories under
  the right branch (marked inferred). Past events and finished tasks turn done and are
  archived a week later.
* Everything writes to Basil's own database. Nothing writes back to the claude.ai board
  or any outside service.
* The HUD panel (`hud/src/components/MindMap.tsx`, its layout and canvas maths in `hud/src/mindmap.ts`): a ringed
  centre with one card per branch (fanned left and right on a wide screen, two columns above and below on a phone),
  one level at a time, with drag, pinch and wheel zoom, search and inline editing. No card overlaps another and no
  link runs under one (`hud/tests/mindmap.test.ts`).

## Integrations (`integrations/`)

* `google.py`: Calendar and Gmail with the `calendar.readonly` and `gmail.readonly`
  scopes only, plus a fixture provider for the simulator and tests.
* `health.py`: Garmin Connect sync (optional), CSV and `.fit` import, food logs, and a
  summary of sleep, recovery, training load and nutrition. Body trend: weigh-ins (Garmin's body
  composition on the full pull, or `log_weight`) land one row a day in `body_log`; `body_trend` returns
  eight 7-day averages (gaps left empty) with the Health card's wording, also in `health_summary` under `body`.
* `garmin_sync.py`: the Garmin job. Every 10 min from 6 AM to 11 PM (Central), hourly
  overnight, every 2 min for 20 min after a new activity (its sets post late). One signed-in
  client between rounds (the saved tokens refresh themselves); the 3-day sleep/HRV pull at most
  hourly, today's card and the activity list in between. 429s and rejected sign-ins back off
  exponentially (`garmin.backoff`, kept across restarts); failures land in `garmin.last_sync`.
* `garmin_strength.py`: per-set data of Strength Training activities
  (`get_activity_exercise_sets`). Every set is kept in `garmin_sets`; the real ones (active,
  1+ reps) go into the lift log keyed by (activity id, set order), so re-syncs update in place.
  Sets Garmin couldn't name are "unlabeled" until the user says the order (`label_workout_sets`);
  his names win over Garmin's after that. A fresh session is announced once on the HUD feed.
* `coursecal.py`: the Brightspace iCal feed (`BASIL_COURSE_ICS_URL`, .env only). Each event keeps its own page
  (`link`), only when it's https on the feed's host under /d2l/ with no token (`safe_link`). `cos/coursework.py`
  sizes each item, and `coursework_open` ("pull up all the webpages") opens every open item's page due soon in the
  PC's browser: person only, through the PC gate, at most 12 tabs.
* `gym.py`: gym mode starts when the gym's motion sensor fires during a client slot on
  the calendar (matched by `BASIL_GYM_SESSION_KEYWORDS`), times and logs the session, and
  ends it after `BASIL_GYM_IDLE_MINUTES` of stillness, when the slot is over, or by hand.
* `mcp.py`: a stdio and HTTP MCP client. Servers are read-only by default; write tools
  only register with `"writes": "approval"` and then go through the confirmation gate.

## HUD (`hud/`)

React, TypeScript and Tailwind, built by Vite into `hud/dist`, which the server serves
at `/`. It is phone-first: The user mostly uses it on his Android phone.

* `src/App.tsx` is the shell. The core tabs are Today, Plan (`Fresh start`), Map, Home
  and Tasks; Missions (Mission Control, `MissionControl.tsx` with its logic in `src/missions.ts`), Basil,
  Health and Connections sit under More and in the command palette ("g" then "d" opens Missions).
  `ALIASES` maps old page names to sections. URL flags: `?tab=` (notification taps),
  `?chat`, `?ambient` (the wall display) and `?kiosk` (keeps the screen awake and
  drifts into ambient after 3 quiet minutes). Today and the chat load eagerly; the other
  pages are lazy.
* `src/useBasil.ts` holds the WebSocket and live state: `basil.state`, `basil.connected`,
  `basil.busy` and `basil.speaking`, plus `basil.version`, which bumps when bus events
  arrive so the cards refetch.
* `src/components/useData.ts`: `useData(path, version, poll)` is stale-while-revalidate,
  with one shared fetch per path. `/api/today` and a few other paths persist in
  localStorage, so the phone opens on real data. `useAction` wraps button actions.
* `src/api.ts` is the fetch wrapper; it adds the token from `?token=` or localStorage.
* Pages and cards:
  * `Today.tsx` composes Today from cards such as `TravelCard`, `MoveInCard`,
    `ArrivingCard`, `VitalRings`, `HudRings` and `RoomsStrip`.
  * `Sections.tsx` gives pages collapsible sections (`openSection(tab, key)`).
  * `Ambient.tsx` is the wall display, and `Orb.tsx` holds the orb and the `LeafMark`.
  * `Toasts.tsx` exports `toast()` and listens for `basil:toast`.
  * `CommandPalette.tsx` opens with Ctrl K or `/`.
  * `Icon.tsx` is the icon set; new icons go there.
* Styles: `src/index.css` defines the theme colors (`ink`, `panel`, `raised`, `edge`,
  `text`, `dim`, `faint`, `glow`, `warn`, `bad`) and the shared classes (`deck-card`,
  `title`, `btn`, `btn-primary`, `btn-ghost`, `chip`, `chip-glow`). Reuse them so new
  work matches.
* Checks: `npx tsc --noEmit -p .`, then `npm run build`. `npm test` runs
  `tests/lib.test.ts`, which covers the helpers in `src/lib.ts`.

## Admin changes and Remote Desktop (`pcadmin.py`, `scripts/admin/`)

* Basil runs without admin rights. `pc_admin` covers a fixed list of admin changes: restart the audio stack or one of
  ten named services, sleep / screen-off / lid / hibernate, Windows Update (scan or install, never a restart),
  Defender definitions, reset the Bluetooth adapter or one sound device, and Remote Desktop on (tailnet only, NLA)
  or off. Each call only makes a pending action on the confirmation gate (kind `pc_admin`, pushed to the phone as
  "Confirm…"); it is person only, held after any outside content in the turn, and out of reach of skills and staff.
* After the user's yes, `AdminHelper.execute` writes `C:\ProgramData\BasilAdmin\inbox\<id>.json` and runs
  `schtasks /Run /TN \Basil\AdminHelper`. The task runs `C:\Program Files\BasilAdmin\basil-admin-helper.ps1` as
  SYSTEM: it re-checks the request against its own list, does the one action, and writes `results\<id>.json` plus a
  line in `audit.jsonl`. Basil waits up to 15 s for the result; longer jobs (Windows updates) go to a background watch
  that tells the user through the notifier when they finish.
* `scripts/admin/setup-admin-helper.ps1` is the one-time setup (one UAC prompt the user answers): files and ACLs, the task
  (no trigger; the user's account may run it, not change it), Remote Desktop for the tailnet, and a self-test through the
  same path Basil uses. `-Uninstall` removes it all and turns Remote Desktop off.
* Garlic (`cos/securitywatch.py`): `check_rdp` passes Remote Desktop when it's off or reachable only from tailnet
  addresses with NLA, and flags anything wider; `check_admin_helper` matches the helper's audit log against the ids
  Basil sent, and checks the script's hash, its owners and writers, and the task's action.
* Back to the desk screen after Remote Desktop: `\Basil\ConsoleReturn` runs the helper with `-Mode console_return`
  as SYSTEM on event 24 (session disconnected) in TerminalServices-LocalSessionManager/Operational. Basil can't start
  it, and its Queue policy runs one instance at a time.
  * The helper waits 4 s, then reads `qwinsta` every 2 s for up to a minute (`Get-ConsoleReturnPlan`). It acts only
    when three readings in a row agree that the user's session is disconnected, no other account or connection is around,
    and the console is at the sign-in screen. The newest event 24 for that session must also show a Remote Desktop
    address, not LOCAL.
  * It then runs `tscon <id> /dest:console` and starts `\Basil\LockScreen` (the user's interactive token; `rundll32
    user32.dll,LockWorkStation`; tried once before the move and up to twice after). It confirms the lock by LogonUI
    in that session; if that fails it runs `tsdiscon` and switches itself off.
  * State lives in `C:\ProgramData\BasilAdmin\console-return.json` (runs in the last hour, `disabled`, `last`).
    Attempts go to `audit.jsonl` with origin `event`, six an hour at most. `-DryRun` judges the live table and
    changes nothing.
  * Basil's side: `AdminHelper.console_return()` reports it in `pc_admin_status`, and Garlic's
    `check_console_return` checks both tasks, the limit, and the switch-off.
  * The PC mic reopens on its own once the session is back on a screen (`voice/local_mic.py`'s watch).
* Outbound map (`outbound.py`): `install()` (on `Basil.start`) wraps `aiohttp.ClientSession.__init__` once so every
  session gets a trace hook that records the request's host (never path, query or body), first/last seen, count and
  the Basil module that opened the session; saved under `outbound.hosts`. `/api/outbound` and the `outbound_map` tool
  read it; Garlic's `check_outbound` flags an outside host not seen at the last sweep (once), except page and price
  watches. Claude's calls (httpx via the Anthropic SDK) aren't covered.

## Roadmap and overnight runs (`roadmap.py`, `scripts/`)

* `BACKLOG.md` is the plan. `roadmap.py` parses it (numbered sections; items with a kind,
  effort, when and stars) for Basil → Roadmap, where the user stars what he wants next. Stars
  live in the settings table, not the file.
* `pick_next` sets the overnight order: The user's stars, a research round after every three
  builds, then NOW → DEC → Q1 → LATER. Items that failed twice, or say "(needs the user: …)",
  wait for him. `scripts/next_task.py` prints the pick.
* `unblock.py` lists those waits (and needs-you requests) for the "Waiting on you" card in Basil → Roadmap. The user's
  answer (`POST /api/unblock`) replaces the mark in `BACKLOG.md` and stars the item, or queues the request again.
  No Basil tool or voice path writes it: the builder reads that file as instructions.
* `cos/petition.py` (school board card → "check a page", `POST /api/candidacy/petition-check`): one vision read of
  a nomination page, then plain rules for the lines to fix. The photo and signer details are never saved or
  returned; adding the count to the signature tracker is a separate tap.
* Signature walk (`/?walk`; `hud/src/walk.ts`, `components/WalkScreen.tsx`, `POST /api/candidacy/walk`): the
  doorstep counter. Taps are stored on the phone first; each walk session syncs its running total and a revision
  into one tracker sheet, so resends count once and a sheet removed on the card stays removed. The page keeps its
  own offline copy in the `basil-walk` cache, which `sw.js` serves with no signal (no API data is cached there).
* `cos/walkthrough.py` (Home → Move-in, `/api/house/walkthrough`): a photo of an appliance label or meter is read
  once and shown as a proposal; saving files the label in the house manual (and an empty House fact) or keeps the
  meter reading, the first per meter being the day-one reading bills are compared with. No photo kept, no model tool.
* `cos/morningplan.py` (Today from 5 PM, the evening look-ahead, `/api/leaveby` `plan`): an early first event counted
  back to wake-up from step lengths the user says ("my shower takes 15 minutes") and `cos/leaveby.py` drive times; no taught
  step, no plan. `cos/bedtime.py` uses its wake-up so the two agree. Sample calendars are never planned.
* `cos/mailvoice.py` ("learn how I write"; turns about writing mail): greeting, sign-off, length, exclamation and
  contraction counts from his sent mail's own words (quotes and forwards cut), closed lists only, no message text
  stored; relearned monthly, no model call.
* `cos/subscriptions.py` ("what subscriptions do I have", the `subscriptions` tool): recurring charges from receipt
  mail by monthly or yearly rhythm or a stated renewal; merchant, amount and dates only. Non-monthly renewals go on
  key dates once. Real Gmail only; utilities stay in `cos/bills.py`.
* `cos/opmanual.py` (Basil → How I work, `/api/opmanual`): The user's operating manual, his own lines in five sections
  plus what focus history shows; only the user adds or removes lines. The focus window, week plan and pre-mortem read it.
* `cos/lifegraph.py` (Basil → Links, `/api/lifegraph`): people, clients, missions, open loops and decisions linked,
  built fresh and read-only on each ask. With no `q` it offers the most-linked people and missions, never a client.
* `brain/localeval.py` (Systems → Local quality gate): the local model graded on the user's real tool-free questions
  against Claude's logged replies (no Claude call). Runs nightly at 2 AM when plugged in, with 6 GB free and the
  local model answering; also by the Run button or the `local_quality_gate` tool.
* `cos/waiting.py` (Tasks → Waiting, `/api/waiting`): what others owe the user, beside the "they owe you" loops. New
  real mail (through `MailWatch.also`) marks a match arrived; arrivals and passed dates are each said once.
  "What am I waiting on?" is an instant command. No model tool.
* The HUD build aliases Basil's JSX imports to an ES re-export (`hud/scripts/jsxdirect.mjs`), which keeps about
  36 KB of wrapper calls out of the bundle.
* Each run:
  1. Takes `scripts/run_lock.py`, so two runs never overlap.
  2. Snapshots the code with `scripts/snapshot.py` before each item. A snapshot leaves
     out .env, credentials and data; `--restore` rolls back.
  3. Logs each item to `CHANGELOG_AUTO.md` with a heading that Basil → Roadmap shows
     as "Latest work".
* The user → Basil → Claude Code (`claude_inbox.py`, `tools/claude_code.py`, `scripts/claude_inbox.py`). "Basil, tell
  Claude to …" (voice or chat) calls `claude_code_request`, which only makes a pending action on the confirmation
  gate. Basil reads it back in one sentence. The user's yes, in a later message (`claude_code_confirm`, "go ahead" by
  voice, or Confirm in the HUD), writes one JSON file to `data/claude_requests/`. `next_task.py` prints queued
  requests as `[REQUEST]` items ahead of everything, the vision round included. The builder claims a request
  (`claude_inbox.py start`), builds it under the usual protocol, logs it with the request id in the heading and
  closes it (`done` / `failed` / `needs-you` with a sentence for the user). A request that touches an area marked off
  limits goes on `hold`: it leaves tonight's queue, comes back the next night, and Basil tells the user why. If a run
  forgets to close it, the changelog entry does. Three runs that don't finish send it back to the user. `ClaudeWatch` checks every minute and tells the user once,
  through the notifier (so quiet hours hold it): what changed, and that it's in `CHANGELOG_AUTO.md`. Person only;
  after outside content, only when the user's own words name Claude; out of reach of skills and staff.
* Daytime runs (`claude_runner.py`, `scripts/claude_run.py`, Nov 28). From 5:40 AM to 9 PM, `DaytimeRuns` (on the user's
  yes, and in each `ClaudeWatch` round) starts `scripts/claude_run.py run <id>` detached, so it outlives the restart a
  run may do. It takes the overnight run lock, so it never overlaps a builder run, and claims the request. Then it runs
  `claude -p` in the repo with the builder's brief on stdin, JSON output and `--permission-prompts none`, in the mode
  The user chose (`BASIL_CLAUDE_DAYTIME_MODE`, his pick "auto"; `bypassPermissions` is refused in code), with a clean
  environment: none of Basil's keys, and no Claude variables from the desktop app. The CLI is the desktop app's
  bundled copy, looked up fresh each time; the user signed it in once with `scripts/claude_run.py login`, and
  `claude_run.py check` proves the path. The limit is one hour. A request the run leaves open is closed from what
  happened: its changelog entry, needs-you on a refused permission, failed on an error. Each run leaves a record in
  `data/claude_requests/runs/`. Daytime runs are off when Basil is built for tests.
* The morning side: `Roadmap.overnight()` feeds Today's "New since last night" card. It
  holds one entry per item (its latest result), ordered by the user's stars, then the ★s on the
  line, then L effort. Each entry's `about` is its newest summary that describes the thing
  rather than a slice. Partials that built nothing ("Not started", "Waiting on you",
  "Snapshot: none") become a `waiting` footnote. `hud/src/components/Debrief.tsx` (pure
  logic in `hud/src/debrief.ts`) shows the full-screen walkthrough once per device after
  5 AM, never on a wall display. `Roadmap.debrief_line()` is the spoken version for "what
  did you build last night?", answered in the voice fast path (`app.protocol_runner`) with
  no model call.
* Feature flags (`flags.py`): a new overnight feature adds its item id to `SWITCHES` (what turning it off
  does, and the API prefixes it gates). The morning reveal and New since last night show a "Turn off" chip for
  it (`FlagSwitch.tsx`, `useFlags`), and the HUD hides the feature while it's off. Off never deletes data
  or touches a safety gate. Settings and data inventory live in `switchboard.py` (Basil → Settings) and
  `keep.py` (Basil → Memory → What I keep, delete-by-kind on two taps, HUD routes only).
* `relative_days.shift_relative` keeps day words true. An email summary or an added plan
  step written Thursday as "tomorrow's flight" reads "today's flight" on Friday;
  `InboxAgent._row` and `FreshStart.items` apply it.

## Data on disk

| Path                      | What                                  | In git |
|---------------------------|---------------------------------------|--------|
| `data/basil.db`           | memories, tasks, mind map, health, sessions | no |
| `data/seed_profile.yaml`  | your profile (personal)               | no     |
| `data/mindmap_seed.json`  | your board export (personal)          | no     |
| `data/skills/`            | skills and their approvals            | no     |
| `data/workspace/`         | files and notes Basil can read/write  | no     |
| `.env`, `config/*.json`   | keys, tokens, device maps             | no (examples are) |

## Tests

`tests/` (pytest, asyncio auto mode) covers every module: the brain loop against a
scripted fake client, the gate, the sandbox, both HAL sides with fake HTTP, vision with
generated JPEGs, voice with synthetic audio, MCP against a fake stdio server, the server's
REST and WebSocket routes, the CLI, and the mind map. `hud/tests` covers the HUD's layout
and formatting helpers. The clock is frozen, so tests don't depend on the time of day.
