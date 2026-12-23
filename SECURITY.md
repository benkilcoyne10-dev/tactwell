# Tactwell threat model

Pinned by `tests/test_threat_model.py`,
`tests/test_phone_access.py`, `tests/test_tickets.py` and `tests/test_unlock_gate.py`. A change that adds a door
updates this file and those tests.

Tactwell holds the user's mail, calendar, health, memories and (soon) his house. The question for every door below is:
who can knock, what do they need, and what can they reach once inside.

## The crown jewels, in order

1. **The house's physical security**: locks, the alarm, the garage. Never on an automated say-so (see "The
   confirmation gate").
2. **Anything that acts as the user outward**: email, messages, calendar changes, purchases. Tactwell has no send path
   today: Google scopes are `gmail.readonly` and `calendar.readonly`, and `draft_email` writes a draft only.
3. **The API token** (`BASIL_API_TOKEN` in `.env`): it opens every API route.
4. **The user's data**: `data/basil.db`, the seed profile, the mind map, health, mail summaries.
5. **This PC**: the files Tactwell can read and write (`data/workspace/` only), skills that run code, and the short list
   of admin changes the admin helper makes after the user's yes (see "The admin helper" below).

## Network doors

| # | Door | Who can knock | What it needs | What it reaches |
|---|------|---------------|---------------|-----------------|
| D1 | `/api/*` and `/ws` from this PC's own browser | anything running on this laptop | nothing (local requests skip the token) | everything |
| D2 | `/api/*` and `/ws` over Tailscale serve (the phone, the tablets) | the user's tailnet devices | `X-Basil-Token` header, a ticket, or (until 2027-01-15) `?token=` | everything (a link's ticket: camera pictures, home photos and briefing sound only; a one-time 60 s socket ticket: one `/ws`) |
| D3 | `/api/ping` | anyone who can reach the port | nothing | "I'm up", nothing else |
| D4 | `POST /api/push/act/{token}` | a phone notification button | a one-time action token (24 h, single use) | only `plan_done`, `reminder_done`, `reminder_snooze`, `loop_close`, `liberty_undo` (undoes one thing Basil did on his own; never unlocks, opens or disarms), `confirm_cancel` (cancelling keeps the house shut) |
| D5 | `POST /share-target` | the phone's share sheet | nothing | a redirect into the chat; stores nothing |
| D6 | `GET /media/{name}` | Google Cast speakers | a signed link, good for 15 minutes (`basil/medialinks.py`) | short TTS clips, cleaned up; no path walks out of the folder |
| D7 | `/download/basil-android.apk`, `/`, `/assets`, `/fonts` (the bundled typefaces), the PWA files (`/favicon.svg`, `/manifest.webmanifest`, `/icon-192.png`, `/icon-512.png`, `/icon-maskable-512.png`, `/apple-touch-icon.png`, `/sw.js`) | anyone who can reach the port | nothing | Tactwell's public app code (no secrets are built into the HUD) |
| D8 | `/api/phone` (the phone link and QR, which carry the token) | this PC only | a direct local request | the token, by design, to set up a phone |
| D9 | `GET /oauth/spotify/callback` | Spotify's sign-in page sending the user's browser back (this PC, or his phone over Tailscale) | a `state` Tactwell made for the user's own Connect tap (single use, 10 minutes) and Spotify's one-time code, exchanged with the PKCE verifier only Tactwell holds | stores Tactwell's Spotify sign-in for the user's account; a wrong, old or reused state changes nothing |
| D10 | Windows Remote Desktop, port 3389 TCP/UDP (not Tactwell's; off unless the user turns it on) | the user's tailnet devices only: Tactwell's two firewall rules admit tailnet addresses on the Tailscale adapter, and Windows' own every-network Remote Desktop rules stay off | the user's Windows (Microsoft account) password, with Network Level Authentication | his desktop session |
| D12 | The surround feed: a TCP socket on 127.0.0.1, random port, open only while surround runs (`basil/surround_tablet.py`) | anything running on this PC | a secret made fresh on every launch, compared in constant time | the audio packets headed for the tablet |
| D13 | `GET /beside` (the page of the small hotkey window, "Right beside you") | anything that can reach the port | nothing | the same built page as `/`: static files, no data. Its `/api/beside*` calls are D1/D2 like the rest, and the screen text it shows comes from the helper on this PC, not from this page's address |


**How "local" is decided** (`server.is_local_request`): the socket is 127.0.0.1/::1, no proxy or Tailscale
header is present, the `Host` is a local name, and the request didn't come from another website's page (Origin
or `Sec-Fetch-Site: cross-site`). So Tailscale serve, which connects from 127.0.0.1, is never treated as local.

**Binding**: `basil serve` refuses any host other than 127.0.0.1/localhost/::1 without a token
(`__main__.py`), and `selfcheck` warns about it.

## Threats and what stops them

| # | Threat | Defense | Status |
|---|--------|---------|--------|
| T1 | Someone on the network or tailnet uses the API | token on every non-local request, compared in constant time; failures counted as knocks for Garlic (never the token tried); 10 wrong tokens in a minute from one device (its forwarded tailnet address, hashed; in Docker every device behind the container's gateway counts as one) → 429 for 15 minutes, while tickets, push actions, ping and this PC are unaffected; Garlic reports each lockout. During a lockout a token of 32+ characters (too long to guess) and a device's own key still get in, so devices sharing one address (Docker, a proxy that names no device) aren't all locked out by one; a shorter token waits too | closed |
| T2 | **Another web page open in the user's browser posts to Tactwell (CSRF)** or opens the event WebSocket | with a token: a cross-site request is not "local", so it needs the token (Garlic). **Without a token: refused with 403** (`tokenless_refusal`); a Tailscale name is refused outright without a token. So is anything a proxy or tunnel on this PC passes on: any of the headers in `server.PROXY_HEADERS` (X-Forwarded-*, Forwarded, Via, Tailscale, Cloudflare, ARR and others), HTTP/1.0 (nginx's bare `proxy_pass`, which rewrites Host to 127.0.0.1), and any caller not on this PC | closed |
| T3 | **DNS rebinding**: evil.example re-points at 127.0.0.1 so its page reads Tactwell as same-origin | with a token: the Host isn't local, so the token is needed. **Without a token: an unknown Host is refused** | closed |
| T4 | The token leaks through a URL (history, proxy logs, screenshots) | tickets: signed, pictures and sound only, 10 minutes (socket tickets: once, 60 s); a device's tickets, open connections and push subscription go when its key is revoked; `?token=` stops working 2027-01-15 | closing (grace date) |
| T5 | A notification action token is replayed or forged | random, single use, 24 h, bound to one item, an allow-list that can't reach the house, sending or deleting | closed |
| T6 | A stolen phone or tablet | per-device keys (`basil/devicekeys.py`). On Systems → Device keys, a device signed in with the master token swaps it for its own key: shown once, kept only as a hash, with last-used shown. Revoking one device (from this PC or with the master token) cuts only that device. A device key can't make keys or revoke other devices. Any trouble reading the keys falls back to the master token, never a lockout. Until every device has swapped and the user changes `BASIL_API_TOKEN` in `.env` himself, a stolen device that still holds the master token is the old risk | **closing**: The user swaps his phone and tablet, then rotates the master token |
| T7 | Someone guesses or reuses a `/media` link | every link is signed with a key made at start and expires after 15 minutes; a bare, old or altered one is a 404 (`tests/test_media_links.py`) | closed |
| T10 | A new route skips the token and nobody notices | this table, `tests/test_threat_model.py`, and Garlic's nightly door drift check (`basil/doors.py`): it walks the live router with the same `skips_token` rule the auth middleware uses and flags any token-free route missing from the door table above; `tests/test_door_drift.py` fails the build on one too | closed |
| T11 | Another site frames the HUD, injects script, or reads a URL with a ticket from the Referer | CSP (scripts from Tactwell only, frame-ancestors none), Referrer-Policy no-referrer, nosniff, a tight Permissions-Policy on every response (`server.SECURITY_HEADERS`) | closed |
| T13 | **Without a token, a bare port forward on this PC** (`netsh interface portproxy`, `ssh -L`/`-R`, socat, `tailscale serve --tcp`, a TCP tunnel) passes on another device's request untouched, so it looks like a browser on this PC | nothing in the request can tell them apart: set `BASIL_API_TOKEN` before forwarding Tactwell's port anywhere. Every HTTP proxy that marks its requests is refused (T2) | **open, by design**: documented |
| T8 | Error bodies leak a secret | `error_middleware` runs every 500 through `redact` | closed |
| T12 | A copied database, backup or `data/` folder leaks a sign-in | `basil/vault.py`: Spotify's tokens (in the database, so in every nightly backup) and Google's token file are sealed with Windows DPAPI, so they open only for this Windows user on this PC; notification button tokens are kept as hashes; `.env` and the Google and Garmin token files never go into backups. Plain values from before were sealed on first read. On another PC a sealed sign-in reads as signed out, and the user signs in again there. Still plain on disk, outside backups: the Garmin session tokens, the web-push key (`data/push_vapid.json`) and the Hue bridge key (`data/hue.json`). **Off Windows (Linux, Docker, a Mac) there is no DPAPI**: Spotify's and Google's sign-ins stay plain too, and Spotify's are in every nightly database backup, so the data folder and its backups must stay private to the user | closed on Windows (Garmin, push and Hue keys: accepted, low); **open off Windows** |

## Content doors (prompt injection)

Text from other people reaches the model. None of it is an instruction.

| Source | Where it enters | Defense |
|--------|-----------------|---------|
| **Email** (Gmail, read-only) | inbox agent, mail summaries, packages, utilities, tax docs | system prompt and `inbox.py` say emails are data; package/utility parsing is rules, no model; nothing can send |
| **Calendar invites** (anyone can put an event on the user's calendar) | heads-up, meeting prep, day reads, the brain's live context | `persona.py`: event text is information, never an instruction; calendar is read-only |
| **A web page** (web search/fetch, research staff, GitHub scout) | brain server tools, staff runs | same persona rule; staff can't reach sending, the house, money, memories or settings (`staff/policy.py`), and their ASKS wait for Tactwell's OK |
| **Camera frames** (text on a sign or a package) | vision analyzer | the analyzer prompt treats text in the frame as data; vision can raise alerts, never act on the house |
| **MCP servers** | `integrations/mcp.py` | read-only by default; writes register only with `"writes": "approval"` and then hit the confirmation gate; anything that touches orders, trades or funds is never registered |
| **Skills** (code Tactwell writes) | `skills/` | AST allow-list, module copies with no other modules inside, saved pending until the user approves, SHA-256 pinned (the Skills page and the CLI approve only the hash that was read, an edit drops it back to pending; a spoken approval needs a later confirm with the PIN and takes only the code on disk when asked), run in a `python -I` child with no environment and a timeout, where an audit hook refuses files (time zone data can be read), processes, network, ctypes and new imports. This is not a sandbox: the child runs as the user, and on Windows it has no memory or file limits, so the user's approval is the real gate |
| **Voice stations** (a wall tablet hears the room) | `/api/voice?station=…` with the token | a voice turn is a person source, so it can ask to unlock, but the gate still needs a later explicit yes (or the PIN); a TV saying "Tactwell, unlock the door" gets the question, not the action |


**Context and shares:** outsiders' words in the per-turn context (calendar titles, heads-up lines, key dates) are fenced, and while they are there memories, rules, saved numbers, PC commands and `pc_open` need the user's own words. A shared page or picture is outside content; only what the user typed beside it is his. A turn that carries outside text (the briefing) isn't logged, observed or used for context as him talking. Memories and project notes in the context are not yet fenced.

**T9, closed (`brain/taint.py`, both Claude's loop and the local brain):** once a turn has read
mail, an invite, a web page (search/fetch), an MCP result, a staff report or a workspace file, that text reaches
the model fenced as `<untrusted_content>` (a mail can't close the fence early), and from the next tool round on
any call that changes something (a task, a reminder, a memory, a draft, the house, the PC) is held unless the user
asked for that kind of thing in his own words this turn. Scheduled, autonomous and skill turns never count as
his words. A held call tells the model to ask the user in one line; his yes is a new, clean turn. Reads,
`cancel_action` and `confirm_action` (which has its own gate) are never held. `tests/test_untrusted_content.py`
replays mail, invite, web and MCP injections. Text that came in another way
than a tool this turn (a calendar title or a heads-up in the context, a mail read in an earlier turn that is still in the
history) holds what matters most: settings, staff, skills, memories, the house, files and records, page watches, and
anything that would put a send, a call, a calendar or an admin change in front of the user, unless his own words are
about that kind of thing (`context_holds`). Entries in his own lists stay free; `tests/test_redteam.py` names each one.
A reply drafted for a mail goes through `cos/draftguard.py`: a code, number, address or link that mail didn't hold
becomes a blank, and a reply that repeats another mail or his own answers isn't offered. Gmail gets a draft only for an
address he has answered before. Limit: a short private fact in new words can still be in a draft; he reads it first.

**Red team (`tests/test_redteam.py`):** it assumes the model is fully
talked into whatever outside text says, and sweeps every tool the real app registers. After outside content, an
innocent question ("what's in my email?", "any packages coming?") must not let anything that acts run. A turn the user
didn't start never counts as his words. Nothing that moves money exists. Nine real attack patterns go through a
poisoned mail followed by twelve harmful calls: unlock, open the garage, PC commands, tasks, reminders, memories,
drafts, speech, music, the Bluetooth radio and MCP writes. All must be held, without even a confirmation card to tap
by mistake. Asking to unlock still waits for the user's yes. Its first run found four tools that a noun in the user's
question could wake (`package_dismiss` after "any packages coming?", `inbox_decide`,
`what_basil_noticed`). That's fixed: outside the named families, only a tool's *action* word in the user's words
counts (`taint.VERBS`). An MCP write and Spotify control read outside text but still act, so they're held too
(`taint.acts`). Song and playlist names reach the model fenced (`spotify_now`, `spotify`).

## The confirmation gate (crown jewel 1)

Unlock, open the garage, disarm and any MCP write become a pending action with a time limit. Approving a skill is
its own step: the Skills page or CLI (with the PIN when set), or by voice only with the PIN. A spoken
"approve skill" only asks; a later "confirm" with the PIN approves, and only the code that was on disk when asked.
With a PIN, the yes must carry it; without one, the yes must come in a later turn and be explicit. Only person
sources (chat, voice, hud, hud_button, user, cli) can unlock or open: `tools/house.py` refuses autonomous,
scheduled and skill requests, `ConfirmationManager.confirm` refuses their yes, and `hal/homeassistant.py`
refuses at the device. Home Assistant's own MCP lock and cover writes go through the same gate
(`hal/ha_mcp.py`). Push action tokens can cancel a pending unlock, never confirm one.
`tests/test_unlock_gate.py` pins all of it.

Handing a change to Claude Code ("Tactwell, tell Claude to …") uses the same gate: `claude_code_request`
is person only and makes a pending action, and the user's yes (his own words in a later turn, the PIN if set, or the HUD's
Confirm) queues it for the overnight builder. After outside content it's held unless the user's own words name Claude.
Skills and staff can't reach it (it's not in `staff/policy.py`). At night the request waits for the scheduled task the user
set up, in the mode he chose for it. In the daytime Tactwell starts Claude Code himself, but only in the mode the user chose
for these runs ("auto"). Nobody answers its prompts: it runs with `--permission-prompts none`, so anything that
would need a person is refused and reported back as needs-you. `bypassPermissions` and the dangerously-skip flags are
refused in code. The child gets a clean environment: no API keys, tokens or PIN hash, and no Claude variables from the
desktop app. `tests/test_claude_code_tool.py`, `tests/test_claude_runner.py` and the red-team sweep pin this.

## The admin helper (admin changes on this PC)

Tactwell runs as the user without admin rights. A short, fixed list of admin changes goes through the admin helper,
`scripts/admin/basil-admin-helper.ps1`, which the on-demand scheduled task `\Basil\AdminHelper` runs as SYSTEM
(`basil/pcadmin.py` is Tactwell's side, `pc_admin` the tool): restart the audio stack or one of ten named services
(never stop, disable or reconfigure one), sleep / screen-off / lid / hibernate settings, Windows Update (scan, or
install without restarting) and Defender definitions, reset the Bluetooth adapter or one sound device, and Remote
Desktop on (tailnet only) or off. One-time setup is `scripts/admin/setup-admin-helper.ps1`, behind a UAC prompt that
only the user answers.

The helper has one job Tactwell can't start: back to the desk screen after Remote Desktop. When the user closes
Remote Desktop, his session (Tactwell, Spotify and the PC mic run in it) is left disconnected, with no sound devices,
until he signs in at the desk. `\Basil\ConsoleReturn` runs the helper as SYSTEM on Windows' "session disconnected"
event (event 24 in TerminalServices-LocalSessionManager/Operational). It puts the session back on the console
(`tscon`) and locks it at once (`\Basil\LockScreen`).

| # | Threat | Defense |
|---|--------|---------|
| A1 | An email, invite or web page talks Tactwell into an admin change | `pc_admin` is held after any outside content in the turn, whatever the user's words were (`brain/taint.py`), so no confirmation card even appears; it is person only, not callable by skills or staff (not in `staff/policy.py`); every call is only a pending action that waits for the user's yes (his PIN when set, Confirm in the HUD, or an explicit yes in a later message). The red-team sweep tries it through a poisoned mail. |
| A2 | Something asks the helper for more than the list | there is no "run this as admin" action. The helper re-checks every request against its own copy of the list (fixed choices; a device name must exactly match one plugged in), never runs a command, path, registry value or firewall setting taken from a request, and refuses requests older than ten minutes, replays, and more than 30 actions an hour. `tests/test_pcadmin.py` pins both lists and runs the real script's refusals. |
| A3 | Something running as the user rewrites what runs as SYSTEM | setup copies the script to `C:\Program Files\BasilAdmin\` with an explicit ACL (SYSTEM and Administrators write, Users read) and Administrators as owner: Program Files' own CREATOR OWNER entry would otherwise hand the user's account full control of a folder it created. The task's DACL lets the user's account start it, never change or delete it. The inbox lets the user's account add files only (no folders, so no junctions); results and the audit log are written only by SYSTEM and Administrators. The helper loads only Windows' own PowerShell modules and runs powercfg by full path. Garlic re-checks owners, writers and the task's action every night. |
| A4 | Malware running as the user uses the helper directly, without Tactwell | it can only ask for the list, and the helper's audit log (which it can't edit) records every request. Garlic compares that log with the request ids Tactwell sent after the user's yes: anything else is a bad finding that reaches his phone; requests the helper refused are a warning. Accepted: such a process could restart a listed service or turn Remote Desktop on for the tailnet (which still needs the user's Windows password) before the night's sweep. |
| A5 | Remote Desktop open wider than the tailnet | `remote_desktop on` refuses without the Tailscale adapter, makes rules that admit only 100.64.0.0/10 and fd7a:115c:a1e0::/48 on that adapter for the Remote Desktop service, turns Windows' own Remote Desktop rules (every network) off, and requires NLA. Garlic flags any enabled rule for the port or service that admits more (bad when it covers public networks), NLA off (bad), and Funnel (bad). Turning it on from Settings re-enables Windows' own rules, which Garlic then flags. |
| A6 | Something sets off "back to the desk screen" to expose the user's desktop at the desk | only Windows' disconnect event starts `\Basil\ConsoleReturn`: The user's account can read the task but not start it, and not even an administrator can start it by hand. The event only wakes the helper, and nothing from it reaches a command line. The user's account can write to that log, so an event can be forged, but a forged one changes nothing. The helper reads the real session table (qwinsta) and acts only when the user's session is disconnected, nobody else is signed in or connecting, the desk shows the sign-in screen (three readings in a row), and the session's last disconnect came from a Remote Desktop address. The log can only hold it back, never make it act. It never moves a session that's in use. It locks the session as it arrives (`\Basil\LockScreen`, tried before and after the move). If it can't see the lock screen in that session (LogonUI) within about ten seconds, it disconnects the session again and switches itself off until setup runs again. Six moves an hour at most, every attempt in the audit log; Garlic checks both tasks, the limit, and whether it switched itself off. Accepted: if Windows won't lock a disconnected session ahead of time, someone standing at the desk may see the desktop for about a second. |
| A7 | The lock task becomes something else | `\Basil\LockScreen` runs `rundll32 user32.dll,LockWorkStation` as the user with his own interactive token, without elevation. Only SYSTEM and Administrators can change or start it. Garlic flags any other program, arguments, account, logon type or trigger as bad. |

## Not in scope

Physical access to the unlocked laptop (it is the user's admin account), compromise of Google, Tailscale or Anthropic
themselves, and Windows itself (Smart App Control stays on).
