# Field 0.8 — notices and source

Field is distributed under GNU GPL version 3 or later, without warranty. See LICENSE.
Field is an independent Rust/GPUI application. Its DSP derives in part from
[Open Sound Meter](https://github.com/psmokotnin/osm/tree/1e08de2322f5e8849e1ba39e1d3993187a7cc75c)
by Pavel Smokotnin and contributors, also under GPL-3.0-or-later. Field does
not link the OSM application or use a Qt or Python runtime.

* OSM weighting code, copyright © 2022 Pavel Smokotnin. The two unchanged files
  in `upstream/` retain their original notices. Field uses their filter equations
  to generate the A and C weighting coefficients in `src/sections.json`.
* Meter and Leq references, copyright © 2018 and 2023 Pavel Smokotnin. Field
  adapts energy-domain calculations to 100 ms rolling blocks and uses exponential
  squared-pressure integration for Fast and Slow.
* OSM chart logic, copyright © 2019–2021 Pavel Smokotnin. Field adapts the
  frequency-center calculation and uses its own weighting, raster and controls.

Field modifications began on 2026-12-15. The December 2026 Rust port implements
the measurement path in `src/dsp.rs`, the spectrogram display in `src/raster.rs`
and the user interface in `src/ui.rs` and `src/ui/`. See [PROVENANCE.md](PROVENANCE.md)
for the pinned originals and the generator. ASC informed the visual design,
nightly scheduling and update workflow. Field uses its own branding and assets.

This source distribution includes the preferred editable source, tests, startup
and build scripts. Keep LICENSE, notices and modifications with copies. If conveying
binaries, provide complete corresponding source under GPLv3 section 6 including
build/install scripts and any required dependency source, preserve all third-party
notices and provide required relinking/installation information. A link to upstream
alone does not provide Field's corresponding source.

## Native distribution

Each package includes Field-source.zip and third-party notices. Supply Field-Rust-source.zip alongside it. See legal/README.md for rebuilding.

* GPUI Kit 0.6.1 and GPUI (Apache-2.0), RustFFT, Rust libraries and their transitive dependencies. See compliance/third-party/crates.txt and the accompanying per-crate notices.
* PortAudio (MIT-style). Windows ASIO host (Steinberg ASIO SDK, GPLv3 and BSD helpers). See legal/Steinberg.txt and legal/README.md for notices and corresponding source.

Meter numerals use Kode Mono, Copyright 2023 The Kode Mono Project Authors
(https://github.com/isaozler/kode-mono), under the SIL Open Font License 1.1.
The full license is in fonts/OFL.txt. Field bundles the unmodified variable
font from [Google Fonts](https://github.com/google/fonts/tree/909667d11fe41a8384294d064950c48c53904d27/ofl/kodemono),
renamed from KodeMono[ROND,wdth,wght].ttf to KodeMono.ttf.
SHA-256 bd7b11b37524e03e270c7a1726f08cc52cb17e8ebc3f664f9d323dfd9277b311.

The live meter uses a static SemiBold instance so platforms without variable
font weight selection render the same digits. Reproduce it with fontTools 4.61.1
under the same OFL terms for the resulting font.

```
fonttools varLib.instancer fonts/KodeMono.ttf wght=600 wdth=100 ROND=0 --update-name-table --no-recalc-timestamp -o fonts/KodeMono-SemiBold.ttf
```
