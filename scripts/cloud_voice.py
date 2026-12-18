"""Set up Basil's cloud voice (ElevenLabs) without the key ever being shown, pasted into a chat or logged.

    .venv\\Scripts\\python.exe scripts\\cloud_voice.py key            # The user: paste the API key at the hidden prompt
    .venv\\Scripts\\python.exe scripts\\cloud_voice.py status         # plan and characters left
    .venv\\Scripts\\python.exe scripts\\cloud_voice.py voices         # voices this account can use
    .venv\\Scripts\\python.exe scripts\\cloud_voice.py samples <dir> [voice_id ...]   # the same lines in each voice
    .venv\\Scripts\\python.exe scripts\\cloud_voice.py use <voice_id>  # make it Basil's voice (BASIL_TTS=elevenlabs)
    .venv\\Scripts\\python.exe scripts\\cloud_voice.py local          # back to the local voice (BASIL_TTS=kokoro)

"key" checks the key with the service before saving it to .env. Basil picks a change up at his next start.
"""
from __future__ import annotations

import asyncio
import getpass
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from basil import atomic  # noqa: E402

ENV = ROOT / ".env"
API = "https://api.elevenlabs.io"
MODEL = "eleven_v4_turbo"
LINES = {
    "evening": "Good evening, the user. The house is yours, and move-in is Tuesday. I'd call that a rather good week. "
               "One thing, though: the truck is booked for nine, so do try to sleep.",
    "amused": "[amused] Well. The air mattress won again, I see. [laughs] Two more nights, the user, and you're in a real bed.",
    "serious": "[serious] the user. The front door has been unlocked for twenty minutes, and nobody's home.",
}


def env_get(name: str) -> str:
    for line in ENV.read_text(encoding="utf-8").splitlines():
        if line.startswith(name + "="):
            return line.split("=", 1)[1].strip().strip('"')
    return ""


def env_set(**values: str) -> None:
    lines = ENV.read_text(encoding="utf-8").splitlines()
    for name, value in values.items():
        row = f"{name}={value}"
        at = next((i for i, line in enumerate(lines) if line.startswith(name + "=")), None)
        if at is None:
            lines.append(row)
        else:
            lines[at] = row
    atomic.write_text(ENV, "\n".join(lines) + "\n")


def call(path: str, key: str, body: dict | None = None) -> tuple[int, bytes]:
    req = urllib.request.Request(API + path, headers={"xi-api-key": key, "Content-Type": "application/json"},
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def status(key: str) -> bool:
    code, raw = call("/v1/user/subscription", key)
    if code != 200:
        print(f"The service didn't accept the key ({code}): {raw.decode(errors='replace')[:160]}")
        return False
    sub = json.loads(raw)
    used, limit = sub.get("character_count"), sub.get("character_limit")
    print(f"Plan: {sub.get('tier')} ({sub.get('status')}); characters used {used} of {limit}")
    return True


def voices(key: str) -> list[dict]:
    out, token = [], ""
    while True:
        q = {"page_size": "100", **({"next_page_token": token} if token else {})}
        code, raw = call("/v2/voices?" + urllib.parse.urlencode(q), key)
        if code != 200:
            print(f"Couldn't list voices ({code}): {raw.decode(errors='replace')[:160]}")
            return out
        page = json.loads(raw)
        out += page.get("voices", [])
        token = page.get("next_page_token") or ""
        if not page.get("has_more") or not token:
            return out


def british_men(all_voices: list[dict]) -> list[dict]:
    def fits(v: dict) -> bool:
        lab = {k: str(x).lower() for k, x in (v.get("labels") or {}).items()}
        return lab.get("gender") == "male" and ("british" in lab.get("accent", "") or "english" in lab.get("accent", ""))

    return [v for v in all_voices if fits(v)]


def render(key: str, voice_id: str, text: str) -> tuple[bytes, float]:
    sys.path.insert(0, str(ROOT))
    from basil.voice.tts import ElevenLabsTTS

    async def go() -> tuple[bytes, float]:
        tts = ElevenLabsTTS(key, voice_id, MODEL)
        t = time.perf_counter()
        try:
            audio, _mime = await tts.synthesize(text.replace("Basil", "Bahzil"))
        finally:
            await tts._http().close()
        return audio, time.perf_counter() - t

    return asyncio.run(go())


def main() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "local":
        env_set(BASIL_TTS="kokoro")
        print("Basil is back on his local voice at his next start.")
        return 0
    if cmd == "key":
        key = getpass.getpass("Paste the ElevenLabs API key (nothing shows as you paste), then Enter: ").strip()
        if not key or not status(key):
            print("Nothing was saved.")
            return 1
        env_set(ELEVENLABS_API_KEY=key, ELEVENLABS_MODEL=MODEL)
        print("Saved. Basil's voice hasn't changed yet: a voice still has to be picked.")
        return 0
    key = env_get("ELEVENLABS_API_KEY")
    if not key:
        print("No key saved yet: run the 'key' step first.")
        return 1
    if cmd == "status":
        return 0 if status(key) else 1
    if cmd == "voices":
        every = voices(key)
        men = british_men(every)
        print(f"{len(every)} voices on the account, {len(men)} British men:")
        for v in men or every:
            lab = v.get("labels") or {}
            print(f"  {v['voice_id']}  {v.get('name', '')[:34]:<34} {v.get('category', ''):<12} "
                  f"{lab.get('accent', '')}, {lab.get('age', '')}, {lab.get('descriptive') or lab.get('description') or ''}")
        return 0
    if cmd == "samples":
        out = Path(sys.argv[2])
        out.mkdir(parents=True, exist_ok=True)
        names = {v["voice_id"]: v.get("name", "") for v in voices(key)}
        given = [a.split(":", 1) for a in sys.argv[3:]]  # "voice_id" or "voice_id:label" (a shared-library voice)
        names.update({g[0]: g[1] for g in given if len(g) == 2})
        ids = [g[0] for g in given] or [v["voice_id"] for v in british_men(voices(key))[:4]]
        for vid in ids:
            label = re.sub(r"[^a-z0-9]+", "-", (names.get(vid) or vid).lower()).strip("-")[:24]
            for mood, text in LINES.items():
                try:
                    audio, took = render(key, vid, text)
                except Exception as exc:  # noqa: BLE001
                    print(f"  {label} {mood}: failed ({str(exc)[:140]})")
                    continue
                (out / f"cloud-{label}-{mood}.wav").write_bytes(audio)
                secs = max(0, len(audio) - 44) / 48000
                print(f"  {label} {mood}: {secs:.1f} s of speech back in {took:.1f} s")
        return 0
    if cmd == "use" and len(sys.argv) > 2:
        env_set(ELEVENLABS_VOICE_ID=sys.argv[2], ELEVENLABS_MODEL=MODEL, BASIL_TTS="elevenlabs")
        print("Basil speaks with that voice from his next start; Kokoro stays as his fallback.")
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
