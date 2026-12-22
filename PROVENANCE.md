# Field DSP provenance

Field is an independent Rust/GPUI application with DSP derived in part from
[Open Sound Meter](https://github.com/psmokotnin/osm/tree/1e08de2322f5e8849e1ba39e1d3993187a7cc75c)
by Pavel Smokotnin and contributors. All OSM references below use commit
`1e08de2322f5e8849e1ba39e1d3993187a7cc75c`. Field retains the GPL-3.0-or-later terms,
the original [license text](LICENSE) and [attribution](NOTICE.md).
Field does not link OSM or require a Python or Qt runtime.

## Source used to generate the filters

The unchanged [`math/weighting.h`](https://github.com/psmokotnin/osm/blob/1e08de2322f5e8849e1ba39e1d3993187a7cc75c/src/math/weighting.h) and [`math/weighting.cpp`](https://github.com/psmokotnin/osm/blob/1e08de2322f5e8849e1ba39e1d3993187a7cc75c/src/math/weighting.cpp)
are stored as [weighting.h](upstream/weighting.h) and
[weighting.cpp](upstream/weighting.cpp). They are part of Field’s corresponding
source. [generate_osm.py](generate_osm.py) extracts the constants, nested
`WeghtingFilter` declaration, constructor and `calculate()` implementation.
Its temporary C++17 adapter provides double-precision arrays in place of the
upstream float storage and avoids the application’s Qt dependencies.

The generator writes four sections per sample rate to [sections.json](src/sections.json).
Cargo embeds this table in [src/dsp.rs](src/dsp.rs). The Rust detector uses
F1, F4, F2 and F3 for A, and just F1 and F4 for C. Both are normalized at 1 kHz.
Z bypasses the filters.

Run `python3 generate_osm.py --check` in the extracted source directory with
Python 3.12 and a C++17 compiler named `c++`. It checks [upstream.sha256](upstream.sha256)
and compares all 28 sections across seven rates at a relative tolerance of
1e-13 for math-library differences. Omit `--check` to regenerate the table.
The manifest also covers the GPL text and two separate [audio build archives](legal/README.md).
The package job checks the archive contents against the manifest.

## Pinned design references

These originals document the derivation. The editable implementations shipped
with Field are Rust source files. The following C++ and Objective-C++ files
are not inputs to generation, compilation or testing.

* [`math/leq.h`](https://github.com/psmokotnin/osm/blob/1e08de2322f5e8849e1ba39e1d3993187a7cc75c/src/math/leq.h) and [`math/leq.cpp`](https://github.com/psmokotnin/osm/blob/1e08de2322f5e8849e1ba39e1d3993187a7cc75c/src/math/leq.cpp) informed the Leq calculation.
  Field averages linear energy in a rolling window and reports the available
  duration during warm-up.
* [`math/meter.h`](https://github.com/psmokotnin/osm/blob/1e08de2322f5e8849e1ba39e1d3993187a7cc75c/src/math/meter.h) and [`math/meter.cpp`](https://github.com/psmokotnin/osm/blob/1e08de2322f5e8849e1ba39e1d3993187a7cc75c/src/math/meter.cpp) informed the time
  constants and squared-level conversion. Field implements exponential Fast
  and Slow integration instead of a rectangular meter buffer.
* [`chart/frequencybasedserieshelper.cpp`](https://github.com/psmokotnin/osm/blob/1e08de2322f5e8849e1ba39e1d3993187a7cc75c/src/chart/frequencybasedserieshelper.cpp) informed `History::new`.
  Field advances single-precision octave edges from 24000/2048 Hz, skips
  empty bands and uses the arithmetic midpoint of each collected interval.
* [`chart/frequencybasedplot.cpp`](https://github.com/psmokotnin/osm/blob/1e08de2322f5e8849e1ba39e1d3993187a7cc75c/src/chart/frequencybasedplot.cpp), [`chart/spectrogramplot.cpp`](https://github.com/psmokotnin/osm/blob/1e08de2322f5e8849e1ba39e1d3993187a7cc75c/src/chart/spectrogramplot.cpp),
  [`chart/metal/spectrogramseriesnode.mm`](https://github.com/psmokotnin/osm/blob/1e08de2322f5e8849e1ba39e1d3993187a7cc75c/src/chart/metal/spectrogramseriesnode.mm) and
  [`chart/opengl/spectrogramseriesrenderer.cpp`](https://github.com/psmokotnin/osm/blob/1e08de2322f5e8849e1ba39e1d3993187a7cc75c/src/chart/opengl/spectrogramseriesrenderer.cpp) informed the original
  frequency axis and newest-at-bottom history convention.

## Field spectrogram and regression data

Field uses 16,384-sample Hann windows at 40 ms intervals. Normalized overlapping
Gaussian weights combine linear FFT power on a log-frequency scale before
conversion to dBFS. The standard deviation is 0.5625 divided by the points per
octave. This is an empirical model fitted to REW Fourier exports. Field makes
no claim of identical implementation.

[src/raster.rs](src/raster.rs) preserves measured maxima during compression,
interpolates in dB and applies the black-to-blue-to-red palette last. New
profiles start at −66 and −30 dBFS. The five-minute ring holds up to 7,501 rows.

[Regression tests](src/tests.rs) consume frozen measurements, settings and
session fixtures from the [previous Field implementation](https://github.com/mixxorz/Field/tree/78ceb1138e03ff9e1efd210bd57c6b6b5762cddf).
See [BUILD.md](BUILD.md) for fixture generation and [PERFORMANCE.md](PERFORMANCE.md)
for offline comparisons.
