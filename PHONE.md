# Tactwell on your phone (Android and iPhone)

No app store, no developer account, nothing to download from us: your phone's browser puts the screens on its home
screen. Tactwell keeps running on your PC, so the PC has to be on and awake.

**Tried so far:** automated tests only. Not yet tried on a real Android phone or iPhone.

## The private way: Tailscale (recommended)

Tailscale makes a private network between your own devices and gives your PC a real `https` address. It is free for
personal use and needs an account that only you can create. Nothing is opened to the internet and you change no
router or firewall settings. Never use `tailscale funnel`: that one does publish to the internet.

### One tap

The **Connect a phone** button has automated tests only. It has not yet been tried on a real phone.

`Install Tactwell.cmd` offers to install Tailscale on the PC (one of the parts it lists; type its number to leave it
out): it uses winget and Tailscale's own signed installer, which installs for the whole PC, so Windows asks for an
administrator once. It then opens Tailscale's own app for you to sign in there, and waits for that (Enter stops
waiting). It never signs in for you. Its last step, **Pair your phone**, presses Connect a phone for you and shows the
QR code in the install window; it is cleared from the window once you press Enter after scanning.

It needs Tailscale installed and signed in on both the PC and the phone, with MagicDNS and HTTPS certificates turned
on for your Tailscale account. The button tells you which of these is missing; it can't do them for you.

1. Install Tailscale on the phone (App Store or Google Play), sign in and turn it on.
2. In Tactwell on the PC, open **Connections**, **This phone**, and press **Connect a phone**.
3. If it asks for something, do that one thing and press **Connect again**:
   - **Install Tailscale**: get it for the PC from tailscale.com/download and sign in with the same account as the
     phone.
   - **Open Tailscale and sign in**: click the Tailscale icon in the taskbar and sign in.
   - **HTTPS**: in the Tailscale admin page (login.tailscale.com/admin/dns), under DNS, turn on MagicDNS and HTTPS
     Certificates. Certificates are listed in a public log, so your PC's Tailscale name becomes visible there. Give
     the PC a name you don't mind.
4. Scan the QR code with the phone's camera. Don't share the code or a photo of it.

What the button does for you: if no API token is set, it makes one and keeps it sealed in Tactwell's database (it
never edits `.env`; a token you put in `.env` always wins). It runs `tailscale serve --bg 8765`, never `funnel`.
Each press that reaches the QR code gives that phone its own key. If the phone is lost, revoke that key under
Systems, Device keys. The button only works on the PC itself.

### If the button doesn't work

1. On the PC, open `.env` and set `BASIL_API_TOKEN=` to a long random string. Restart Tactwell. This is required:
   without it, other devices are refused.
2. Install Tailscale on the PC (tailscale.com/download) and sign in.
3. Install Tailscale on the phone (App Store or Google Play), sign in with the same account and turn it on.
4. In the Tailscale admin page, under DNS, turn on MagicDNS and HTTPS certificates. Certificates are listed in a
   public log, so your PC's Tailscale name becomes visible there. Give the PC a name you don't mind.
5. On the PC, in PowerShell: `tailscale serve --bg 8765`
6. On the phone, open the address the **This phone** card shows (it starts with `https://` and ends in `.ts.net`)
   and paste the token from step 1 when it asks. Don't share the token.

## Add it to the home screen

**Android (Chrome):** open the address, then menu (three dots), **Install app** or **Add to Home screen**.

**iPhone and iPad (Safari):** open the address, then **Share**, **Add to Home Screen**.
The home-screen app does not share Safari's sign-in, so it asks once. Paste the full link or the token. To copy the
link, point the Camera at the QR code, press and hold the link it shows, and choose Copy Link.

## What needs https

| Feature | Home network, plain http | Tailscale https |
|---|---|---|
| Screens and typed chat | yes | yes |
| Microphone and camera | no | yes |
| Notifications | no | yes (iPhone: only from the home-screen app, iOS 16.4 or later) |
| Install as an app | iPhone: a shortcut only | yes |

## Home network only, without Tailscale

Set `BASIL_API_TOKEN` and `BASIL_HOST=0.0.0.0` in `.env`, restart, and open `http://<PC address>:8765/?token=...` on
the phone while on the same Wi-Fi. Windows Firewall may ask: allow private networks only. Traffic is not encrypted
on your Wi-Fi, and the table above shows what you lose. Do not forward this port on your router.

## Lost phone

Systems, Device keys: give each phone its own key, then revoke that one if it goes missing.
