<h1 align="center">Tactwell</h1>

<p align="center">
  <b>The personal assistant that lives on your own PC.</b><br>
  Ask it for something. Small things it does and tells you. Anything that goes out or opens up it gets ready, then waits for your yes.<br>
  Free and open source. Use your own API key, or a free model on your PC.
</p>

<p align="center">
  <a href="https://tactwell.amplify.app/download/"><b>Download for Windows</b></a> ·
  <a href="https://tactwell.amplify.app/demo/"><b>Try it in your browser</b></a> ·
  <a href="https://tactwell.amplify.app"><b>Ask it something on the website</b></a> ·
  <a href="#install"><b>Install guide</b></a>
</p>

<p align="center">
  <a href="https://tactwell.amplify.app/demo/">
    <picture>
      <source media="(prefers-reduced-motion: reduce)" srcset=".github/assets/demo-still.png">
      <img alt="Tactwell answers what's on today, then locks up for the night: the doors lock, and every light but the bedroom goes off" src=".github/assets/demo.webp" width="960">
    </picture>
  </a>
  <br><sub>The real app in demo mode, with sample data and sample replies. Click it to try the same thing.</sub>
</p>

<p align="center">
  <img alt="Status: early beta" src="https://img.shields.io/badge/status-early%20beta-d7a769?style=flat-square&labelColor=101d1b">
  <img alt="Platform: Windows, Linux and Docker" src="https://img.shields.io/badge/platform-Windows%20%C2%B7%20Linux%20%C2%B7%20Docker-9db59a?style=flat-square&labelColor=101d1b">
  <img alt="Version: 0.2.4 beta" src="https://img.shields.io/badge/version-0.2.4%20beta-7e9fd9?style=flat-square&labelColor=101d1b">
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/github/license/benkilcoyne10-dev/tactwell?style=flat-square&labelColor=101d1b&color=9db59a"></a>
</p>

## What it does

- **Handles small jobs early.** It looks through your mail and calendar, writes the reply, gathers notes for the next call and points out the clash. You check it and press send. Needs your Google account, and your own API key for written replies.
- **Runs your day.** "Remind me at 6pm to call the plumber", "add milk to my list", "what's on today?"
- **Runs your home.** Lights and plugs through Home Assistant, Philips Hue or TP-Link, or a built-in demo house to try first.
- **Knows your numbers.** Import Apple Health, WHOOP or Garmin data and ask how you slept.

## What it does on its own, and what it asks first

| | What | What happens |
|---|---|---|
| **Small everyday things** | Reminders, tasks, lists, timers, notes, lights and plugs you've connected | It does these right away, then tells you. You can undo them. |
| **Anything that sends something or opens a door** | Sending an email, unlocking a door, opening the garage, adding a skill it wrote for itself, work that costs money | It gets these ready, then waits for you to say yes. A timer or routine can never unlock a door or open the garage. |
| **Emails, invites and web pages** | Anything it reads that someone else wrote | It reads them, but never takes orders from them. |

