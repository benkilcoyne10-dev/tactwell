# Tactwell on Linux

There are two ways to run Tactwell on Linux: straight from the source folder, or in Docker. Both keep everything on
your own computer. Pick one.

**Checked so far:** both ways were run from a clean copy of the code in a Linux container (Python 3.13, Node.js 22,
Docker 29 with Compose 5). In both, the app opened, the first-run name step saved a name, chat set a reminder with no
AI key, and the demo house answered. Not yet tried on a desktop Linux install such as Ubuntu or Fedora, and not with
a microphone, speakers or real smart-home devices.

## From source

### What you need

- **Python 3.11 or newer**, with its `venv` module. On Debian and Ubuntu that module is a separate package:

  ```bash
  sudo apt install python3 python3-venv
  ```

- **Node.js 22 LTS**, only to build the screens. Many distributions ship an older Node.js, so check with
  `node --version` and get version 22 from nodejs.org if yours is older. Without Node.js, Tactwell still runs in the
  terminal (`python -m basil chat`), but there are no screens.
- An internet connection for the first start, to download the packages Tactwell uses.

### Install and start

1. Put the Tactwell folder somewhere of your own, for example `~/tactwell`, and open a terminal in it.
2. Run:

   ```bash
   ./start.sh
   ```

   If the folder came from a zip and that says "Permission denied", run `bash start.sh` instead.

   The first run takes a few minutes. It makes a `.venv` folder, installs Tactwell into it, copies `.env.example` to
   `.env`, builds the screens, prints a short health report (`basil doctor`) and starts the server. Warnings in that
   report about a missing API key, PIN or voice are normal on a first run.
3. Open **http://127.0.0.1:8765** in your browser. Tactwell asks you to name your assistant, then offers a demo house.
4. To stop it, press Ctrl+C in the terminal. Run `./start.sh` again to start it; later starts skip the setup.

To use another Python, name it: `PYTHON=python3.12 ./start.sh`.

### After the first start

- **Chat.** Without a key, Tactwell sets timers and reminders, adds tasks, tells the time, and switches the demo
  house's lights. For anything else it says what it needs. To talk to Claude, paste your Anthropic API key under
  Assistant, then Settings, API key (this costs money; see "What can cost money" in the README). For free chat on
  your own computer, see "Free local chat" in the README: the steps are the same on Linux, in a terminal instead of
  PowerShell.
- **PIN.** Set one for unlocking doors, opening the garage and approving skills:

  ```bash
  .venv/bin/python -m basil set-pin --write .env
  ```

- **Optional extras.** Install them inside the venv, for example `.venv/bin/python -m pip install -e ".[voice]"`.
  The README lists them. Voice on Linux has not been tried.

## With Docker

Docker builds the screens and the app inside the image, so you need neither Python nor Node.js on the computer, only
Docker with the Compose plugin (`docker compose version` should answer).

1. In the Tactwell folder, make your settings file:

   ```bash
   cp .env.example .env
   ```

2. Open `.env` and set these two lines:

   - `BASIL_API_TOKEN=` followed by a long random string. Docker refuses to start without it. One way to make one:
     `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`
   - `BASIL_TIMEZONE=` followed by your time zone, for example `America/Chicago`. Inside Docker the clock is in
     UTC, so without this "remind me at 6pm" means 6 PM UTC. The app warns you once if it's missing.

3. Build and start it:

   ```bash
   docker compose up --build
   ```

   The first build takes several minutes. Add `-d` to run it in the background.
4. Open **http://127.0.0.1:8765/?token=YOUR_TOKEN** in your browser, with your token in place of `YOUR_TOKEN`.
   Without the token the page asks for it, and nothing else answers.
5. To stop it: `docker compose down` (or Ctrl+C if it runs in the terminal).

What to know about Docker:

- The port is open on this computer only (127.0.0.1). Nothing on your network can reach it unless you change
  `docker-compose.yml`.
- Your data lives in the `data/` folder next to `docker-compose.yml`, and survives rebuilds and restarts. `config/`
  and `voices/` are shared the same way.
- The app runs as user id 1000 inside the container, so the files it writes in `data/` stay yours. If `id -u`
  prints another number, set `BASIL_UID=` and `BASIL_GID=` in `.env` to what `id -u` and `id -g` print.
- Upgrading from an earlier image, which ran as root: your `data/` folder belongs to root, and the new container
  stops with "attempt to write a readonly database". Give the folders back to yourself once, then start it:
  `sudo chown -R "$(id -u):$(id -g)" data config voices`
- Your `.env` and the `data/` folder are kept out of the image itself.
- The image has no microphone or speakers. Use the mic button in the screens instead.
- Add-ons Tactwell doesn't ship go into the image, because the app's user can't install packages in a running
  container: put `EXTRA_PIP=python-kasa onnxruntime` (Kasa and Tapo, the Supertonic voice; either or both) in `.env`,
  then `docker compose up -d --build`. Run setup commands inside it, for example
  `docker compose run --rm basil python -m basil hue-pair <bridge address>`.
- Inside Docker the app doesn't count your browser as "this PC", so the screens refuse anything that is this-PC-only:
  the API key box, the phone pairing page and its QR code, Garmin sign-in and health import. To use Claude, put your
  key in `.env` as `ANTHROPIC_API_KEY=` and recreate the container (below).
- After you change `.env`, run `docker compose up -d --force-recreate` so the change applies. A reminder set before a
  time-zone change keeps the time it was set for.
- Free local chat: run Ollama on this computer and put `BASIL_LOCAL_LLM_URL=http://host.docker.internal:11434/v1`
  in `.env`. Ollama listens on 127.0.0.1 only, which the container can't reach, so start it on Docker's bridge
  address instead: `OLLAMA_HOST=172.17.0.1` (check yours with `ip -4 addr show docker0`). Don't use `0.0.0.0`:
  Ollama has no sign-in, so that opens it to your whole network. Ollama then answers only on that address, so
  point other apps on this computer at it too. Not yet tried with a real model.
- If you choose the demo house on the first run, restart once (`docker compose restart`) to turn it on.

## Your phone and other computers

Both ways listen on this computer only. To use Tactwell from a phone, see [PHONE.md](PHONE.md); on Linux, run the
`tailscale serve --bg 8765` step in a terminal.

## If something goes wrong

- `./start.sh` stops at "ensurepip is not available": install `python3-venv` (above), delete the `.venv` folder and
  run it again.
- "Port 8765 is in use, so Tactwell is probably already running": another copy, or another program, has the port. Stop it, or start this one on another port with
  `./start.sh --port 8766`.
- Docker says "Set BASIL_API_TOKEN in .env before using Docker": step 2 above.
- `python -m basil doctor` (inside the venv) reports what is set up and what is missing.
