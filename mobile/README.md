# The phone apps

The phone page (`docs/PHONE.md`) is the main phone app: it installs from the browser, needs no store and does the most.
These two projects are thin native apps around the same screens, for the things a page can't do.

| | Android (`android/`) | iPhone (`ios/`) |
|---|---|---|
| Shows the PC's own screens | yes | yes |
| Listens for the name with the screen locked | yes, on the phone itself | no: Apple allows no ordinary app to |
| Instead | | "Siri, talk to Tactwell", or the Action button |
| Share into the assistant | text and photos | not yet |
| Notifications | not yet: use the web app for those | not yet: use the Home Screen app for those |
| Built | debug and unsigned release, on Windows and on GitHub | for the simulator on GitHub's Mac, unsigned; the first screen opens there |
| Tried on an emulator | Android 15 with 16 KB pages, on GitHub | the simulator, first screen only |
| Tried on a real phone | no | no |

## Why a small app of our own, and not a Trusted Web Activity or Capacitor

- **A Trusted Web Activity** shows one website that has to vouch for the app with a file at a fixed public address.
  Here every person's page lives on their own PC at their own private address, so there is no such address.
- **Capacitor** ships the screens inside the app, or points at one server chosen when it is built. It would add a
  toolchain and its plugins around the same web view, and listening in the background would still be our own code.
- What is left is one web view that opens the paired PC and nothing else, plus the native parts. The Android app has
  two libraries: the speech model's, and the one that calls it. The iPhone app has none.

The cost: no web push inside a web view. Notifications stay with the web app until there is a way that doesn't send
them through somebody else's account.

## How the Android app listens

1. **Is anyone speaking?** The thread sleeps and looks at half a second of sound at a time with plain arithmetic
   (`Gate.java`). In a quiet room nothing else ever runs.
2. **Is it the name?** Only then the small speech model runs, limited to "hey" or "okay" and the assistant's name.
3. **Was it meant?** Only then is the sentence sent, to the user's own PC, which checks the words again itself
   (`wake=heard`) before it answers.

The name comes from the PC (`wake_words` in `/api/assistant`), so it follows the name the user chose. A name the model
doesn't know is refused with a sentence that says so.

The rules it keeps, from Android's own pages: a visible notification the whole time with a Stop button; started only
by the user in the open app; the `microphone` service type; after a restart only a "Tap to listen again", because
[Android 14 and later don't let the microphone start from there](https://developer.android.com/develop/background-work/services/fgs/service-types).
It closes the microphone during calls, while driving, with Battery Saver on, and outside the time or place the user chose.

### What it costs

Android's low-power hotword chip is
[closed to ordinary apps](https://source.android.com/docs/whatsnew/android-12-release), so an ordinary app has to keep
the microphone open, and Android then keeps the processor out of deep sleep. That is the main cost, and no code of ours
avoids it. Never write that it uses no battery.

Measured on a PC, with the app's own Java, the real speech model and made-up voices (`android/checks/bench.py`):

| | Result |
|---|---|
| "Hey" or "okay" and the name, near and across a room, with and without a fan | 24 of 24 heard in each of the four |
| Sentences built to sound like the name ("Hey, that's well done") | 4 of 32 got past the phone. The PC's word check does not take them for the name, so a second check there decides |
| 4.6 minutes of steady talk, like a television | 0 wakes; 2.4 s of processor a minute |
| 30 minutes of a quiet room | the model never ran; 0.007 s of processor a minute |
| 10 minutes of a loud fan | the model never ran |

The thread wakes about twice a second by design. Not measured: a real microphone, and a phone's processor, which is
several times slower than a PC's.

**An estimate, not a measurement:** if an awake phone with its screen off draws 0.1 to 0.2 W more than a sleeping one,
eight hours cost 0.8 to 1.6 Wh. On a battery of about 18 Wh that is 4 to 9% a night, or 13 to 27% for a whole
day. A room with a television on costs more. "Only while charging" and "only at home" cut it.

**The test on a real phone**, one night: charge it, switch listening on, open Always listening, unplug, press
**Start a battery test**, sleep, and read the same screen in the morning. A second night with listening off, reading
the battery by hand, gives the number to compare with.

## Build

```bash
python mobile/android/get_model.py                                  # the speech model, checked against its hash
gradle -p mobile/android :app:assembleDebug :app:bundleRelease      # JDK 17, Gradle 8.11.1, Android SDK 36
python mobile/android/check_16kb.py mobile/android/app/build/outputs/bundle/release/app-release.aab
```

The release bundle is unsigned: no signing key is in this project, and none is made by it. `android/ci/android-app.yml` and
`ios/ci/ios-app.yml` do the builds on GitHub once they are copied to `.github/workflows` and started by hand.

- **16 KB pages.** Google Play requires them for 64-bit native libraries; from February 1, 2027 it takes no update
  without them. `vosk` 0.3.47 and `jna` 5.13.0 fail `check_16kb.py`. The project names 0.3.75 and 5.18.1: every 64-bit
  library in them is aligned to 16 KB, the bundle built with them passes `check_16kb.py`, and the APK passes
  `zipalign -c -P 16 -v 4`, on Windows and on GitHub. On GitHub the app also runs on an Android 15 emulator with 16 KB pages (`checks/phone_check.sh`): the first screen, large text and a turn, a share, a PC that is off, the page's process ending, and listening on and off with its notification. Not tried: a real phone with 16 KB pages.
- **Android 16.** Google Play takes only apps that target API 36. The GitHub build does, with Android SDK 36. A PC
  that has only SDK 35 can build for checks with `-Psdk=35 -Pagp=8.7.3`; that build is not for the store.
- **iPhone, pages kept offline.** Apple's web view runs service workers only for addresses listed in the app when it
  is built (`WKAppBoundDomains`, at most 10), and each person's Tailscale address is their own, so it can't be listed.
  This app therefore doesn't open with the PC off; the Home Screen app does. This comes from WebKit's notes on
  app-bound domains, not from a test on an iPhone: Apple's own pages don't say it outright.

`play/` holds the store texts and the steps only the owner of the store accounts can do.
