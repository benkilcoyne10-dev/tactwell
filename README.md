<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/banner-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset=".github/assets/banner-light.svg">
    <img alt="Tactwell: one assistant for your home, health and day, on your own Windows PC" src=".github/assets/banner-light.svg" width="100%">
  </picture>
</p>

<p align="center">
  <b>One assistant for your home, your health and your day, running on your own Windows PC.</b><br>
  A JARVIS-style personal assistant: chat, reminders, tasks, smart home, music and health data in one place. Give it a name and a look of your own.<br>
  Replies come from Claude, on your own API key.
</p>

<p align="center">
  <img alt="Status: pre-release" src="https://img.shields.io/badge/status-pre--release-d7a769?style=flat-square&labelColor=101d1b">
  <img alt="Platform: Windows" src="https://img.shields.io/badge/platform-Windows-9db59a?style=flat-square&labelColor=101d1b">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-7e9fd9?style=flat-square&labelColor=101d1b">
  <img alt="Needs Node.js 22 LTS" src="https://img.shields.io/badge/needs-Node.js%2022%20LTS-7e9fd9?style=flat-square&labelColor=101d1b">
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/github/license/benkilcoyne10-dev/tactwell?style=flat-square&labelColor=101d1b&color=9db59a"></a>
</p>

<p align="center">
  <a href="#get-the-beta">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset=".github/assets/cta-dark.svg">
      <source media="(prefers-color-scheme: light)" srcset=".github/assets/cta-light.svg">
      <img alt="Get notified when the beta ships: click Watch, then Custom, then Releases" src=".github/assets/cta-light.svg" width="420">
    </picture>
  </a>
</p>

<p align="center">
  <a href="#coming-in-the-first-beta"><b>What's coming</b></a> ·
  <a href="#get-the-beta"><b>Get the beta</b></a> ·
  <a href="#cost-and-privacy"><b>Cost and privacy</b></a> ·
  <a href="#after-the-first-beta"><b>Roadmap</b></a> ·
  <a href="#faq"><b>FAQ</b></a>
</p>

> [!IMPORTANT]
> **Pre-release.** The first public beta isn't published yet, so there's nothing to install today.
> To hear the moment it lands, click **Watch → Custom → Releases** at the top of this page. A ⭐ helps others find it too.

