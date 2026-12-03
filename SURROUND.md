# Surround sound: design note (Nov 29, 2026)

"Basil, surround sound on": what the Edifier plays (Spotify, Basil's announcements) also comes out of DUMMY's
laptop speakers and the LG monitor, at the same moment. "Surround off": back to the Edifier alone.

The EMEET stays out by default. It's DUMMY's conversation device: Basil's replies, the "hey basil" tone and Phone
Link calls all play on it, so music there would sit under every one of them, and the laptop and the LG already cover
the desk (the audio session, Nov 29, from the user's Nov 28 layout). The user can add it with a trim (`enabled`).

**"Basil, gaming mode on"** is surround at the desk without the EMEET (the user, Nov 30: it sounded delayed) and without
downstairs. **"Gaming mode off"** puts back how things were before.
**"Basil, homework mode"** is the same speakers plus your homework mix (calm picks from Liked Songs) on the Edifier; "homework mode off" puts them back.

## The pick: a relay inside Basil (built)

| | **Basil relay** (built today) | **Voicemeeter** (not installed) |
|---|---|---|
| Install | Nothing. Windows' own audio engine (WASAPI) through Python's ctypes | A download and a driver install (needs the user's yes), then a reboot |
| Spotify | Untouched: it keeps playing on the Edifier. The relay only listens (loopback) | Spotify has to move onto a virtual cable first |
| If it fails | The relay stops. The Edifier plays as it always did | Silence everywhere until Voicemeeter is fixed |
| Lining up | Per speaker: its queue (read live), Windows' processing (measured at open with an inaudible −80 dBFS marker) and the Edifier's Bluetooth delay (measured from the music, no tone) | A delay per output, set by hand, no measuring |
| Hours later | Each speaker's clock is followed (rate bent ≤0.2%, inaudible): stays within ~1 ms | Its own resampling |
| Smart App Control | Nothing new to load: system DLLs only | New drivers and an app to approve |
| The tablet | The same stream over the network, to its EMEET (built, below) | Can't reach it |

Voicemeeter stays the fallback if the relay's sound ever isn't good enough. It needs the user's OK to download.

## How it works

1. `basil/surround.py`, inside Basil: the switch (setting `surround.on`, kept across restarts), the phrases, the
   `surround` tool, and which speaker is which. Only the user turns it on or off.
2. `basil/surround_relay.py`, its own process, so a sound-device fault can't take Basil down. It listens to the
   Edifier's loopback and writes to the other speakers, each held back by (Edifier delay − its own delay).
3. `basil/wasapi.py`: endpoints, loopback, render and volume through ctypes, read-only toward Windows. It never
   sets a volume, a mute or the default device.

Announcements already go to the Edifier, so they reach every speaker for free. Basil's answers at the desk stay on
the EMEET. Nothing dips or pauses Spotify, and surround fades in over 1.5 s and out over 0.3 s.

**Speakers come and go.** The LG's sound device disappears whenever DUMMY's display sleeps (5 min idle on AC). When a
speaker disappears or stops taking sound, it's dropped quietly and the others don't skip. Windows' speaker list is
read every 5 s, and the speaker rejoins when it's back: calibrated, faded in and in line. Finding and opening speakers
happens on a helper thread, so a slow wake-up never holds up the speakers already playing. The Edifier is only ever
listened to, so nothing on the relay's side can stop or stall it.

## Delays and levels

- **Windows' processing per speaker:** measured each time a speaker opens. On DUMMY: EMEET 27.1 ms, laptop ~44–48
  ms, LG ~0 ms. A display's link can swallow the first marker, so there's a second try.
- **Edifier Bluetooth delay, measured Nov 29 with music: 330–340 ms** to the desk. The room gives two arrivals ~10–17
  ms apart (direct and a reflection), so runs land on one or the other. Saved: 340.0 ms (15:00). Don't measure through
  the EMEET's mic: its on-board processing adds ~157 ms (494.9 ms vs ~338 ms on the array, same song, same desk).
- **"Basil, line up the speakers"** times them all by ear from what's playing, with surround on or off:
  1. The desk speakers go quiet for 8 s while the laptop's mics listen to the Edifier (four parts that must agree).
  2. Each unmuted speaker plays alone for ~6 s, 6 dB softer and as early as it can, so its arrival and the Edifier's
     land apart. Its own stream comes back through its loopback, so the mic's own delay cancels.
  3. Each speaker's trim is saved, and Basil says what it found ("…the LG monitor (its own delay: 111 ms) is now in
     step with it. I couldn't time the laptop speakers (muted in Windows)."). A speaker the mic can't hear is left
     alone.
- **Each speaker's own hardware delay:** USB 4 ms, laptop 2 ms, monitor 25 ms (defaults). **The user's LG measured 112
  ms** (it holds its audio back to match its picture), so its trim is −86 ms. With that, the desk mic heard the LG
  and the Edifier land within ~4 ms (it would have been 43 ms early).
- **Levels:** laptop 0, monitor 0 (the EMEET, if the user adds it, −6 dB since it's right at the desk). Every speaker
  follows the Edifier's volume and mute: the Edifier uses Bluetooth absolute volume, so the loopback copy is at full
  scale.
- **The user's trims:** per speaker, `surround` tool `trim` (gain_db, delay_ms, enabled).

Verified silently on DUMMY, before the EMEET was taken out: the laptop speakers (muted) were relayed to the EMEET at
−60 dB. The copy landed 199.8 ms
behind against a 196 ms target, so 3.8 ms off. That's the single-shot calibration's phase error, and well inside what
the ear fuses.

## The tablet station's EMEET downstairs (built Nov 29, live since 16:00, app 1.14)

The user, Nov 29 15:08: "Add the tablets emeet not the tablet itself." With surround on, the song also plays on the
tablet station's EMEET Luna in the living room, in step with the Edifier. "Surround off" stops it. It never plays
with surround off, and never from the tablet's own speaker.

The tablet's EMEET is paired to the tablet alone, so the sound goes over the network:

1. **The relay's feed** (`basil/surround_tablet.py`, `TabletFeed`, inside the relay process). Every packet the relay
   hears from the Edifier also goes to a socket on 127.0.0.1, stamped with its place on the Edifier's timeline and
   its capture time (QPC). Only Basil can open it: the relay's config carries a fresh secret on every launch. Each
   connection has its own sender thread and keeps only the newest second, so a slow network can't stall the
   speakers on DUMMY. Digital silence goes as its length alone.
2. **Basil's two routes** (`add_routes`, registered at the end of `server.create_app`; both under /api, so the token
   check applies and the tablet signs in with its own device key):
   - `GET /api/surround/tablet?station=tablet`: one long-lived request. With surround on it passes the feed
     through; with it off it sends a 13-byte heartbeat every 2 s and waits. Nothing is polled.
   - `POST /api/surround/clock`: DUMMY's clock for the app's offset. The app's report on itself rides on it.
3. **The app** (`C:\Users\user\basil-phone`, `SurroundPlayer.java` and `SurroundTiming.java`, station mode only).
   It keeps the fastest of a few clock round trips and plays each sample at capture time + the Edifier's delay +
   The user's trim, less its own output delay (`AudioTrack.getTimestamp`, plus 45 ms assumed for the call link and the
   EMEET). It stays in line like the relay does: the read rate bends up to 0.2%, and past 60 ms it jumps with a
   quick dip. A speaker track exists only while there's something to play; 20 s after the Edifier goes quiet it's
   closed.

**It plays over the EMEET's call link (Bluetooth SCO), not A2DP.** The station holds that link open all the time to
hear "Hey Basil", and Bluetooth suspends A2DP on a device while its call link is up. So:
- The station's listening is untouched, and the EMEET's own echo canceller takes the music out of its mic (the
  mic read 2 of 32768 with a song playing on it, Nov 29).
- The music is mono and band-limited to 8 kHz, like a call. It's a speakerphone, so that suits it, but it isn't
  hi-fi. Hi-fi (A2DP) would mean dropping the call link while music plays: the station would stop hearing "Hey
  Basil" for as long as a song is on. That's the user's call (BACKLOG §21).
- The call link is quicker than the Edifier's A2DP, which is what leaves room for the network.

**The music's level downstairs.** It plays at the station's call volume (the same volume Basil's voice uses there),
boosted on the PC by up to 18 dB with a limiter (`surround_tablet.Leveller`: turned down at once before a peak could
clip, back up at 6 dB a second). The user's trim for the tablet sets the boost, up to +30 dB ("turn the tablet's surround
up"). The Edifier's volume isn't followed downstairs, only its mute: following it at 30% on top of 6 dB down made
the music barely audible (the user, Nov 29 21:13: "its running very weakly"). Spotify's own volume still counts, since
it's in the sound itself. While the user and Basil talk at the station it
dips by itself: to 30% while the user asks and Basil thinks, to 15% under Basil's voice and for the follow-up moment
(`SurroundTiming.duckFor`, from ListenService's status line). That's this station's own copy, so nothing dips on
the Edifier and Spotify isn't touched.

**Measured Nov 29, 16:07, a song on Spotify, the user talking to Basil at the desk:**

| | |
|---|---|
| Off the Edifier's timing, by the app's own measure | 0.5–1.6 ms |
| The tablet's own delay (queue 60 + Android ~50 + link and EMEET 45, assumed) | 153–157 ms |
| Packets reach the app after capture | 5–16 ms as a rule (mean 10); one stretch of 138 ms |
| Out of Basil's pass-through after capture (measured on DUMMY) | median 3 ms, 99% within 11 ms, most 29 ms |
| Sound in hand before a packet would be late | 121 ms at rest, 82 ms at the worst seen |
| Late packets, jumps, speaker underruns in the first minutes | 0, 0, 0 |
| One stall seen (16:08–16:09) | packets held 586 ms |

**A busy PC (Nov 29, 20:36–20:44, a game using about nine cores).** The relay ran at Windows' normal priority and its
packets fell behind. Now the relay runs ABOVE_NORMAL like Basil's own `serve`, and the thread feeding the tablet
joins the audio scheduler (live since 21:06). Side by side for 90 s with the game running, both read straight from
the feed: old p99 21 ms and worst 121 ms; new p99 5.7 ms and worst 9 ms. Through Basil, with the old relay, the same
90 s read p99 59 ms and worst 309 ms.

**Basil's own pauses.** The stream passes through Basil's event loop. With voice work going on, Basil took 60–110 ms
to answer a ping every 5–9 s (16:12–16:14), and the stream stalled by the same amount at the same moments. The
586 ms one fell while Basil was handling a desk clip. A pause shorter than what's in hand (about 120 ms) can't be
heard downstairs; a longer one is a short gap.

Two things found on the way:
- **The tablet's Wi-Fi naps.** Idle, it holds packets back up to ~100 ms (pings read 3–90 ms). The first song
  had 65 ms in hand. The app now keeps Wi-Fi in low-latency mode for as long as surround is on (121 ms in hand).
- **What can't be measured:** the last leg, from Android's timestamp to the EMEET's cone, is taken as 45 ms.
  Nothing upstairs can hear the living room, and the tablet's own mic is off-limits. If it sounds early or late
  against the Edifier from the stairs, the `surround` tool's `trim` moves it: speaker `tablet`, `delay_ms` (+
  plays it later).

**If sound arrives too late to play** (app 1.17):
- **A stall** is a gap in the music and nothing more, however often one comes. The app stays in step with the
  Edifier and the sound comes back in over 50 ms.
- **Sound that stays late for over 1.5 s** (a speaker path slower than the Edifier's, or a network that stays
  behind): the app plays that much later (up to 600 ms) instead of stuttering, and comes back into line once 20 s
  have passed with nothing late and more than 50 ms in hand.
- Before 1.17 a second stall within 30 s also played later: on Nov 30 08:07 that left it 503 ms behind. It came back
  only down to 100 ms in hand, which hi-fi rarely has, so part of the lag stayed until the stream restarted.
- The cost: on a rough network there are more short gaps, where 1.16 would have drifted behind.
- Rollback: `adb install -r -g -d basil\dist\android\basil-android-1.16.apk`.

Basil says "can't quite catch up" only past 50 ms: another room hides that much.

**"Line up the speakers"** leaves the tablet playing (the desk mic can't hear it), names it as out of reach, and
sends it the Edifier's new delay.

**Trims and names:** `surround` tool `trim` with speaker `tablet` ("downstairs", "the living room station", "the
tablet's EMEET" all work): `gain_db`, `delay_ms`, `enabled` (false leaves it out).

**Timing, and why it can't simply start earlier (the user, Nov 29 21:30: "i think the tablets a little slow").** What's
in hand for a network hiccup is the Edifier's 340 ms, less the app's own delay (about 190 ms measured at 21:34), less
the trip (about 10 ms). Starting 60 ms earlier was tried: within a minute the app reported packets arriving up to
108 ms too late, 2 gaps, and it fell back to playing 138 ms late. So the default is back to 0. To be earlier, the
app's own delay has to come down first (its 60 ms playback queue is the part Basil controls), which needs a new app
build.

**Without adb:** `GET http://127.0.0.1:8765/api/surround/report` on DUMMY shows what the app last said (route, its own
delay, how far off, `extra_ms` if it's playing later after stalls, gaps, underruns, whether it's dipped for a
conversation), and the same goes into basil.log every 30 s while it plays ("surround: the tablet says …").

**To check it over adb:** `adb logcat -s basil` shows `surround: on`, `surround: playing on EMEET OfficeCore Luna
(sco), its own delay 154 ms`, and every 30 s `surround: off by … ms, … ms in hand, packets … after capture, …`.
The station self-test (a 16 kHz WAV into the app's files) came back word for word with a song playing and with
none. To go back: `adb install -r -g basil\dist\android\basil-android-1.13.apk`.

## Downstairs in hi-fi (Nov 30, app 1.15; on by default)

**The user, Nov 30:** at 08:45 "what matters most is being in sync and BASIL communication", then briefly "Full quality,
behind", and after hearing it lag, **"Phone call it is"** (the current choice). Saved since 09:12: hi-fi off,
`delay_ms` -84: calculated to be in step (it assumes 45 ms for the Bluetooth leg). A 60 s soft test held within
0.5 ms of that target with no gaps and 17-37 ms in hand, and the station stayed listening. Not yet checked:
hearing the user over music, and 10 minutes of playback.

**09:16, by ear: "a beat behind."** The tablet was on its setting then (packets 5-32 ms after capture, no extra
delay), so the call link's own leg is far longer than the assumed 45 ms. Upstairs, re-measured from music on the raw
laptop mics at 09:18, arrives 291 ms after DUMMY sends it (256 at 07:00). With 32 ms in hand the tablet can start
only about 25 ms earlier, so no setting closes the gap. What would: the upstairs speakers waiting for downstairs
(not built; feasibility not checked).

The user, Nov 30: full quality downstairs is worth the tablet not hearing during music. Switch: the `surround` tool's
`trim` for the tablet with `hifi` ("downstairs in hi-fi on/off"). It plays a fixed 40 ms later than the Edifier
(`HIFI_DELAY_MS`). At first it was 100 ms: the music link's own delay measured 338 of the Edifier's 340 ms, 128 ms
of it Android's default buffer. App 1.16 caps that buffer at 60 ms (growing 20 ms if it ever runs dry).

- Basil sends `usage: "media"` in the feed, with the same 18 dB limited boost (6 dB was too quiet downstairs).
- While something audible plays on the Edifier, `ListenService` lets the call link go between conversations
  ("Music downstairs: not listening") and `SurroundPlayer` plays over the EMEET's music link (A2DP), never any
  non-Bluetooth speaker.
- 4 s after the Edifier goes quiet the call link comes back and the station listens again. Talk on the station's
  screen takes it back for 30 s.
- Measured with a 25 s test tune (Nov 30 06:01): playing downstairs 3 s after the tune began (those 3 s are
  missing downstairs), listening again 5 s after it ended. With no fixed delay it settled 89 ms late with one gap.
- Any sound on the Edifier, a short Basil reply included, takes the station off listening for it plus about 4 s.
- Rollback: `adb install -r -g -d basil\dist\android\basil-android-1.14.apk` (1.15 is kept there too).

## Downstairs on a USB cable (Nov 30 09:34, app 1.18)

The user plugged the downstairs EMEET into the tablet by USB-C. Android lists it as a USB speaker and mic (the tablet is
the host and powers it).

- The station uses the cable whenever it's there: it listens on the EMEET's USB mic and plays Basil's voice and
  surround on its USB speaker, all at once. So full quality and "Hey Basil" during music no longer exclude each
  other, and the hi-fi setting makes no difference on the cable. Bluetooth is the fallback when it's unplugged.
- Plugging in switches the tablet's Bluetooth music path off, so app 1.17 could not play surround with the cable in.
- **Delay:** -130 since 09:41 (-60 was heard as "still behind"). App 1.19 queues 30 ms on the cable instead of 60;
  at -60 with 1.18 the tablet had 65-79 ms in hand, so -130 should leave about 40 (not yet seen in playback). It is
  wrong for Bluetooth (40 in full quality, -84 on the call link), so set it back if the cable comes out for good.
  Rollback for the app: `basil-android-1.18.apk`.
- **10:31: back on Bluetooth until a charging hub arrives** (the user). Saved: full quality, delay 40; settled about
  0.12 s behind (upstairs 283 ms on the now-wired PC, plus about 25 ms the app keeps for lack of sound in hand).
  App 1.19 handles both links. When the cable returns, set the delay again; upstairs-delay build on hold.
- **Power:** the tablet isn't charging while the EMEET has its port (about 1 A drain). A USB-C hub with charging
  pass-through is needed to leave it like this; not tried.
- Checked 09:38: the tablet records from `AUDIO_DEVICE_IN_USB_DEVICE`. Not checked yet: music over the cable, the
  timing, "Hey Basil" with music.
- Rollback: `adb install -r -g -d basil\dist\android\basil-android-1.17.apk`.

## The 10-minute sync record (Nov 30, 09:12-10:35, 604 s of playback)

- The app held its aim within 4 ms in every report, on all three links.
- It did **not** stay within 10 ms overall (28 of 63 reports): after sound arrives late it plays later by `extra_ms`
  and eases back only while more than 50 ms is in hand. With less than that in hand, 13-35 ms stays until the stream
  restarts. Larger spells: a stall (+296 ms at 09:17) and the cable delay left on Bluetooth (+461 ms at 10:33).
- Fix in app 1.20: `SPARE_FLOOR_S` 0.02 (was 0.05), so at most a few ms stays behind. In the simulated house a
  hiccup with little in hand now comes back to within 10 ms. **Built, not yet installed** (waiting for a moment when
  The user isn't listening). Rollback after installing: `basil-android-1.19.apk`.

## Downstairs on the aux lead (Nov 30 10:42, app 1.21)

**Result: not workable; stopped 10:49.** First play was heard as "layered and demonic"; the retry at media volume 5
of 15 with no boost was stopped too. The tablet had one stream, to the jack, so the sound was spoiled after it
(possibly the speakerphone mixing aux with its open call link; not proven). Don't turn surround on with the lead in.
Surround left off; the tablet's boost is back at 18 dB and it is left out until the lead is out.

The user's lead from the tablet's headphone jack to the EMEET's aux-in. With a lead in (and no USB cable), surround
plays out of the jack in full quality while the station listens and talks over the EMEET's Bluetooth call link at
the same time. The tablet charges on its USB port as usual.

- Delay: The user's saved trim (40) is kept; the app adds -100 ms on this link, so pulling the lead restores Bluetooth
  timing by itself. Nudge by ear with the usual tablet delay (it moves both links).
- Seen on the tablet: routes `aux` out and `bt_sco` in, on target within 1 ms, about 97 ms in hand.
- Not yet checked: that the EMEET sounds the aux-in while its Bluetooth mic is live, hearing the user over music, and
  whether Basil's own voice (Bluetooth) comes through while the lead is in.
- Rollback: `basil-android-1.19.apk` (1.20 was never installed; 1.21 includes its catch-up fix).

## Upstairs wait: the upstairs speakers wait for downstairs (Nov 30; off by default)

**Turn it on**
1. Windows: Settings, System, Sound, Volume mixer: set the music app's output to the laptop speakers
   ("Speakers (Senary Audio)"). Keep the laptop speakers muted.
2. "Basil, make upstairs wait" (with surround on).

**Tune by ear:** "Basil, set the upstairs wait to 180" (100 to 400 ms; starts at 150). Upstairs ahead of downstairs:
a bigger number. Upstairs behind: a smaller one. It changes in place, with a short dip.

**Turn it off:** "Basil, upstairs wait off", and set the music app's output back to Default.

- How: surround reads the muted laptop speakers' loopback instead of the upstairs speaker, which becomes an ordinary
  output played `wait` ms late. The monitor waits with it; the tablet doesn't, so it catches up. No virtual cable,
  download or driver. The loopback reads about 11 dB hot there, so the source is turned down 10 dB. Volume and mute
  follow the upstairs speaker; with it gone, the others go silent.
- While it's on: "line up the speakers" and the level check say to turn it off first.
- Games and video go straight to the upstairs speaker with no wait, and are not mirrored downstairs; neither are
  Basil's announcements. Play, pause and skip land that much later.
- **Risk:** while the app's output points at the laptop speakers and surround or Basil is down, or the wait is off,
  the music is silent upstairs until the output is back on Default. The other way round (wait on, output on Default)
  music plays upstairs only.
- Not yet tried with the real speakers; the loopback of the muted output was tested at 09:30.

## Timing from this PC (Nov 30)

`POST /api/surround/timing`, this PC only: `{"lineup": true}` lines the desk speakers up by ear (as "line up the
speakers"), `{"delay_ms": n}` sets the tablet's delay, `{"undo": true}` (or "undo the speaker timing") puts back
what the last of either changed. Lining up now listens on the laptop mics raw, like the level check.

App 1.16 also carries `TimingProbe.java`, meant to time the tablet's EMEET with the tablet's own mic (the user's request,
relayed Nov 30). It has not been run: Claude Code's permission check blocked recording that mic. It does nothing
unless a request file is dropped into the app over adb; it stays only if the user says to use it.

**Where the timing stands (Nov 30, 07:08).**
- On the raw laptop mics the Edifier arrives about 256 ms after DUMMY sends it (four parts: 255–260 ms). The saved
  340 ms was read through the processed mics, which add about 85 ms. The desk speakers stay in step because their
  trims were measured through the same mics (LG: 340 − 86 − 25 + 26 ≈ 255 ms).
- The tablet is timed against the saved 340, not the real 256. In hi-fi its own delay is about 305 ms with the 60 ms
  buffer, so it plays roughly 0.18 s behind the Edifier. The user tunes `delay_ms` by ear: 70 since 08:06 (it was 95).
- Only the call link can be in step (own delay about 155–190 ms). That needs hi-fi off, the lag measured raw, and a
  tablet delay near −85 relative to the saved 340.
- Line-up on the raw mics failed twice today ("couldn't make out the Edifier"), though the same mics read it
  consistently in a separate recording. To fix before it's relied on.

## Speaker levels by ear (Nov 30)

"Basil, check the speaker levels" (or `surround` action `levels`; from this PC, `POST /api/surround/levels`). The user,
Nov 30: short soft checks are fine. With the Edifier quiet, the relay listens to the room, then plays 2 s of pink
noise at -35 dBFS through the Edifier and then each audible desk speaker, alone, while the laptop's mics listen
(200–4000 Hz) in raw mode: Windows' noise suppression turned steady test noise into silence there, and raw hears it
31 dB above the room (Nov 30). The EMEET isn't used: its own filter changes its level as it listens. A speaker more than 2 dB off the Edifier gets a trim (limits -40 to +6 dB). "Undo the speaker levels"
puts the old trims back. It refuses over music, skips muted speakers, never plays the noise downstairs, and can't
check the tablet (out of the desk mic's reach).

## Left (in BACKLOG §21)

The user listening to it downstairs against the Edifier. The station self-test on the final 1.14 build (16:17; the build
before it passed with music on and off), once wireless debugging is on again. Basil's 60–130 ms pauses, which every
stream through his loop inherits. Hi-fi on the tablet's EMEET (the user's call: the station goes deaf while music plays).
A HUD tile with each speaker's state, the tablet's included. A continuous self-check through each speaker's loopback. Windows has DUMMY's laptop
speakers muted: surround writes to them, but nothing is heard until they're unmuted (the user's call).
