# Rust libraries compiled into three Python packages

Taken from the software bill of materials (SBOM) that each wheel carries in its `dist-info/sboms` folder. Where a crate
offers a choice, Tactwell takes MIT, or Apache-2.0 where MIT is not offered. No GPL or LGPL option is taken.

Licence texts: Apache-2.0 is `../LICENSE`. Unicode License V3 is in `Python-3.14-incorporated-software.txt` under
"Unicode Character Database". MIT and BSD-3-Clause are below. The LLVM exception (`target-lexicon`) and
Unicode-DFS-2016 (`unicode-ident` 1.0.12) are in `Other-licence-texts.md`. "Authors" is the names the SBOM declares,
without addresses; it
is not the copyright line from each crate's own licence file, which is not collected here.

| Package | Crate | Version | Declared licence | Authors |
| --- | --- | --- | --- | --- |
| cryptography | cryptography-cffi | 0.50.2 | Apache-2.0 OR BSD-3-Clause | The cryptography developers |
| cryptography | cryptography-crypto | 0.50.2 | Apache-2.0 OR BSD-3-Clause | The cryptography developers |
| cryptography | cryptography-keepalive | 0.50.2 | Apache-2.0 OR BSD-3-Clause | The cryptography developers |
| cryptography | cryptography-key-parsing | 0.50.2 | Apache-2.0 OR BSD-3-Clause | The cryptography developers |
| cryptography | cryptography-openssl | 0.50.2 | Apache-2.0 OR BSD-3-Clause | The cryptography developers |
| cryptography | cryptography-x509 | 0.50.2 | Apache-2.0 OR BSD-3-Clause | The cryptography developers |
| cryptography | cryptography-x509-verification | 0.50.2 | Apache-2.0 OR BSD-3-Clause | The cryptography developers |
| cryptography | asn1 | 0.24.1 | BSD-3-Clause | Alex Gaynor |
| cryptography | asn1_derive | 0.24.1 | BSD-3-Clause | Alex Gaynor |
| cryptography | base64 | 0.23.0 | MIT OR Apache-2.0 | Marshall Pierce |
| cryptography | bitflags | 2.13.1 | MIT OR Apache-2.0 | The Rust Project Developers |
| cryptography | cc | 1.4.0 | MIT OR Apache-2.0 | Alex Crichton |
| cryptography | cfg-if | 1.0.4 | MIT OR Apache-2.0 | Alex Crichton |
| cryptography | find-msvc-tools | 0.1.9 | MIT OR Apache-2.0 |  |
| cryptography | foreign-types-shared | 0.1.1 | MIT OR Apache-2.0 | Steven Fackler |
| cryptography | foreign-types | 0.3.2 | MIT OR Apache-2.0 | Steven Fackler |
| cryptography | heck | 0.5.0 | MIT OR Apache-2.0 |  |
| cryptography | itoa | 1.0.18 | MIT OR Apache-2.0 | David Tolnay |
| cryptography | libc | 0.2.189 | MIT OR Apache-2.0 |  |
| cryptography | once_cell | 1.21.4 | MIT OR Apache-2.0 | Aleksey Kladov |
| cryptography | openssl-macros | 0.1.1 | MIT OR Apache-2.0 |  |
| cryptography | openssl-sys | 0.9.117 | MIT | Alex Crichton, Steven Fackler |
| cryptography | openssl | 0.10.81 | Apache-2.0 | Steven Fackler |
| cryptography | pem | 4.0.0 | MIT | Jonathan Creekmore |
| cryptography | pkg-config | 0.3.33 | MIT OR Apache-2.0 | Alex Crichton |
| cryptography | portable-atomic | 1.14.0 | Apache-2.0 OR MIT |  |
| cryptography | proc-macro2 | 1.0.107 | MIT OR Apache-2.0 | David Tolnay, Alex Crichton |
| cryptography | pyo3-build-config | 0.29.2 | MIT OR Apache-2.0 | PyO3 Project and Contributors <https://github.com/PyO3> |
| cryptography | pyo3-ffi | 0.29.2 | MIT OR Apache-2.0 | PyO3 Project and Contributors <https://github.com/PyO3> |
| cryptography | pyo3-macros-backend | 0.29.2 | MIT OR Apache-2.0 | PyO3 Project and Contributors <https://github.com/PyO3> |
| cryptography | pyo3-macros | 0.29.2 | MIT OR Apache-2.0 | PyO3 Project and Contributors <https://github.com/PyO3> |
| cryptography | pyo3 | 0.29.2 | MIT OR Apache-2.0 | PyO3 Project and Contributors <https://github.com/PyO3> |
| cryptography | quote | 1.0.47 | MIT OR Apache-2.0 | David Tolnay |
| cryptography | self_cell | 1.3.0 | Apache-2.0 OR GPL-2.0-only | Lukas Bergdoll |
| cryptography | shlex | 2.0.1 | MIT OR Apache-2.0 | comex, Fenhl, Adrian Taylor, Alex Touchet, Daniel Parks, Garrett Berg |
| cryptography | syn | 2.0.119 | MIT OR Apache-2.0 | David Tolnay |
| cryptography | target-lexicon | 0.13.5 | Apache-2.0 WITH LLVM-exception | Dan Gohman |
| cryptography | unicode-ident | 1.0.24 | (MIT OR Apache-2.0) AND Unicode-3.0 | David Tolnay |
| cryptography | vcpkg | 0.2.15 | MIT OR Apache-2.0 | Jim McGrath |
| jiter | jiter | 0.19.0 | MIT | Samuel Colvin |
| jiter | ahash | 0.8.12 | MIT OR Apache-2.0 | Tom Kaitchuck |
| jiter | autocfg | 1.5.1 | Apache-2.0 OR MIT | Josh Stone |
| jiter | bitvec | 1.1.1 | MIT |  |
| jiter | cfg-if | 1.0.4 | MIT OR Apache-2.0 | Alex Crichton |
| jiter | funty | 2.0.0 | MIT | myrrlyn |
| jiter | getrandom | 0.3.4 | MIT OR Apache-2.0 | The Rand Project Developers |
| jiter | heck | 0.5.0 | MIT OR Apache-2.0 |  |
| jiter | lexical-parse-float | 1.0.6 | MIT OR Apache-2.0 | Alex Huszagh |
| jiter | lexical-parse-integer | 1.0.6 | MIT OR Apache-2.0 | Alex Huszagh |
| jiter | lexical-util | 1.0.7 | MIT OR Apache-2.0 | Alex Huszagh |
| jiter | libc | 0.2.189 | MIT OR Apache-2.0 |  |
| jiter | num-bigint | 0.4.8 | MIT OR Apache-2.0 | The Rust Project Developers |
| jiter | num-integer | 0.1.47 | MIT OR Apache-2.0 | The Rust Project Developers |
| jiter | num-traits | 0.2.19 | MIT OR Apache-2.0 | The Rust Project Developers |
| jiter | once_cell | 1.21.4 | MIT OR Apache-2.0 | Aleksey Kladov |
| jiter | portable-atomic | 1.15.0 | Apache-2.0 OR MIT |  |
| jiter | proc-macro2 | 1.0.107 | MIT OR Apache-2.0 | David Tolnay, Alex Crichton |
| jiter | pyo3-build-config | 0.30.1 | MIT OR Apache-2.0 | PyO3 Project and Contributors <https://github.com/PyO3> |
| jiter | pyo3-ffi | 0.30.1 | MIT OR Apache-2.0 | PyO3 Project and Contributors <https://github.com/PyO3> |
| jiter | pyo3-macros-backend | 0.30.1 | MIT OR Apache-2.0 | PyO3 Project and Contributors <https://github.com/PyO3> |
| jiter | pyo3-macros | 0.30.1 | MIT OR Apache-2.0 | PyO3 Project and Contributors <https://github.com/PyO3> |
| jiter | pyo3 | 0.30.1 | MIT OR Apache-2.0 | PyO3 Project and Contributors <https://github.com/PyO3> |
| jiter | quote | 1.0.47 | MIT OR Apache-2.0 | David Tolnay |
| jiter | r-efi | 5.3.0 | MIT OR Apache-2.0 OR LGPL-2.1-or-later |  |
| jiter | radium | 0.7.0 | MIT | Nika Layzell, myrrlyn |
| jiter | smallvec | 1.15.2 | MIT OR Apache-2.0 | The Servo Project Developers |
| jiter | syn | 2.0.119 | MIT OR Apache-2.0 | David Tolnay |
| jiter | syn | 3.0.3 | MIT OR Apache-2.0 | David Tolnay |
| jiter | tap | 1.0.1 | MIT | Elliott Linder, myrrlyn |
| jiter | target-lexicon | 0.13.5 | Apache-2.0 WITH LLVM-exception | Dan Gohman |
| jiter | unicode-ident | 1.0.24 | (MIT OR Apache-2.0) AND Unicode-3.0 | David Tolnay |
| jiter | version_check | 0.9.5 | MIT OR Apache-2.0 | Sergio Benitez |
| jiter | wasip2 | 1.0.4+wasi-0.2.12 | Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT |  |
| jiter | wit-bindgen | 0.57.1 | Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT | Alex Crichton |
| jiter | wyz | 0.5.1 | MIT | myrrlyn |
| jiter | zerocopy-derive | 0.8.56 | BSD-2-Clause OR Apache-2.0 OR MIT |  |
| jiter | zerocopy | 0.8.56 | BSD-2-Clause OR Apache-2.0 OR MIT |  |
| pydantic_core | ahash | 0.8.12 | MIT OR Apache-2.0 | Tom Kaitchuck |
| pydantic_core | aho-corasick | 1.1.3 | Unlicense OR MIT | Andrew Gallant |
| pydantic_core | arrayvec | 0.7.8 | MIT OR Apache-2.0 | bluss |
| pydantic_core | autocfg | 1.3.0 | Apache-2.0 OR MIT | Josh Stone |
| pydantic_core | base64 | 0.23.1 | MIT OR Apache-2.0 | Marshall Pierce |
| pydantic_core | bitflags | 2.9.1 | MIT OR Apache-2.0 | The Rust Project Developers |
| pydantic_core | bitvec | 1.0.1 | MIT |  |
| pydantic_core | bumpalo | 3.19.0 | MIT OR Apache-2.0 | Nick Fitzgerald |
| pydantic_core | cfg-if | 1.0.0 | MIT OR Apache-2.0 | Alex Crichton |
| pydantic_core | displaydoc | 0.2.5 | MIT OR Apache-2.0 | Jane Lusby |
| pydantic_core | enum_dispatch | 0.3.13 | MIT OR Apache-2.0 | Anton Lazarev <https://antonok.com> |
| pydantic_core | equivalent | 1.0.3 | Apache-2.0 OR MIT |  |
| pydantic_core | foldhash | 0.2.0 | Zlib | Orson Peters |
| pydantic_core | form_urlencoded | 1.2.2 | MIT OR Apache-2.0 | The rust-url developers |
| pydantic_core | funty | 2.0.0 | MIT | myrrlyn |
| pydantic_core | getrandom | 0.3.3 | MIT OR Apache-2.0 | The Rand Project Developers |
| pydantic_core | hashbrown | 0.17.1 | MIT OR Apache-2.0 |  |
| pydantic_core | heck | 0.5.0 | MIT OR Apache-2.0 |  |
| pydantic_core | hex | 0.4.3 | MIT OR Apache-2.0 | KokaKiwi |
| pydantic_core | icu_collections | 1.5.0 | Unicode-3.0 | The ICU4X Project Developers |
| pydantic_core | icu_locid | 1.5.0 | Unicode-3.0 | The ICU4X Project Developers |
| pydantic_core | icu_locid_transform | 1.5.0 | Unicode-3.0 | The ICU4X Project Developers |
| pydantic_core | icu_locid_transform_data | 1.5.0 | Unicode-3.0 | The ICU4X Project Developers |
| pydantic_core | icu_normalizer | 1.5.0 | Unicode-3.0 | The ICU4X Project Developers |
| pydantic_core | icu_normalizer_data | 1.5.0 | Unicode-3.0 | The ICU4X Project Developers |
| pydantic_core | icu_properties | 1.5.1 | Unicode-3.0 | The ICU4X Project Developers |
| pydantic_core | icu_properties_data | 1.5.0 | Unicode-3.0 | The ICU4X Project Developers |
| pydantic_core | icu_provider | 1.5.0 | Unicode-3.0 | The ICU4X Project Developers |
| pydantic_core | icu_provider_macros | 1.5.0 | Unicode-3.0 | The ICU4X Project Developers |
| pydantic_core | idna | 1.1.0 | MIT OR Apache-2.0 | The rust-url developers |
| pydantic_core | idna_adapter | 1.2.0 | Apache-2.0 OR MIT | The rust-url developers |
| pydantic_core | indexmap | 2.14.0 | Apache-2.0 OR MIT |  |
| pydantic_core | itoa | 1.0.11 | MIT OR Apache-2.0 | David Tolnay |
| pydantic_core | jiter | 0.19.0 | MIT | Samuel Colvin |
| pydantic_core | js-sys | 0.3.77 | MIT OR Apache-2.0 | The wasm-bindgen Developers |
| pydantic_core | lexical-parse-float | 1.0.6 | MIT OR Apache-2.0 | Alex Huszagh |
| pydantic_core | lexical-parse-integer | 1.0.6 | MIT OR Apache-2.0 | Alex Huszagh |
| pydantic_core | lexical-util | 1.0.7 | MIT OR Apache-2.0 | Alex Huszagh |
| pydantic_core | libc | 0.2.185 | MIT OR Apache-2.0 | The Rust Project Developers |
| pydantic_core | litemap | 0.7.3 | Unicode-3.0 | The ICU4X Project Developers |
| pydantic_core | log | 0.4.27 | MIT OR Apache-2.0 | The Rust Project Developers |
| pydantic_core | lru | 0.18.5 | MIT | Jerome Froelich |
| pydantic_core | memchr | 2.7.4 | Unlicense OR MIT | Andrew Gallant, bluss |
| pydantic_core | num-bigint | 0.4.6 | MIT OR Apache-2.0 | The Rust Project Developers |
| pydantic_core | num-integer | 0.1.46 | MIT OR Apache-2.0 | The Rust Project Developers |
| pydantic_core | num-traits | 0.2.19 | MIT OR Apache-2.0 | The Rust Project Developers |
| pydantic_core | once_cell | 1.21.3 | MIT OR Apache-2.0 | Aleksey Kladov |
| pydantic_core | percent-encoding | 2.3.2 | MIT OR Apache-2.0 | The rust-url developers |
| pydantic_core | portable-atomic | 1.6.0 | Apache-2.0 OR MIT |  |
| pydantic_core | proc-macro2 | 1.0.107 | MIT OR Apache-2.0 | David Tolnay, Alex Crichton |
| pydantic_core | pyo3-build-config | 0.30.1 | MIT OR Apache-2.0 | PyO3 Project and Contributors <https://github.com/PyO3> |
| pydantic_core | pyo3-ffi | 0.30.1 | MIT OR Apache-2.0 | PyO3 Project and Contributors <https://github.com/PyO3> |
| pydantic_core | pyo3-macros-backend | 0.30.1 | MIT OR Apache-2.0 | PyO3 Project and Contributors <https://github.com/PyO3> |
| pydantic_core | pyo3-macros | 0.30.1 | MIT OR Apache-2.0 | PyO3 Project and Contributors <https://github.com/PyO3> |
| pydantic_core | pyo3 | 0.30.1 | MIT OR Apache-2.0 | PyO3 Project and Contributors <https://github.com/PyO3> |
| pydantic_core | quote | 1.0.44 | MIT OR Apache-2.0 | David Tolnay |
| pydantic_core | r-efi | 5.2.0 | MIT OR Apache-2.0 OR LGPL-2.1-or-later |  |
| pydantic_core | radium | 0.7.0 | MIT | Nika Layzell, myrrlyn |
| pydantic_core | regex-automata | 0.4.18 | MIT OR Apache-2.0 | The Rust Project Developers, Andrew Gallant |
| pydantic_core | regex-syntax | 0.8.11 | MIT OR Apache-2.0 | The Rust Project Developers, Andrew Gallant |
| pydantic_core | regex | 1.13.1 | MIT OR Apache-2.0 | The Rust Project Developers, Andrew Gallant |
| pydantic_core | serde | 1.0.229 | MIT OR Apache-2.0 | Erick Tryzelaar, David Tolnay |
| pydantic_core | serde_core | 1.0.229 | MIT OR Apache-2.0 | Erick Tryzelaar, David Tolnay |
| pydantic_core | serde_derive | 1.0.229 | MIT OR Apache-2.0 | Erick Tryzelaar, David Tolnay |
| pydantic_core | serde_json | 1.0.151 | MIT OR Apache-2.0 | Erick Tryzelaar, David Tolnay |
| pydantic_core | smallvec | 1.16.2 | MIT OR Apache-2.0 | The Servo Project Developers |
| pydantic_core | speedate | 0.18.0 | MIT | Samuel Colvin |
| pydantic_core | stable_deref_trait | 1.2.0 | MIT OR Apache-2.0 | Robert Grosse |
| pydantic_core | strum | 0.28.0 | MIT | Peter Glotfelty |
| pydantic_core | strum_macros | 0.28.0 | MIT | Peter Glotfelty |
| pydantic_core | syn | 2.0.82 | MIT OR Apache-2.0 | David Tolnay |
| pydantic_core | syn | 3.0.6 | MIT OR Apache-2.0 | David Tolnay |
| pydantic_core | synstructure | 0.13.1 | MIT | Nika Layzell |
| pydantic_core | tap | 1.0.1 | MIT | Elliott Linder, myrrlyn |
| pydantic_core | target-lexicon | 0.13.4 | Apache-2.0 WITH LLVM-exception | Dan Gohman |
| pydantic_core | tinystr | 0.7.6 | Unicode-3.0 | The ICU4X Project Developers |
| pydantic_core | unicode-ident | 1.0.12 | (MIT OR Apache-2.0) AND Unicode-DFS-2016 | David Tolnay |
| pydantic_core | url | 2.5.8 | MIT OR Apache-2.0 | The rust-url developers |
| pydantic_core | utf16_iter | 1.0.5 | Apache-2.0 OR MIT | Henri Sivonen |
| pydantic_core | utf8_iter | 1.0.4 | Apache-2.0 OR MIT | Henri Sivonen |
| pydantic_core | uuid | 1.23.4 | Apache-2.0 OR MIT | Ashley Mannix, Dylan DPC, Hunar Roop Kahlon |
| pydantic_core | version_check | 0.9.5 | MIT OR Apache-2.0 | Sergio Benitez |
| pydantic_core | wasi | 0.14.2+wasi-0.2.4 | Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT | The Cranelift Project Developers |
| pydantic_core | wasm-bindgen-backend | 0.2.100 | MIT OR Apache-2.0 | The wasm-bindgen Developers |
| pydantic_core | wasm-bindgen-macro-support | 0.2.100 | MIT OR Apache-2.0 | The wasm-bindgen Developers |
| pydantic_core | wasm-bindgen-macro | 0.2.100 | MIT OR Apache-2.0 | The wasm-bindgen Developers |
| pydantic_core | wasm-bindgen-shared | 0.2.100 | MIT OR Apache-2.0 | The wasm-bindgen Developers |
| pydantic_core | wasm-bindgen | 0.2.100 | MIT OR Apache-2.0 | The wasm-bindgen Developers |
| pydantic_core | wit-bindgen-rt | 0.39.0 | Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT |  |
| pydantic_core | write16 | 1.0.0 | Apache-2.0 OR MIT |  |
| pydantic_core | writeable | 0.5.5 | Unicode-3.0 | The ICU4X Project Developers |
| pydantic_core | wyz | 0.5.1 | MIT | myrrlyn |
| pydantic_core | yoke-derive | 0.7.4 | Unicode-3.0 | Manish Goregaokar |
| pydantic_core | yoke | 0.7.4 | Unicode-3.0 | Manish Goregaokar |
| pydantic_core | zerocopy-derive | 0.8.25 | BSD-2-Clause OR Apache-2.0 OR MIT | Joshua Liebow-Feeser, Jack Wrenn |
| pydantic_core | zerocopy | 0.8.25 | BSD-2-Clause OR Apache-2.0 OR MIT | Joshua Liebow-Feeser, Jack Wrenn |
| pydantic_core | zerofrom-derive | 0.1.4 | Unicode-3.0 | Manish Goregaokar |
| pydantic_core | zerofrom | 0.1.4 | Unicode-3.0 | Manish Goregaokar |
| pydantic_core | zerovec-derive | 0.10.3 | Unicode-3.0 | Manish Goregaokar |
| pydantic_core | zerovec | 0.10.4 | Unicode-3.0 | The ICU4X Project Developers |
| pydantic_core | zmij | 1.0.6 | MIT | David Tolnay |

## MIT License

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

## BSD 3-Clause (asn1, asn1_derive)

Redistribution and use in source and binary forms, with or without modification, are permitted provided that the
following conditions are met: (1) redistributions of source code must retain the copyright notice, this list of
conditions and the disclaimer; (2) redistributions in binary form must reproduce the copyright notice, this list of
conditions and the disclaimer in the documentation or other materials provided with the distribution; (3) neither the
name of the copyright holder nor the names of its contributors may be used to endorse or promote products derived from
this software without specific prior written permission. THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND
CONTRIBUTORS "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES ARE DISCLAIMED, AS ARE ALL LIABILITIES FOR ANY DAMAGES
ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE.
