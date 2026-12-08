# Third-party notices

What the one-zip Windows download redistributes besides Tactwell itself, and where each licence text is. The source
repository redistributes only the two fonts. This lists the versions in this build. It is a record of what the files
declare, not legal advice.

In the one-zip download, `LICENSES/THIRD-PARTY.md` is the generated list of every Python and dashboard package with its
version; `LICENSES/packages/` and `LICENSES/dashboard/` hold the licence files those packages ship.

## Python 3.14.10, Windows embeddable package (`runtime/python`)

Python Software Foundation License: `python/LICENSE.txt` (also covers bzip2, libffi, Zstandard and the Microsoft
Distributable Code). Further notices: `Python-3.14-incorporated-software.txt` (OpenSSL, expat, libffi, zlib, libmpdec,
mimalloc and others).

Texts for SQLite, LibTomMath and liblzma: `Other-licence-texts.md`.

| File | Library | Licence |
| --- | --- | --- |
| `libcrypto-3.dll`, `libssl-3.dll` | OpenSSL | Apache-2.0 (`../LICENSE`) |
| `libffi-8.dll` | libffi | MIT |
| `sqlite3.dll` | SQLite | Public domain (https://sqlite.org/copyright.html) |
| `libtommath.dll` | LibTomMath | Public domain / Unlicense (https://github.com/libtom/libtommath) |
| `_lzma.pyd` | liblzma (XZ Utils) | 0BSD / public domain (https://tukaani.org/xz/) |
| `_bz2.pyd` | bzip2 | bzip2 licence (`python/LICENSE.txt`) |
| `pyexpat.pyd`, `_elementtree.pyd` | expat | MIT |
| `_decimal.pyd` | libmpdec | BSD-2-Clause |
| `vcruntime140.dll`, `vcruntime140_1.dll` | Microsoft Visual C++ runtime | Microsoft Distributable Code |
| `msvcp140.dll`, `msvcp140_1.dll` (added for onnxruntime, not part of Python's zip) | Microsoft Visual C++ runtime | Microsoft Distributable Code |

## Native code inside Python packages

- **numpy** (`numpy.libs`): OpenBLAS (BSD-3-Clause), LAPACK (BSD-3-Clause-Open-MPI), the GCC runtime library
  (GPL-3.0-or-later WITH GCC-exception-3.1, statically linked into the OpenBLAS DLL), the Microsoft Visual C++ runtime
  (`msvcp140`), and the smaller parts listed under `packages/numpy/`.
- **Pillow**: brotli, FreeType, HarfBuzz, Little CMS, libavif, libjpeg-turbo, libpng, libwebp, OpenJPEG, libtiff,
  xz (liblzma), zlib-ng and the others in `packages/pillow/licenses/LICENSE`.
  - This software is based in part on the work of the Independent JPEG Group.
  - Portions of this software are copyright (C) The FreeType Project (https://www.freetype.org). All rights reserved.
    FreeType is used under the FreeType Project License.
  - FriBiDi (LGPL) and libimagequant (GPL) are optional features of Pillow and are not in this build.
- **cryptography**: OpenSSL, statically linked (Apache-2.0, `../LICENSE`).
- **aiohttp**: llhttp (MIT, `packages/aiohttp/licenses/vendor/llhttp/LICENSE`).
- **PyYAML**: LibYAML (MIT; by the authors named in `packages/pyyaml/`, on the same terms).
- **cffi**: libffi (MIT, `python/LICENSE.txt`).
- **cryptography, jiter, pydantic-core**: Rust libraries, listed in `Rust-crates.md`.
- **curl_cffi** (`curl_cffi.libs`, used by Garmin sign-in): curl-impersonate, libcurl, BoringSSL, zlib, brotli, Zstandard
  (taken under its BSD licence), c-ares, nghttp2, ngtcp2 and nghttp3. Texts: `curl-cffi-native.md`.
- **onnxruntime** (Microsoft, MIT; runs the speech model): its own `LICENSE` and the notices for the libraries built
  into `onnxruntime.dll` (`ThirdPartyNotices.txt`) are in `packages/onnxruntime/`. Its DLLs are signed by Microsoft.
  It needs `protobuf` (BSD-3-Clause, with the upb C library), `flatbuffers` (Apache-2.0) and `packaging`
  (Apache-2.0 OR BSD-2-Clause). `onnx-asr` (MIT) reads the model.

## Speech model (`runtime/stt/whisper-base.en`)

OpenAI's Whisper base.en, English only, converted to ONNX and quantized to 8 bits by the onnx-community project on
Hugging Face (revision 51eefc0af78b). OpenAI released the weights under the MIT License; the text and where the files
came from are next to the model, in `LICENSE` and `MODEL.json`. The files are shipped unchanged.

`certifi` (Mozilla's certificate list) is MPL-2.0 and shipped unchanged; its source is at
https://github.com/certifi/python-certifi. `garminconnect` (MIT) is an unofficial library, not made or endorsed by
Garmin. `fitparse` (MIT) ships only source; the files in the download are that source, unchanged.

## Dashboard (`hud/dist`)

- react, react-dom, scheduler (MIT): `dashboard/`.
- Tailwind CSS and Vite output (MIT): `Dashboard-build-tools.txt`.
- Geist and Geist Mono fonts (SIL Open Font License 1.1): `Geist-OFL.txt`.
- Icons and avatars are drawn by this project's own code (`scripts/make_icons.py`, `hud/src/components/avatarArt.tsx`).

## Not in the download

Ollama, language models, the downloadable voices and the optional voice packages (faster-whisper, Piper, Kokoro) are
never redistributed here. See `../NOTICE.md`.