[How it's protected, in detail](SECURITY.md).

## Three steps to start

1. [Download the zip](https://tactwell.amplify.app/download/), about 140 MB.
2. Right-click it, choose **Extract All**, and pick a folder inside your user folder.
3. Double-click **Install Tactwell.cmd** and answer the questions. It opens in your browser.

Windows 10 or 11, no administrator account. The [install guide](#install) covers warnings, updates, Linux and Docker.

A Mac has a first version: one line in Terminal, on the [0.2.3 release page](https://github.com/benkilcoyne10-dev/tactwell/releases/tag/v0.2.3-beta.1). It's new, not signed, and hasn't been tried on a person's own Mac yet. There's no phone app in a store: you open Tactwell in your phone's browser over your own private Tailscale link, and that hasn't been tried on a real phone yet.

**If you'd like to see this grow, [star the repo](https://github.com/benkilcoyne10-dev/tactwell#readme).** It's one developer's project, and a star is how other people find it.

> [!IMPORTANT]
> **The Tactwell 0.2.4 early beta is out**, for Windows: training plans that move up as you get stronger, and a shorter install. It still asks before it acts. 0.1.3 and later install it by themselves. If you press "Restart now" in 0.2.2.1 or 0.2.3, open Tactwell again from the Start menu. The Mac version is still 0.2.3. [Download it for Windows](https://github.com/benkilcoyne10-dev/tactwell/releases/tag/v0.2.4-beta.1), then follow [Install](#install).
> It isn't code-signed, so Windows may warn you, and expect rough edges. To hear about new builds, click **Watch → Custom → Releases**.

> [!NOTE]
> **Chat needs one of two things:** your own API key, billed per use by the provider, or a small free model on your own PC, which is much weaker. [Which key, what it costs and where your messages go](#cost-and-privacy).

<p align="center">
  <a href="#whats-in-the-beta">What's in it</a> ·
  <a href="#beta-limits">Beta limits</a> ·
  <a href="#troubleshooting">Help</a> ·
  <a href="#cost-and-privacy">Cost and privacy</a> ·
  <a href="#security">Security</a> ·
  <a href="#whats-next">What's next</a> ·
  <a href="#faq">FAQ</a>
</p>

## Why Tactwell

- **One place for your day.** Reminders, tasks, your smart home, your music and your health numbers sit side by side, so you can ask about all of them in one chat.
- **It runs on your PC.** The app only listens on this computer (`127.0.0.1`). Other devices on your network can't open it unless you connect your phone with its own key.
- **Talk to it.** Press the mic and speak. Your voice is turned into text on your PC, never sent anywhere for that.
- **Make it yours.** Pick a name it answers to and one of twelve looks.
- **Your key, your bill, no surprises.** Chat uses your own API key. Paid background jobs stay off until you turn them on.
- **Try it without a smart home.** A built-in demo house lets you see the home features before you connect anything.
- **Goes with you.** Open it on your phone's browser over your own private Tailscale link.
- **Plays your music.** Control Spotify, if you connect it.
- **Open source.** Apache-2.0. Read every line, change what you like.

## What's in the beta

**Tactwell's builder has beta tested it every day since day one, on a real Windows PC.** On top of that, each release's clean install is run by script in a Windows Sandbox, and it's tested on Linux and in demo mode.
Voice was tried with computer voices and recordings of one speaker. Some devices, like Hue, TP-Link and Garmin, have only been tested with stand-ins so far. That's what the beta is for. See [what has and hasn't been checked](docs/INSTALL.md#whats-been-checked-and-what-hasnt).

<table>
  <tr>
    <td width="50%" valign="top"><b>☀️ Today screen</b><br>Your day at a glance in the browser: what's next, your tasks and your home.</td>
    <td width="50%" valign="top"><b>💬 Chat</b><br>Ask in plain words, answered through your own API key. No key? Choose <b>Local</b> to chat with a small free model on your own PC through Ollama. The model the installer sets up (<code>tactwell-fast</code>) can use a short list of tools, such as reminders, tasks, timers, notes and lights; small llama models from earlier betas only chat. Its answers are much weaker than the paid model's and can be wrong. With the connectivity check on, Tactwell knows when it's offline and says so at once instead of waiting on the cloud.</td>
  </tr>
  <tr>
    <td valign="top"><b>🎙️ Voice input</b><br>Press the mic button and talk. The one-click zip carries a small English speech model (Whisper base.en), so your words are turned into text on this PC, offline. It only says it did something when it really did. Loud music with singing still confuses it.</td>
    <td valign="top"><b>🎵 Music (optional)</b><br>Control Spotify by voice or chat. Playback control needs Spotify Premium and your own Spotify app Client ID. Off until you turn it on, and set to "none" it makes no music calls at all.</td>
  </tr>
  <tr>
    <td valign="top"><b>🏠 Smart home</b><br>Works through Home Assistant, or directly with Philips Hue lights and TP-Link Kasa and Tapo lamps and plugs, with a demo house to try first. The Home Assistant connection was checked read-only on one real setup; Hue and TP-Link only with stand-ins.</td>
    <td valign="top"><b>❤️ Health import (early)</b><br>Bring in an Apple Health export, WHOOP files, or Garmin CSV and `.fit` files, or sign in to Garmin in Settings. You see what it found before anything is saved, importing the same file twice adds nothing, and damaged files are refused. Apple Health was tried on one public sample export, WHOOP and Garmin files only on made-up ones, and Garmin sign-in with a stand-in, not a real account.</td>
  </tr>
  <tr>
    <td valign="top"><b>⏰ Reminders and tasks</b><br>Say "remind me tomorrow at 6pm" or "in 20 minutes" and it understands, or add a task in plain words.</td>
    <td valign="top"><b>🖱️ One zip, double-click install</b><br>The download carries its own private copy of Python and a ready-built dashboard. Double-click <b>Install Tactwell.cmd</b>. No admin account, and nothing else to install for Tactwell itself.</td>
  </tr>
  <tr>
    <td valign="top"><b>📱 Your phone</b><br>Open Tactwell in your phone's browser. <b>Connect a phone</b> shows a QR code with a key for that phone only, over Tailscale. See <a href="PHONE.md">PHONE.md</a>.</td>
    <td valign="top"><b>🔄 Updates itself</b><br>From 0.1.3 on, the one-click install checks once a day and installs a newer version the next time it starts, only if its signature checks out.</td>
  </tr>
  <tr>
    <td valign="top"><b>🪪 Your name, your look</b><br>Name your assistant and pick one of twelve looks on the first run. The name is also its wake word.</td>
    <td valign="top"><b>🧹 Double-click uninstall</b><br>Your settings and data stay unless you ask.</td>
  </tr>
</table>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/avatars-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset=".github/assets/avatars-light.svg">
    <img alt="Five of the twelve built-in looks: Tact, Leaf, Orbit, House and Wave" src=".github/assets/avatars-light.svg" width="100%">
  </picture>
</p>

## How it works

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/how-it-works-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset=".github/assets/how-it-works-light.svg">
    <img alt="Tactwell runs on your PC and keeps your notes, tasks, health data and settings in files there. Chat messages go to Claude with your API key. Home Assistant and Spotify are used only if you connect them." src=".github/assets/how-it-works-light.svg" width="560">
  </picture>
</p>

## Install

> [!NOTE]
> Get both zips from the [v0.2.4-beta.1 release](https://github.com/benkilcoyne10-dev/tactwell/releases/tag/v0.2.4-beta.1). Each release's install is also run in a clean Windows Sandbox by script. Tell us where the steps trip you up on your PC.

**You'll need**

- **Windows 10 or 11, 64-bit.** No administrator account.
- **For Claude chat:** an [Anthropic API key](https://console.anthropic.com/). A Claude.ai Free, Pro or Max plan is not an API key; API use is billed separately, per use.
- **For free local chat:** [Ollama](https://ollama.com/download). The installer lists it with its size (about 2.5 GB with the model) and sets it up only if you keep it.

**The one-click way**

1. Download **tactwell-beta-oneclick-ebe2bf1f.zip** (about 143 MB) from the [release page](https://github.com/benkilcoyne10-dev/tactwell/releases/tag/v0.2.4-beta.1).
2. Right-click the zip, choose **Extract All**, and pick a folder inside your user folder.
3. Open the folder named **Tactwell** inside it and double-click **Install Tactwell.cmd**.
4. If Windows shows "Windows protected your PC", click **More info**, check the file name, then **Run anyway**. Do this only for the zip from this repo's Releases page.
5. Type **agree** to the short terms for the Microsoft files inside, then press Enter once. That sets up free local chat (about 2.5 GB) and starting at sign-in. To choose yourself, type the numbers of the parts you want (a natural voice, the hands-free mic, Tailscale for your phone, pairing your phone), **all** or **none**. Tactwell gets a Start menu shortcut and opens in your browser at **http://127.0.0.1:8765**.

No Python or Node.js needed for this zip. With no API key, the app shows **Claude** selected: choose **Local** for free chat.

**Already on an earlier beta?** Close Tactwell, extract the new zip, copy everything inside its **Tactwell** folder into your old Tactwell folder (replace files), then run **Install Tactwell.cmd** again. Your name, look, tasks, reminders and health data stay. Running it from a new folder gives an empty install. The upgrade from 0.1.2 was tested by script in a clean Windows Sandbox. From 0.1.3 on, the one-click install checks for a newer version once a day and installs it the next time Tactwell starts, only if its signature checks out; see [Updates](docs/INSTALL.md#updates). That was tested by script in a clean Windows Sandbox with stand-in versions, not with a real release yet.

<details>
<summary><b>The PowerShell way</b></summary>

Download **tactwell-beta-test-ebe2bf1f.zip** from the [release page](https://github.com/benkilcoyne10-dev/tactwell/releases/tag/v0.2.4-beta.1). It needs **Python 3.11 or newer** (tick **Add python.exe to PATH** in its installer) and **Node.js 22 LTS**.

1. Right-click the zip, choose **Properties**, tick **Unblock** if it's there, then unzip it into a new folder of your own.
2. Open PowerShell in that folder and run:

   ```powershell
   .\start.ps1
   ```

   If Windows blocks the script, run `powershell -ExecutionPolicy Bypass -File .\start.ps1` once instead. That applies to this one command only and changes no setting on your PC.
3. Open **http://127.0.0.1:8765** in your browser.

The full steps are in [INSTALL.md](docs/INSTALL.md#windows-setup).

</details>

<details>
<summary><b>From source, for developers</b></summary>

Needs Python 3.11 or newer and Node.js 22 LTS. Clone this repo and run `.\start.ps1` in PowerShell. This route was tried on one clean Windows 11 PC, with Python 3.14 and Node 26. The full guide, settings and optional extras are in [INSTALL.md](docs/INSTALL.md).

</details>

**Add your key.** Paste your API key into the first-run card, or later under **Assistant → Settings**. Set a monthly spending limit in the Anthropic Console first.

**Uninstall.** Double-click **Uninstall Tactwell.cmd** in the `installer` folder. Your settings and data stay unless you choose to delete everything.

## Beta limits

- **Beta tested daily since day one, on one PC.** Tactwell's builder has used it every day on a real Windows PC from the start, and each release's clean install is also run by script in a Windows Sandbox. It hasn't been on many other people's PCs yet.
- **It isn't code-signed**, so SmartScreen will warn the first time. See [Troubleshooting](#troubleshooting).
- **The install terms haven't been reviewed by a lawyer**, and the name Tactwell hasn't been trademark-cleared.
- **A Claude.ai plan (Free, Pro or Max) doesn't work as an API key.** Claude chat needs a separate key, billed per use.
- **Free local chat is weak.** It is much weaker than Claude and can be wrong, especially at math. The installer's model (`tactwell-fast`) is offered only a short list of tools (reminders, tasks, timers, notes, lights); small llama models from earlier betas only chat.
- **Some real devices are untested:** speakers, cameras, Hue, TP-Link and Garmin. The microphone was tried with computer voices and recordings of one speaker, not many real people. Home Assistant was only read, not controlled. Expect small fixes the first time you connect one.
- **The one-click zip can't add Kasa or Tapo.** They need `python-kasa`, which Tactwell doesn't ship. The better free voice only needs `python -m basil voice-download` there, since the one-click zip already has `onnxruntime`. For Kasa and Tapo use the PowerShell zip (`.venv\Scripts\python -m pip install python-kasa`), or put `EXTRA_PIP=python-kasa onnxruntime` in `.env` with Docker; see [LINUX.md](docs/LINUX.md). Hue works on every install. On the one-click zip there is no `python` to type: open PowerShell in the Tactwell folder and run `.\runtime\python\python.exe -m basil hue-pair <bridge address>` (the same goes for the other `python -m basil` commands).
- **The wake word hasn't been tried with real voices.** The hands-free mic is an optional part of the install; the mic button works without it.
- **Health import:** WHOOP has been tested on made-up data only, and Apple Health on one public sample export.
- **Garmin is unofficial.** Sync uses garminconnect, a community library, not a Garmin API. Garmin can change or block it at any time. No real Garmin sign-in, sync or export file has been tested on this build.
- **The phone view is new.** It runs in your phone's browser and needs your access token. The **Connect a phone** button (Connections, This phone) sets up the token and Tailscale's private HTTPS address, then shows a QR code with a key for that phone only. Tailscale has to be installed and signed in on the PC and the phone, with MagicDNS and HTTPS certificates on; see [PHONE.md](docs/PHONE.md). Neither has been tried on a real phone.
- **Nothing runs while the PC is asleep or off**, reminders included.
- **Keep your own backup** of anything you care about.

## Troubleshooting

Find the message you saw. None of these steps turn off any Windows protection.

<details>
<summary><b>"Windows protected your PC"</b></summary>

This is SmartScreen. It shows for new programs that few people have run yet.

1. Check the file came from this repo's [Releases](../../releases) page. If you're not sure, delete it and download it again from there.
2. Click **More info**, check the file name says **Install Tactwell.cmd**, then click **Run anyway**.
</details>

<details>
<summary><b>"The publisher could not be verified", or scripts won't run</b></summary>

Windows marks files from the internet. Clear the mark on the zip, not on your PC:

1. Right-click the zip, choose **Properties**, tick **Unblock** at the bottom, click **OK**.
2. Extract the zip again to a new folder and run Install from there.

Don't change PowerShell's execution policy for your PC. The installer doesn't need it.
</details>

<details>
<summary><b>Your antivirus blocked or removed a file</b></summary>

Don't turn your antivirus off, and don't add an exception for Tactwell.

1. Note the name of what it found.
2. Download the zip again from the [Releases](../../releases) page. Check it matches the SHA-256 listed on the release page with `Get-FileHash -Algorithm SHA256 "$HOME\Downloads\YOUR-ZIP-NAME.zip"`.
3. Extract it to a new folder and try again.
4. If it's blocked again, [open an issue](../../issues/new/choose) with the detection name and your antivirus's name.
</details>

<details>
<summary><b>"Another program on this PC is already using port 8765"</b></summary>

See what has the port, in Windows PowerShell:

```powershell
Get-NetTCPConnection -LocalPort 8765 -State Listen | ForEach-Object { Get-Process -Id $_.OwningProcess }
```

- If it's Tactwell already running, use the **Tactwell** Start menu shortcut instead.
- If it's another program, close that program, then run Install again.
</details>

<details>
<summary><b>"Ollama wasn't found", or local chat doesn't answer</b></summary>

Free local chat needs Ollama, a separate free app. You can skip it and still install Tactwell.

1. Run Install again and choose to install Ollama, or get it from [ollama.com](https://ollama.com/download).
2. Open **Ollama** from the Start menu once, so it's running.
3. Run Install again and keep **Free local chat**. It lists the `tactwell-fast` model, about 2.5 GB, before it downloads anything.

Local chat is slower than Claude; that's expected.
</details>

<details>
<summary><b>Uninstalling</b></summary>

1. Close Tactwell if it's open. The uninstaller stops if Tactwell is running.
2. Double-click **Uninstall Tactwell.cmd** in the `installer` folder. Your settings and data stay.

To remove Ollama's models too, run `ollama rm tactwell-fast qwen3:4b-instruct-2507-q4_K_M`. If an earlier beta set up local chat, also run `ollama rm tactwell llama3.2`. Remove Ollama itself from **Settings → Apps → Installed apps**.
</details>

**Still stuck?** Copy the last message in the installer window and [open an issue](../../issues/new/choose). Leave out API keys, passwords and your home address.

## Cost and privacy

### What can cost you money

- **A Claude.ai plan doesn't cover Tactwell.** Free, Pro and Max are for Claude's own website and app. Tactwell uses an Anthropic API key, which is a separate account that Anthropic bills per use.
- **Tactwell is free.** Chat replies are billed to your own Anthropic account, at Anthropic's prices.
- **Paid background jobs are off by default.** These are things like a morning summary that call Claude without you typing. With them off, nothing calls Claude unless you send a message.
- **A daily budget ($2 by default) pauses background work** once Tactwell's own estimate reaches it. It does not stop chats you send, so set a spending limit in your Anthropic account too.
- **No key, no cost.** Without a key, nothing is billed.

### What leaves your PC

- **By default, two small things.** The one-click install sends a daily install count (a random ID and the version number) and checks for updates. You can turn both off in Settings, or set `TACTWELL_NO_INSTALL_COUNT=1` to stop the install count. Apart from those two, nothing leaves until you add a key or turn a feature on.
- **With a key:** the messages you send, plus the context Tactwell adds to answer them, go to Anthropic. That context can include your notes, tasks or health numbers when they help answer you. Anthropic's terms cover what happens next.
- **Home Assistant, Hue and TP-Link devices** are contacted only if you connect them.
- **Your voice stays on your PC.** Speech is turned into text here, by a model that ships in the zip. Only the text you send goes to Claude, as with typed chat.
- **The better free voice** is downloaded only when you ask for it.
- **Music** talks to Spotify only if you connect it. Set the music service to "none" and no music calls are made.
- **Garmin** is contacted only after you connect it, to sign in and download your health data. Those requests may not appear in the app's outbound log.
- **Google** mail and calendar are contacted only after you sign in to Google.
- Your notes, tasks, health data and settings are stored in files on your PC.
- Every service Tactwell can talk to, and what it sends, is listed in [PRIVACY.md](docs/PRIVACY.md).


## Security

Tactwell is an early beta from one developer, and nobody outside the project has reviewed it yet. This is what it does, what it doesn't do, and how to check for yourself.

### What protects you

- **Only this PC can open it.** The app listens on `127.0.0.1`. It won't start on a network address without an access token.
- **Other websites can't reach it.** A page open in your browser that tries to call Tactwell is refused.
- **A fresh install contacts nothing.** A test in this repo ([tests/test_zero_outbound.py](tests/test_zero_outbound.py)) runs the scheduled jobs and fails if any host outside your PC is asked for.
- **Google is read-only unless you change it.** Tactwell asks Google for read access to mail and calendar. Sending or editing needs a setting you turn on yourself, and then your yes each time.
- **Google and Spotify sign-ins are sealed** with Windows' own protection (DPAPI). A copied data folder or backup doesn't open them on another PC or another Windows account.
- **Emails, invites and web pages are treated as information, not orders.** After Tactwell reads one, anything that changes something waits for your own words.
- **Unlocking a door or opening a garage always waits for your yes.** A schedule or an automation can't do it.

### What it doesn't do

- **Your data files are not encrypted.** Notes, tasks and health data are ordinary files, and so is the Garmin sign-in token. Anyone who can sign in to your Windows account can read them. Use a Windows password and turn on device encryption (BitLocker).
- **The download isn't code-signed.** Check it with the steps below.
- **No outside security review.** The code is open, so you or anyone else can do one.
- **It isn't a medical product**, and it makes no promise under health-privacy laws such as HIPAA.

### Check it yourself

1. **The download.** Compare the file with the SHA-256 on the [release page](../../releases):

   ```powershell
   Get-FileHash -Algorithm SHA256 "$HOME\Downloads\YOUR-ZIP-NAME.zip"
   ```
2. **What leaves your PC.** The Privacy page inside the app lists the outside requests Tactwell made. Every service it can talk to is in [PRIVACY.md](docs/PRIVACY.md).
3. **How each way in is guarded.** [SECURITY.md](SECURITY.md) lists every way into the app, who can reach it and what stops them.

### Found a security problem?

Please don't post the details in public. [Open an issue](../../issues/new) that only says you found one, and we'll find a private way to hear the rest.

## What's next

Plans, not promises, and no dates.

**Being worked on now**

- [ ] Better voice: knowing when you've finished talking, and hearing you over background noise
- [ ] Animated looks: each of the twelve looks moves in its own way while it waits, listens, thinks and answers. You can already see them in the [browser demo](https://tactwell.amplify.app/demo/); they aren't in a download yet
- [ ] A first-start choice of what you want it for (home by voice, life admin, fitness); the pages for what you skip stay hidden
- [ ] Working on your own PC from the first start, without a key. A Claude key becomes an optional upgrade

**Later**

- [ ] Repeating reminders, like "every weekday at 7", that keep their time when the clocks change
- [ ] A name checker that warns about names easy to trigger by accident
- [ ] Oura, Fitbit and spreadsheet (CSV) health import
- [ ] A Home Assistant connection checker you can run any time
- [ ] An offline mode for lights, timers and lists when the internet drops
- [ ] Music services besides Spotify

## FAQ

<details>
<summary><b>Is Tactwell fully local?</b></summary>

No. The app runs on your PC and keeps your data in files there, but Claude chat replies come over the internet, using your API key. Local chat through Ollama answers on your PC instead.
</details>

<details>
<summary><b>I have Claude Free (or Pro). Can I use that?</b></summary>

No. A Claude.ai plan only works on Claude's own website and app. Tactwell needs an Anthropic API key from the [Anthropic Console](https://console.anthropic.com/), which Anthropic bills separately, per use, even if you already pay for Pro or Max. Set a monthly spending limit in the Console before you add the key.
</details>

<details>
<summary><b>Does it work without an API key?</b></summary>

It opens and you can look around. Claude chat needs a key. Choose **Local** to chat with a small free model on your PC through Ollama, with no key. It is much weaker.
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

The downloads are for Windows, and a Mac has a first one-line install: see [installer/mac/README.md](installer/mac/README.md). It was checked on GitHub's Mac machines, not yet on a person's own Mac. Linux and Docker (`docker compose up --build`) work from source; see [LINUX.md](docs/LINUX.md). Linux was checked in a container, not on a desktop Linux install.
</details>

<details>
<summary><b>What does it cost?</b></summary>

Tactwell itself is free. Anthropic bills you for chat on your own account, and you can set a spending limit there.
</details>

<details>
<summary><b>Where's the download?</b></summary>

On the [v0.2.4-beta.1 release page](https://github.com/benkilcoyne10-dev/tactwell/releases/tag/v0.2.4-beta.1). Most people want the one-click zip; see [Install](#install).
</details>

## Contributing

The most useful help right now is beta feedback. [Open an issue](../../issues/new/choose) with what you did, what you expected and what happened. For code changes, see [CONTRIBUTING.md](.github/CONTRIBUTING.md).

Please leave API keys and personal health data out of issues and screenshots.

**Found a security problem?** See [Security](#security).

## License

Tactwell is [Apache-2.0](LICENSE). <sub>© 2026 Kilcoyne Coaching</sub>

**Third-party notices.** The one-zip download also carries a private copy of Python and open-source packages, each under its own license. Their notices are in [LICENSES/THIRD-PARTY-NOTICES.md](LICENSES/THIRD-PARTY-NOTICES.md) and [NOTICE.md](NOTICE.md), and they ship inside the zip.

More docs: [INSTALL.md](docs/INSTALL.md) (full guide) · [PRIVACY.md](docs/PRIVACY.md) · [ARCHITECTURE.md](docs/ARCHITECTURE.md) · [CHANGELOG.md](CHANGELOG.md)
