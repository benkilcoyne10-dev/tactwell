# Notices

Copyright 2026 Kilcoyne Coaching

Tactwell's own code (code name Basil) is licensed under the Apache License 2.0 (see `LICENSE`).

The one-zip Windows download also carries Python, Python packages and the built dashboard. Their notices are in
`LICENSES/THIRD-PARTY-NOTICES.md`.

# Third-party notices

This file lists what Basil bundles or depends on and the license each package declares. It is a record of what the
package metadata says, taken from `requirements.lock` and `hud/package-lock.json` at the time of writing. It is not a
legal conclusion about how any license applies to a particular use or distribution.

## Bundled assets

- **Geist and Geist Mono** (six `.woff2` files in `hud/public/fonts/`), served by Basil itself so the page makes no
  request to a font host. Licensed under the SIL Open Font License 1.1. The license text is in
  `LICENSES/Geist-OFL.txt`, copied from the upstream repository (https://github.com/vercel/geist-font). I did not
  verify that the bundled files are the same release as that text.
- **Avatars** (leaf, orbit, house): drawn in code for this project (`hud/src/components/avatarArt.tsx`),
  not copied from an image or icon set. The "Tact" avatar (stored as "mark") is the existing product mark.
- **Avatar badges** (wave, sprout, lantern, owl, moon, kite, pebble, acorn): SVG files made for this project, in
  `hud/src/assets/avatars/`. They have not been compared against other icon sets.
- **Icons** (`hud/public/*.png`, `favicon.svg`): drawn in code for this project by `scripts/make_icons.py`.

## Speech model (downloaded to your PC, not bundled)

- **NVIDIA Parakeet TDT 0.6B v2** (https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2), licensed under
  CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/). Used in the int8 ONNX conversion by Ilya Stupakov
  (https://huggingface.co/istupakov/parakeet-tdt-0.6b-v2-onnx), also marked CC BY 4.0.
- It runs through `onnx-asr` (MIT, copyright Ilya Stupakov).

## Speech model in the one-zip Windows download

- **OpenAI Whisper base.en** (https://github.com/openai/whisper, MIT License), in the int8 ONNX conversion by the
  onnx-community project (https://huggingface.co/onnx-community/whisper-base.en). It ships in `runtime/stt/` with its
  `LICENSE` and `MODEL.json`, and runs through `onnx-asr` and Microsoft's `onnxruntime` (MIT). Details in
  `LICENSES/THIRD-PARTY-NOTICES.md`.

## Optional voice you download yourself

- The Supertonic model (version 1) by Supertone Inc., BigScience Open RAIL-M license, with use restrictions. It is
  not part of this software or its zip: `python -m basil voice-download` fetches it from
  https://huggingface.co/Supertone/supertonic after showing the terms. `basil/voice/supertonic.py` runs it following
  Supertone's sample code (MIT, https://github.com/supertone-inc/supertonic).

## Python packages with a copyleft or unusual declared license

- **Not installed by default.** `piper-tts` (GPL-3.0-or-later), `phonemizer-fork` (GPL) and `espeakng-loader` (the
  loader is MIT upstream but bundles the GPL-3.0 espeak-ng library) come in through the optional
  `requirements-voice-gpl.txt` (`voice-gpl` extra), together with `kokoro-onnx` (MIT, but it depends on the other
  three). They are left out of `requirements.lock`, the `voice` extra and the `all` extra so the default install
  carries no GPL code. If you install them you combine Basil with GPL software; check what that means for how you
  distribute your copy. Without them the voice is the browser's built-in speech.
- **Not installed by default.** `python-kasa` (GPL-3.0-or-later), for TP-Link Kasa and Tapo devices. It is in no
  requirements file or extra and is not shipped; you install it yourself with `pip install python-kasa`.
- **Optional `voice` and `all` extras.** `faster-whisper` depends on `av` (PyAV, declares BSD-3-Clause). Its
  Windows wheel (19.0.2) ships FFmpeg libraries that include `libx264` and `libx265`, which their projects publish
  under the GPL. Tactwell does not redistribute them; pip downloads them to your PC. Check what that means before
  you distribute a copy that contains them.
- MPL-2.0: `certifi` (in the default install since Garmin support; its source is at
  https://github.com/certifi/python-certifi), `py-vapid`, `pywebpush`, `tqdm` (MPL-2.0 AND MIT).

## Python packages whose metadata declares no license

The installed package metadata has no license field for these. What each project publishes elsewhere has not been
checked here, so treat the license as unconfirmed:

- `vosk` 0.3.45 (upstream publishes Apache-2.0)

## HUD (npm) packages

Runtime: `react` and `react-dom` (MIT). Everything else in `hud/package-lock.json` is a build-time tool: MIT,
Apache-2.0, MPL-2.0 (`lightningcss` platform builds), 0BSD, ISC, BSD-3-Clause and BlueOak-1.0.0.

## Everything else

All other packages in `requirements.lock` declare MIT, BSD, Apache-2.0, PSF, ISC or a combination of those.
Regenerate this list with `scripts/lock_python.py` and the package metadata when the lock changes.
