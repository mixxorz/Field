# Field 0.7 — notices and source

Field is distributed under GNU GPL version 3 or later, without warranty. See LICENSE.
The Open Sound Meter source files in upstream/ are unchanged from
https://github.com/psmokotnin/osm/tree/1e08de2322f5e8849e1ba39e1d3993187a7cc75c/src
and carry their original copyright and license notices (Pavel Smokotnin and contributors).
Field modifications dated 2026-12-15 include generate_osm.py, the generated osm_sections.py and the Python DSP port in engine.py. Field 0.3 adapts the OSM chart logic (Copyright © 2019–2021 Pavel Smokotnin) in spectrogram.py, plots.py and compare_bands.py. Field 0.4 supplies a new two-arrow range and color mapping. Field 0.5 simplifies the controls in plots.py. Field 0.6 revises the presentation in controls.py, field.py, plots.py and reports.py. Field 0.7 changes spectrogram history duration and rendering in field.py, plots.py and spectrogram.py. Live display changes dated 2026-12-17 add intermediate meter and RTA updates and optimize history drawing in engine.py, field.py, plots.py and spectrogram.py. See PROVENANCE.md.
It uses the OSM exponential and time-exponential filter sections and A/C/Z cascade,
normalizes gain at 1 kHz, and adapts the OSM energy-domain Leq accumulator
to a 100 ms block ring with valid-duration warm-up. Fast/Slow use exponential
squared-pressure integration. Field supplies a separate original Qt desktop shell,
audio path, RTA, persistence and reporting. No OSM icons, fonts,
Qt 5 project, ASC source or proprietary measurement application assets are linked.
ASC informed the visual design, nightly scheduling and update workflow. This project is independent of those products.

This source distribution includes the preferred editable source, tests, startup
and build scripts. Keep LICENSE, notices and modifications with copies. If conveying
binaries, provide complete corresponding source under GPLv3 section 6 including
build/install scripts and any required dependency source, preserve all third-party
notices and provide required relinking/installation information. A link to upstream
alone does not provide Field's corresponding source. Local PyInstaller output is for
personal testing. Complete the platform-specific dependency and license audit before
redistributing a frozen build.

## Offline distribution

Field packaging and update changes dated 2026-12-17 use GPL-3.0-or-later. Each nightly includes the complete corresponding Field source, build workflows, OSM subset, notices and dependency pins in Field-source.zip. See NIGHTLY.md and legal/README.md for locations, dependency sources and rebuild instructions. Runtime licenses accompany the binaries under compliance. The packaged application includes the following components.

* PySide6 Essentials, Shiboken6 and Qt (Qt Company, community LGPLv3/GPL options).
* NumPy and SciPy (BSD-3-Clause, plus bundled library notices including BLAS).
* python-sounddevice (MIT), PortAudio (MIT-style), cffi (MIT), pycparser (BSD).
* Windows ASIO host (Steinberg ASIO SDK, GPLv3 and BSD helpers). See legal/Steinberg.txt and legal/README.md for notices and corresponding source.
* CPython (PSF), PyInstaller build tool (GPL with bootloader exception).
See installed distribution metadata and bundled license directories for exact terms.
* PyNaCl (Apache-2.0), libsodium (ISC), certifi (MPL-2.0 certificate bundle).

Meter numerals use Kode Mono, Copyright 2023 The Kode Mono Project Authors
(https://github.com/isaozler/kode-mono), under the SIL Open Font License 1.1.
The full license is in fonts/OFL.txt. Field bundles the unmodified variable
font from [Google Fonts](https://github.com/google/fonts/tree/909667d11fe41a8384294d064950c48c53904d27/ofl/kodemono),
renamed from KodeMono[ROND,wdth,wght].ttf to KodeMono.ttf.
SHA-256 bd7b11b37524e03e270c7a1726f08cc52cb17e8ebc3f664f9d323dfd9277b311.