> [!WARNING]
> **Your Claude.ai plan won't work in Tactwell.** Claude Free, Pro or Max is for the Claude website and app only.
> To chat with Claude in Tactwell you need a separate **Anthropic API key** from the [Anthropic Console](https://console.anthropic.com/), and Anthropic charges for it per use, on top of any plan you already have.
> Set a monthly spending limit in the Console before you add the key.
> **No key?** Free chat with a model on your own PC, through Ollama, is coming in the beta.

## Why Tactwell

- **One place for your day.** Reminders, tasks, your smart home, your music and your health numbers sit side by side, so you can ask about all of them in one chat.
- **It runs on your PC.** The app only listens on this computer (`127.0.0.1`). Other devices on your network can't open it.
- **Make it yours.** Pick a name it answers to and one of eight looks.
- **Your key, your bill, no surprises.** Chat uses your own Anthropic API key. Paid background jobs stay off until you turn them on.
- **Try it without a smart home.** A built-in demo house lets you see the home features before you connect anything.
- **Open source.** Apache-2.0. Read every line, change what you like.

## Coming in the first beta

Some of these are already in the app. Others are built and tested on their own and are being added now.
**Nothing has been tested on Windows yet**, so treat every line as the plan for the beta, not a finished feature.

<table>
  <tr>
    <td width="50%" valign="top"><b>☀️ Today screen</b><br>Your day at a glance in the browser: what's next, your tasks and your home.</td>
    <td width="50%" valign="top"><b>💬 Chat</b><br>Ask in plain words, answered by Claude on your own API key. No key? Chat with a free model on your own PC through Ollama instead (being added now).</td>
  </tr>
  <tr>
    <td valign="top"><b>🪪 Your name, your look</b><br>Name your assistant and it wakes when a sentence starts with that name, not when you just mention it. Voice is off by default and hasn't been tried with real voices yet.</td>
    <td valign="top"><b>🎵 Music (optional)</b><br>Control Spotify by voice or chat. Playback control needs Spotify Premium and your own Spotify app Client ID. Off until you turn it on, and set to "none" it makes no music calls at all.</td>
  </tr>
  <tr>
    <td valign="top"><b>🏠 Smart home</b><br>Works through Home Assistant, with a demo house to try first.</td>
    <td valign="top"><b>❤️ Health import (early)</b><br>Bring in an Apple Health export or WHOOP files. You see what it found before anything is saved, importing the same file twice adds nothing, and damaged files are refused. Tested on made-up files only.</td>
  </tr>
  <tr>
    <td valign="top"><b>⏰ Reminders and tasks</b><br>Say "remind me tomorrow at 6pm" or "in 20 minutes" and it understands, or add a task in plain words.</td>
    <td valign="top"><b>🖱️ Double-click install</b><br>An installer you start with a double-click, no admin rights needed. Being built for the beta now.</td>
  </tr>
  <tr>
    <td valign="top"><b>🛋️ A briefing that knows the room</b><br>It keeps personal things private when others are around, doesn't wake anyone, and always says alarms first.</td>
    <td valign="top"><b>🧹 Double-click uninstall</b><br>It lists every file it will remove first. Your settings and data stay unless you ask.</td>
  </tr>
</table>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/avatars-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset=".github/assets/avatars-light.svg">
    <img alt="The eight built-in looks: Sprout, Lantern, Owl, Wave, Moon, Kite, Pebble and Spark" src=".github/assets/avatars-light.svg" width="100%">
  </picture>
</p>

### Built to hold up

These fixes are tested on Linux with made-up data and are being added to the app. They still need testing on Windows, so they're goals, not promises.

- **Missed reminders fire once.** If your PC was off for days, you get one on-time alert and one quiet summary, not a pile of alarms.
- **The mic recovers.** Unplug it, swap it or block it in Windows privacy settings, and Tactwell says so and picks it back up.
- **One copy runs at a time.** Start it twice and the second tells you the address to open. A busy port gets a plain message, not a crash.
- **Logs keep your keys out.** And you get a warning if your data folder sits inside OneDrive, Dropbox, Google Drive or iCloud Drive.
- **Odd folder names work.** Accented, non-Latin and emoji user names start cleanly.
- **Backups are checked by restoring them.** A backup only counts once it's been restored to an empty folder and compared.

## How it works

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/how-it-works-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset=".github/assets/how-it-works-light.svg">
    <img alt="Tactwell runs on your PC and keeps your notes, tasks, health data and settings in files there. Chat messages go to Claude with your API key. Home Assistant and Spotify are used only if you connect them." src=".github/assets/how-it-works-light.svg" width="560">
  </picture>
</p>

## Get the beta

1. Click **Watch → Custom → Releases** at the top of this page, so GitHub tells you when the beta is out.
2. Get these ready while you wait:
   - **Windows 10 or 11, 64-bit.**
   - **[Python](https://www.python.org/downloads/) 3.11 or newer** from python.org. In its installer, tick **Add python.exe to PATH**. If typing `python` in PowerShell opens the Microsoft Store, Python isn't set up yet.
   - **[Node.js](https://nodejs.org/) 22 LTS.**
   - **An [Anthropic API key](https://console.anthropic.com/)**, only if you want Claude chat. A Claude.ai Free, Pro or Max plan is not an API key; API use is billed separately, per use.

<details>
<summary><b>Quick start, for when the beta is on the Releases page</b></summary>

1. Download the zip from [Releases](../../releases) and unzip it to a short path, such as `C:\apps\Tactwell`.
2. Open PowerShell in that folder and run:

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\start.ps1
   ```

   The `-ExecutionPolicy Bypass` part applies to that one command only; don't change the setting for your PC. The first start installs what Tactwell needs and builds the web app, so it takes a while.
3. Open **http://127.0.0.1:8765** in your browser. Only this PC can open it.
4. To turn on chat, add your key to the settings file the first start creates. Set a monthly spending limit in your Anthropic account **before** you do.

To stop it, press **Ctrl+C** in the PowerShell window or close it.

**⚠️ If Windows Defender or SmartScreen warns about a file**, don't turn it off and don't add an exclusion. Stop and [open an issue](../../issues/new) with what it said.

</details>

## Cost and privacy

### What can cost you money

- **A Claude.ai plan doesn't cover Tactwell.** Free, Pro and Max are for Claude's own website and app. Tactwell uses an Anthropic API key, which is a separate account that Anthropic bills per use.
- **Tactwell is free.** Chat replies are billed to your own Anthropic account, at Anthropic's prices.
- **Paid background jobs are off by default.** These are things like a morning summary that call Claude without you typing. With them off, nothing calls Claude unless you send a message.
- **A daily budget ($2 by default) pauses background work** once Tactwell's own estimate reaches it. It does not stop chats you send, so set a spending limit in your Anthropic account too.
- **No key, no cost.** Without a key, nothing is billed.

### What leaves your PC

- **Nothing, until you add a key or turn a feature on.**
- **With a key:** the messages you send, plus the context Tactwell adds to answer them, go to Anthropic. That context can include your notes, tasks or health numbers when they help answer you. Anthropic's terms cover what happens next.
- **Home Assistant** is contacted only if you connect it.
- **Music** talks to Spotify only if you connect it. Set the music service to "none" and no music calls are made.
- Your notes, tasks, health data and settings are stored in files on your PC.

### Known limitations in the first beta

- **Windows only.**
- **Nothing has been tested on Windows or real hardware yet.** That's what the beta is for.
- **Health import is tested on made-up data only.** Real Apple Health and WHOOP files may hold formats we haven't seen, so check the preview before you import.
- **Voice isn't tested with real voices yet.** The wake word may miss you or wake by mistake.
- **Nothing has been tested on a real phone yet.**
- **Expect rough edges.** Keep your own backup of anything you care about.

## After the first beta

Plans, not promises.

- [ ] Repeating reminders, like "every weekday at 7", that keep their time when the clocks change
- [ ] A name checker that warns about names easy to trigger by accident
- [ ] A cheaper background model, off by default, with its own small spending cap
- [ ] Oura, Fitbit and spreadsheet (CSV) health import
- [ ] A Home Assistant connection checker you can run any time
- [ ] An offline mode for lights, timers and lists when the internet drops
- [ ] Music services besides Spotify
- [ ] A phone-friendly view

## FAQ

<details>
<summary><b>Is Tactwell fully local?</b></summary>

No. The app runs on your PC and keeps your data in files there, but Claude chat replies come over the internet, using your API key. Local chat through Ollama, coming in the beta, will answer on your PC instead.
</details>

<details>
<summary><b>I have Claude Free (or Pro). Can I use that?</b></summary>

No. A Claude.ai plan only works on Claude's own website and app. Tactwell needs an Anthropic API key from the [Anthropic Console](https://console.anthropic.com/), which Anthropic bills separately, per use, even if you already pay for Pro or Max. Set a monthly spending limit in the Console before you add the key.
</details>

<details>
<summary><b>Does it work without an API key?</b></summary>

It opens and you can look around. Claude chat needs a key. Free local chat through Ollama, which runs a model on your own PC with no key, is coming in the beta.
</details>

<details>
<summary><b>Do I need Spotify?</b></summary>

No. Music is optional and off until you turn it on. Set the music service to "none" and Tactwell never makes a music call. If you do use Spotify, playback control needs Spotify Premium and your own Spotify app Client ID.
</details>

<details>
<summary><b>Can I call it something other than Tactwell?</b></summary>

Yes. Give it a name and it answers when a sentence starts with that name. A name checker that warns about names that are easy to trigger by accident is on the roadmap.
</details>

<details>
<summary><b>Does it run on Mac or Linux?</b></summary>

Not in the first beta. It's Windows only for now.
</details>

<details>
<summary><b>What does it cost?</b></summary>

Tactwell itself is free. Anthropic bills you for chat on your own account, and you can set a spending limit there.
</details>

<details>
<summary><b>When is the beta out?</b></summary>

When it's ready, with no date promised. Click **Watch → Custom → Releases** and GitHub will tell you.
</details>

## Contributing

Tactwell is pre-release, so the most useful help right now is beta feedback. Once the beta is out, [open an issue](../../issues/new) with what you did, what you expected and what happened.

Please leave API keys and personal health data out of issues and screenshots.

**Found a security problem?** Please don't post the details in public. [Open an issue](../../issues/new) that only says you found one, and we'll find a private way to hear the rest.

## License

[Apache-2.0](LICENSE)
