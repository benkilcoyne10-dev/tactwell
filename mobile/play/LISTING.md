# Google Play: listing draft

**App name** (30): Tactwell: your own assistant

**Short description** (80): An assistant that runs on your own PC, asks before it acts, and answers by voice.

**Full description**

Tactwell is a personal assistant that runs on your own computer. This app is its phone side: the same screens, one tap
to talk, and, if you want it, listening for the assistant's name with your phone locked.

You need Tactwell running on your own PC, and a private network between the PC and your phone (Tailscale works). The app
does nothing without them. Your PC has to be on.

What you can do:
- Talk or type, and hear the answer.
- See the one next thing, what was handled for you, and what waits for your yes.
- Say yes or no before anything is sent, bought or unlocked.
- Share a link, a text or a photo into the assistant.
- Put a thought down in one line.

Listening for the name is off until you switch it on. The phone listens by itself. Nothing is sent until it hears the
name, and then only to your own PC. A notification shows the whole time, with a Stop button. It uses some battery: the
app measures how much on your phone.

There is no account with us, no advertising and no tracking.

**Category**: Productivity. **Contains ads**: no. **In-app purchases**: no. **Target age**: 18 and over.

**Pictures needed**: icon 512 x 512, feature graphic 1024 x 500, at least two phone screenshots with sample data. Never a
screenshot with a real address, calendar or name in it.

# Data safety answers

Google asks what leaves the phone to the developer or anyone else. Check these against the build before sending them.

| Question | Answer | Why |
|---|---|---|
| Does the app collect or share user data? | No | Everything goes to the user's own PC, over HTTPS. Nothing goes to the developer. |
| Audio | Processed on the phone; after the name, sent to the user's own PC | Not received by the developer |
| Photos, text the user shares | Sent to the user's own PC only | The user starts each one |
| Encrypted in transit | Yes | The app opens HTTPS only |
| Can the user ask for deletion? | Yes, on their own PC | The app keeps an address, a key and settings; uninstalling removes them |

If Google reads "sent to a computer the user owns" as collection, answer Yes for audio, photos and messages, purpose
"App functionality", not shared, and say why in the notes. The person signing the form decides.

# Foreground service declaration (microphone)

- **What it does**: listens for the assistant's name while the screen is off, so the user can ask by voice without
  touching the phone. The user switches it on in the app, and can stop it from the notification at any moment.
- **If it is delayed or interrupted**: the user's spoken question isn't heard.
- **Why nothing else works**: Android's own low-power hotword detection isn't open to ordinary apps.
- **Video**: Google asks for one. Show the switch, the notification, the phone locked, the question, the answer, Stop.

# Notes for the reviewer

The app needs the user's own server. Give the reviewer a test server with sample data and a connect link that works
from the internet for the time of the review, or a video of the whole flow. Without one the review is likely to fail,
because the first screen only asks for a connection.
