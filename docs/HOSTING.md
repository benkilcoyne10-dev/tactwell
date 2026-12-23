# Running Tactwell on weeny.cloud

**Not yet tried on a real weeny server.** Written from weeny.cloud's public pages in December 2026.

## Read this first

- Everything Tactwell stores on that server (tasks, notes, health numbers you add) is on someone else's computer.
  Running it on your own PC sends far less out.
- No house, camera, microphone or speaker there: the server runs with `HARDWARE_MODE=off`.
- The free plan sleeps after about 30 idle minutes, so reminders and scheduled write-ups would be missed.
  An always-on plan costs money. Check the current price and terms yourself.
- The account, the plan and any payment are yours to do. The script does none of them.

## Steps

1. Build the screens (not needed in the release download, which has them):
   `cd hud`, `npm ci`, `npm run build`, `cd ..`
2. Sign in and make a server: `npx weeny-cloud login`, then `npx weeny-cloud create`
3. See what would be uploaded: `python scripts/weeny_deploy.py`. Then upload: `python scripts/weeny_deploy.py --push`
4. Give the app a long random access token (and your Claude API key if you want Claude). Run these yourself and
   keep the values private:
   `npx weeny-cloud ssh "weeny env tactwell BASIL_API_TOKEN=<token>"`
   `npx weeny-cloud ssh "weeny env tactwell ANTHROPIC_API_KEY=<key>"`
5. Put it online behind weeny's sign-in: `npx weeny-cloud ssh "weeny expose tactwell 8765 --private"`
6. Check it: `python scripts/weeny_deploy.py --check https://<your address>`

Keep `--private`. Your data lives in the server's data folder and stays across uploads. Keep your own copies:
the host's backups promise no restore time.

If a step fails, `npx weeny-cloud ssh "journalctl -u weeny-tactwell -n 50"` shows the app's last messages.
