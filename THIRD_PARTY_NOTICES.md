# Third-party notices

## Open Sound Meter

[Open Sound Meter](https://github.com/psmokotnin/osm/tree/1e08de2322f5e8849e1ba39e1d3993187a7cc75c/src)
by Pavel Smokotnin and contributors is licensed under [GPL-3.0-or-later](LICENSE).

Field is an independent Rust/GPUI application. Its DSP is derived in part from
Open Sound Meter. Field does not link or bundle the Open Sound Meter application.

- A/C weighting © 2022 Pavel Smokotnin. Field adapts the exponential filter
  design in `math/weighting.h` and `math/weighting.cpp` to Rust with double
  precision and normalization at 1 kHz.
- Meter and Leq calculations © 2018, 2023 Pavel Smokotnin. Field uses exponential
  time weighting and rolling energy averages.
- Chart algorithms © 2019–2021 Pavel Smokotnin. Field adapts the octave band
  centers from `chart/frequencybasedserieshelper.cpp`.

Field modifications began 15 December 2026. See `src/dsp.rs` and `src/dsp/weighting.rs`.

## Audio libraries

- [PortAudio](https://github.com/PortAudio/portaudio/tree/628552cae0e9fefc3d035cc86ad93fa7574928cf)
  © 1999–2006 Ross Bencina and Phil Burk. [License](legal/PortAudio.txt).
- [ASIO SDK](https://www.steinberg.net/developers/asiosdk-open/) © 2026 Steinberg
  Media Technologies GmbH. Field uses the GPL version 3 option for the SDK
  interface and retains the [BSD notices for the host helpers](legal/Steinberg.txt).
  The ASIO-enabled Windows combination is distributed under GPLv3. ASIO is a
  trademark of Steinberg Media Technologies GmbH. No driver is included.

Field's December 2026 Windows build changes for ABI compatibility, clock
preservation and channel discovery are in `packaging_src/asio.py`. The original
build inputs are in `upstream/`.

## Kode Mono

Copyright 2023 The Kode Mono Project Authors (https://github.com/isaozler/kode-mono).
The [variable font](https://github.com/google/fonts/tree/909667d11fe41a8384294d064950c48c53904d27/ofl/kodemono)
and Field's static SemiBold instance use the SIL Open Font License 1.1.
See `fonts/OFL.txt` in the source or `OFL.txt` in the installed notices.

## Rust dependencies

The distribution includes a dependency list in `third-party/crates.txt`,
upstream notices in `third-party/` and additional license texts for
[MIT](legal/MIT.txt), [Apache-2.0](legal/Apache-2.0.txt) and [MPL-2.0](legal/MPL-2.0.txt).
The matching `Field-Rust-source.zip` contains the crate sources and inline notices.

## Windows installer and updater

[Velopack 1.2.161](https://github.com/velopack/velopack/tree/92d6a1c91716729d449034df5c50307dcce39493)
© 2021 Caelan Sayler and © 2024 Velopack Ltd. [MIT license](legal/Velopack.txt).
