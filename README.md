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
  <img alt="Status: early beta" src="https://img.shields.io/badge/status-early%20beta-d7a769?style=flat-square&labelColor=101d1b">
  <img alt="Platform: Windows" src="https://img.shields.io/badge/platform-Windows-9db59a?style=flat-square&labelColor=101d1b">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-7e9fd9?style=flat-square&labelColor=101d1b">
  <img alt="Needs Node.js 22 LTS" src="https://img.shields.io/badge/needs-Node.js%2022%20LTS-7e9fd9?style=flat-square&labelColor=101d1b">
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/github/license/benkilcoyne10-dev/tactwell?style=flat-square&labelColor=101d1b&color=9db59a"></a>
</p>

<p align="center">
  <a href="https://github.com/benkilcoyne10-dev/tactwell/releases"><b>⬇️ Download the beta for Windows</b></a>
</p>

<p align="center">
  <a href="#in-the-first-beta"><b>What's in it</b></a> ·
  <a href="#get-the-beta"><b>Get the beta</b></a> ·
  <a href="#cost-and-privacy"><b>Cost and privacy</b></a> ·
  <a href="#after-the-first-beta"><b>Roadmap</b></a> ·
  <a href="#faq"><b>FAQ</b></a>
</p>

> [!IMPORTANT]
> **Early beta.** Download it from [Releases](https://github.com/benkilcoyne10-dev/tactwell/releases). It is not code-signed, so Windows may warn you. Expect rough edges.

> [!WARNING]
> **Your Claude.ai plan won't work in Tactwell.** Claude Free, Pro or Max is for the Claude website and app only.
> To chat with Claude in Tactwell you need a separate **Anthropic API key** from the [Anthropic Console](https://console.anthropic.com/), and Anthropic charges for it per use, on top of any plan you already have.
> Set a monthly spending limit in the Console before you add the key.
> **No key?** You can chat with a small free model on your own PC through Ollama. It is much weaker than Claude.

## Why Tactwell

- **One place for your day.** Reminders, tasks, your smart home, your music and your health numbers sit side by side, so you can ask about all of them in one chat.
- **It runs on your PC.** The app only listens on this computer (`127.0.0.1`). Other devices on your network can't open it.
- **Make it yours.** Pick a name it answers to and one of five looks.
- **Your key, your bill, no surprises.** Chat uses your own Anthropic API key. Paid background jobs stay off until you turn them on.
- **Try it without a smart home.** A built-in demo house lets you see the home features before you connect anything.
- **Open source.** Apache-2.0. Read every line, change what you like.

## In the first beta

See [what has and has not been checked](INSTALL.md#whats-been-checked-and-what-hasnt).

<table>
  <tr>
    <td width="50%" valign="top"><b>☀️ Today screen</b><br>Your day at a glance in the browser: what's next, your tasks and your home.</td>
    <td width="50%" valign="top"><b>💬 Chat</b><br>Ask in plain words, answered by Claude on your own API key. No key? Choose Local to chat with a small free model on your own PC through Ollama. Its answers are often weak.</td>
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
    <td valign="top"><b>🖱️ Double-click install</b><br>An installer you start with a double-click.</td>
  </tr>
  <tr>
    <td valign="top"><b>🧹 Double-click uninstall</b><br>Your settings and data stay unless you ask.</td>
    <td valign="top"></td>
  </tr>
</table>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/avatars-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset=".github/assets/avatars-light.svg">
    <img alt="The five built-in looks: Mark, Leaf, Orbit, House and Wave" src=".github/assets/avatars-light.svg" width="100%">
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

## Get the beta

Download from [Releases](https://github.com/benkilcoyne10-dev/tactwell/releases). You need **Windows 10 or 11, 64-bit**.

- **One-click zip** (`tactwell-beta-oneclick-...`, about 48 MB): unzip, then double-click **Install Tactwell.cmd**. No Python or Node.js needed.
- **PowerShell-steps zip** (`tactwell-beta-test-...`): needs Python 3.11 or newer and Node.js 22 LTS. Follow [INSTALL.md](INSTALL.md#windows-setup).

Claude chat also needs an [Anthropic API key](https://console.anthropic.com/). A Claude.ai plan is not an API key.

**⚠️ The download is not code-signed.** If Windows warns about it, don't turn off any protection or add an exclusion. If you are not comfortable running it, stop and [open an issue](../../issues/new) with what it said.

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
- **Real hardware is untested.** Install was tried only in a clean Windows Sandbox.
- **Not code-signed, and the install terms have not been reviewed by a lawyer.**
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

No. The app runs on your PC and keeps your data in files there, but Claude chat replies come over the internet, using your API key. Local chat through Ollama answers on your PC instead.
</details>

<details>
<summary><b>I have Claude Free (or Pro). Can I use that?</b></summary>

No. A Claude.ai plan only works on Claude's own website and app. Tactwell needs an Anthropic API key from the [Anthropic Console](https://console.anthropic.com/), which Anthropic bills separately, per use, even if you already pay for Pro or Max. Set a monthly spending limit in the Console before you add the key.
</details>

<details>
<summary><b>Does it work without an API key?</b></summary>

Yes. Claude chat needs a key, but you can choose Local and chat with a small free model on your PC through Ollama. It is much weaker.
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
<summary><b>Where is the download?</b></summary>

On the [Releases page](https://github.com/benkilcoyne10-dev/tactwell/releases).
</details>

## Contributing

Tactwell is an early beta, so the most useful help right now is feedback: [open an issue](../../issues/new) with what you did, what you expected and what happened.

Please leave API keys and personal health data out of issues and screenshots.

**Found a security problem?** Please don't post the details in public. [Open an issue](../../issues/new) that only says you found one, and we'll find a private way to hear the rest.

## License

[Apache-2.0](LICENSE)
