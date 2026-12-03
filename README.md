<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/banner-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset=".github/assets/banner-light.svg">
    <img alt="Tactwell: one assistant for your home, health and day, on your own Windows PC" src=".github/assets/banner-light.svg" width="100%">
  </picture>
</p>

<p align="center">
  <b>One assistant for your home, your health and your day, running on your own Windows PC.</b><br>
  Chat, reminders, tasks, smart home and health data in one place. Replies come from Claude, on your own API key.
</p>

<p align="center">
  <img alt="Status: pre-release" src="https://img.shields.io/badge/status-pre--release-d7a769?style=flat-square&labelColor=101d1b">
  <img alt="Platform: Windows" src="https://img.shields.io/badge/platform-Windows-9db59a?style=flat-square&labelColor=101d1b">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-7e9fd9?style=flat-square&labelColor=101d1b">
  <img alt="Needs Node.js" src="https://img.shields.io/badge/needs-Node.js-7e9fd9?style=flat-square&labelColor=101d1b">
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/github/license/benkilcoyne10-dev/tactwell?style=flat-square&labelColor=101d1b&color=9db59a"></a>
</p>

<p align="center">
  <a href="#quick-start"><b>Quick start</b></a> ·
  <a href="#what-it-does"><b>Features</b></a> ·
  <a href="#cost-and-privacy"><b>Cost and privacy</b></a> ·
  <a href="#roadmap"><b>Roadmap</b></a> ·
  <a href="#faq"><b>FAQ</b></a>
</p>

> [!IMPORTANT]
> **Pre-release.** The first public beta isn't published yet, so there's nothing to install today.
> To hear when it lands, click **Watch → Custom → Releases** at the top of this page.

## Why Tactwell

- **One place for your day.** Reminders, tasks, your smart home and your health numbers sit side by side, so you can ask about all of them in one chat.
- **It runs on your PC.** The app only listens on this computer (`127.0.0.1`). Other devices on your network can't open it.
- **Your key, your bill, no surprises.** Chat uses your own Anthropic API key. Paid background jobs stay off until you turn them on.
- **Try it without a smart home.** A built-in demo house lets you see the home features before you connect anything.
- **Open source.** Apache-2.0. Read every line, change what you like.

## What it does

<table>
  <tr>
    <td width="50%" valign="top"><b>💬 Chat and voice</b><br>Type or talk. Speech to text is optional, and voice is off until you turn it on.</td>
    <td width="50%" valign="top"><b>⏰ Reminders and tasks</b><br>Ask for a reminder or add a task in plain words.</td>
  </tr>
  <tr>
    <td valign="top"><b>🏠 Smart home</b><br>Works through Home Assistant. No smart home yet? Explore the demo house.</td>
    <td valign="top"><b>❤️ Health data</b><br>Import from Apple Health and WHOOP and see it next to your day.</td>
  </tr>
  <tr>
    <td valign="top" colspan="2"><b>🎵 Music streaming (optional)</b><br>Control Spotify by voice or chat. Playback control needs Spotify Premium and your own Spotify app Client ID. Off until you turn it on.</td>
  </tr>
</table>

### How it works

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/how-it-works-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset=".github/assets/how-it-works-light.svg">
    <img alt="Tactwell runs on your PC and keeps your notes, tasks, health data and settings in files there. Chat messages go to Claude with your API key. Home Assistant is used only if you connect it." src=".github/assets/how-it-works-light.svg" width="560">
  </picture>
</p>

<!-- Screenshot of the Today screen goes here once the beta UI is final:
<p align="center"><img alt="The Tactwell Today screen" src=".github/assets/screenshot-today.png" width="100%"></p>
-->

## Quick start

> [!NOTE]
> These steps are for the first beta. They'll work once it's on the [Releases](../../releases) page.

**You'll need:** a Windows PC, [Python](https://www.python.org/downloads/) 3.11 or newer, [Node.js](https://nodejs.org/), and an [Anthropic API key](https://console.anthropic.com/) for chat.

1. Download the beta's source zip from [Releases](../../releases) and extract it.
2. Open PowerShell in the extracted folder and run:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\start.ps1
   ```

   The first run sets up a Python environment, installs what Tactwell needs and builds the web app, so it takes longer than later runs.
3. Open **http://127.0.0.1:8765** in your browser.
4. Add your Anthropic API key to turn on chat. Without one, Tactwell still opens, and chat tells you it needs a key.

> [!TIP]
> Set a monthly spending limit in your Anthropic account **before** you add the key.

## Cost and privacy

### What can cost you money

- **Tactwell is free.** Chat replies are billed to your own Anthropic account, at Anthropic's prices.
- **Paid background jobs are off by default.** These are things like a morning summary that call Claude without you typing. With them off, nothing calls Claude unless you send a message.
- **A daily budget ($2 by default) pauses background work** once Tactwell's own estimate reaches it. It does not stop chats you send, so set a spending limit in your Anthropic account too.
- **No key, no cost.** Without a key, nothing is billed.

### What leaves your PC

- **Nothing, until you add a key or turn a feature on.**
- **With a key:** the messages you send, plus the context Tactwell adds to answer them, go to Anthropic. That context can include your notes, tasks or health numbers when they help answer you. Anthropic's terms cover what happens next.
- **Features you turn on**, like Home Assistant, talk to the service you connect.
- Your notes, tasks, health data and settings are stored in files on your PC.

### Known limitations in the first beta

- **Windows only**, and no one-click installer yet: you run a script in PowerShell.
- **Health import is tested on made-up data only.** Real Apple Health and WHOOP files may hold formats we haven't seen, so check the preview before you import.
- **Voice isn't tested with real voices yet.** The wake word may miss you or wake by mistake.
- **Expect rough edges.** Keep your own backup of anything you care about.

## Roadmap

Plans, not promises.

- [ ] First public beta (Windows, source zip)
- [ ] One-click Windows installer
- [ ] Give your assistant its own name and look
- [ ] A phone-friendly view
- [ ] Music services besides Spotify
- [ ] Option to run chat on a model on your own PC

## FAQ

<details>
<summary><b>Is Tactwell fully local?</b></summary>

No. The app runs on your PC and keeps your data in files there, but chat replies come from Claude over the internet, using your API key.
</details>

<details>
<summary><b>Does it work without an API key?</b></summary>

It opens and you can look around, but chat needs a key.
</details>

<details>
<summary><b>Does it run on Mac or Linux?</b></summary>

Not in the first beta. It's Windows only for now.
</details>

<details>
<summary><b>What does it cost?</b></summary>

Tactwell itself is free. Anthropic bills you for chat on your own account, and you can set a spending limit there.
</details>

## Contributing

Tactwell is pre-release, so the most useful help right now is beta feedback. Once the beta is out, [open an issue](../../issues/new) with what you did, what you expected and what happened.

Please leave API keys and personal health data out of issues and screenshots.

**Found a security problem?** Please report it privately from this repo's **Security** tab rather than in a public issue.

## License

[Apache-2.0](LICENSE)
