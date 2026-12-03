"""Add one stored line to Basil's local line bank (voices/lines), spoken once by his cloud voice and kept on this PC.

    .venv\\Scripts\\python.exe scripts\\add_voice_line.py <slot> <en|es> "The sentence."

The bank's voice (lines.json voice_id) is used, so the new line matches the user's recorded ones. A line already in that
slot and language moves to "<slot>_ask" (the user, Nov 29: only "Done." after a task, not "Done. Is there anything else
you need?"), so nothing he recorded is lost.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cloud_voice import ROOT, env_get, render  # noqa: E402

BANK = ROOT / "voices" / "lines"


def main() -> int:
    if len(sys.argv) != 4 or sys.argv[2] not in ("en", "es"):
        print(__doc__)
        return 1
    slot, lang, text = sys.argv[1], sys.argv[2], sys.argv[3]
    manifest = json.loads((BANK / "lines.json").read_text(encoding="utf-8"))
    audio, took = render(env_get("ELEVENLABS_API_KEY"), manifest["voice_id"], text)
    if audio[:4] != b"RIFF":
        print("the service didn't send audio Basil's speakers can play; nothing saved")
        return 1
    for row in manifest["lines"]:
        if row["slot"] == slot and row["lang"] == lang:
            row["slot"] = f"{slot}_ask"
    name = f"{lang}/{slot}_short.wav" if (BANK / lang / f"{slot}.wav").exists() else f"{lang}/{slot}.wav"
    (BANK / name).write_bytes(audio)
    seconds = round(max(0, len(audio) - 44) / 48000, 2)
    manifest["lines"].append({"slot": slot, "lang": lang, "text": text, "file": name, "seconds": seconds,
                              "source": "generated"})
    (BANK / "lines.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{name}: {seconds} s, back in {took:.1f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
