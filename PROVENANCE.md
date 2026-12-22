# Field DSP provenance

Field is an independent Rust/GPUI application with DSP derived in part from
[Open Sound Meter](https://github.com/psmokotnin/osm/tree/1e08de2322f5e8849e1ba39e1d3993187a7cc75c)
by Pavel Smokotnin and contributors. All OSM references below use commit
`1e08de2322f5e8849e1ba39e1d3993187a7cc75c`. Field retains the GPL-3.0-or-later terms,
the original [license text](LICENSE) and [attribution](NOTICE.md).
Field does not link OSM or require a Python or Qt runtime.

## A and C weighting

Field implements OSM’s exponential discretization in [Rust](src/dsp/weighting.rs).
This is a GPL adaptation of Pavel Smokotnin’s 2022
[weighting.h](https://github.com/psmokotnin/osm/blob/1e08de2322f5e8849e1ba39e1d3993187a7cc75c/src/math/weighting.h)
and [weighting.cpp](https://github.com/psmokotnin/osm/blob/1e08de2322f5e8849e1ba39e1d3993187a7cc75c/src/math/weighting.cpp).
The engine computes four sections once at initialization. It needs no C++
generator, stored coefficient table or OSM runtime.

For sample rate fs and corner f in Hz, let w(f) = 2 fs atan(2π f / (2 fs)),
k = exp(−w(f)/fs) and q = z⁻¹. The poles lie inside the unit circle.

* C uses two repeated-pole sections at 20.598997 and 12194.217 Hz, each
  with transfer function (k / fs) w(12194.217) q (1 − q) / (1 − k q)².
* A cascades those same sections followed by two single-pole sections at
  107.65265 and 737.86223 Hz, each with transfer function (1 − q) / (1 − k q).
* As before, Field uses f64 throughout, normalizes each complete cascade
  to unity at 1 kHz and bypasses the filters for Z. Detector states remain
  separate and recovery resets state without recalculating coefficients.

### Response and limitations

The reference is the [last stored Field table](https://github.com/mixxorz/Field/blob/13fdbbe9538b8c27165b216d39f5fb0847884b8c/src/sections.json).
On Linux all 28 unnormalized section arrays matched it exactly. Evaluating
B(z)/A(z) for both cascades normalized at 1 kHz gave zero change across
50,000 logarithmic points per rate from 10 Hz through Nyquist. Other math
libraries may differ in their last bits. Run `cargo test --locked weighting`
for frozen response points and packetized 1 kHz levels, and
`cargo test --locked compare_reference` for the unchanged multitone, noise,
dose and spectrum fixtures from the former Qt engine.

The retained response differs from the continuous targets in
[IEC 61672-1:2013, Annex E](https://webstore.iec.ch/en/publication/5708).
[Rimell, Mansfield and Paddan](https://pmc.ncbi.nlm.nih.gov/articles/PMC4331191/)
give the analog equations. For comparison, normalize those magnitudes at
1 kHz too. The table gives the larger absolute deviation across A and C in
dB. The audio sweep includes its exact upper endpoint of min(20 kHz, fs/2).
The last column is a numerical edge diagnostic, mostly outside the audio band.

| fs (kHz) | Worst from 10 Hz to audio limit | At 99% of Nyquist |
|---|---:|---:|
|32|2.622|2.513|
|44.1|2.996|4.016|
|48|2.498|4.387|
|88.2|0.697|6.380|
|96|0.586|6.557|
|176.4|0.170|7.311|
|192|0.144|7.366|

A change to a different discretization would change existing measurements.
For example, corner prewarping and the bilinear transform in Rimell et al.
give about −11.75 dB error at 20 kHz with 48 kHz sampling, whereas Field’s
retained C response is about +2.50 dB above target there. At 32 kHz the
20 kHz band is unavailable. Nyquist itself is a transfer-function limit.
IEC Table 3 acceptance limits vary by frequency and class and apply to
the complete instrument. These digital comparisons establish no class
rating or acoustic calibration.

[upstream.sha256](upstream.sha256) covers the GPL text and the two
[audio build archives](legal/README.md). Packaging checks the archived inputs.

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
