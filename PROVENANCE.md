# Field DSP provenance

Field is an independent Rust/GPUI application with DSP derived in part from
[Open Sound Meter](https://github.com/psmokotnin/osm/tree/1e08de2322f5e8849e1ba39e1d3993187a7cc75c)
by Pavel Smokotnin and contributors. All OSM references below use commit
`1e08de2322f5e8849e1ba39e1d3993187a7cc75c`. Field retains the GPL-3.0-or-later terms,
the original [license text](LICENSE) and [attribution](NOTICE.md).
Field does not link OSM or require a Python or Qt runtime.

## Independent A and C weighting

The [Rust design](src/dsp/weighting.rs) uses the analytical targets in
[IEC 61672-1:2013](https://webstore.iec.ch/en/publication/5708), Annex E.
[Rimell, Mansfield and Paddan (2015)](https://pmc.ncbi.nlm.nih.gov/articles/PMC4331191/)
give the analog transfer functions and corner frequencies. Field follows
the established matched-z plus FIR correction design. See the
[48 kHz A-weighting example, section 3, equations 4–5](https://doi.org/10.3390/s21030732)
and [Gunness and Chauhan, section 2](https://www.khabdha.org/wp-content/uploads/2008/03/optimizing-the-magnitude-response-of-mzt-filters-mzti-2007.pdf)
for FIR correction of matched-z magnitude. To fit all seven rates and both
curves, Field uses [cepstral spectral factorization](https://sep.stanford.edu/sep/prof/fgdp3/fgdp_03.pdf).
The midpoint grid and truncation order are Field choices. The 48 kHz
paper's trial-fitted two-tap coefficients apply to its particular filter.

Why choose this over Rimell et al.’s bilinear method? With their corner
prewarping (equations 5–6), replace each frequency and corner below by
tan(πf/fs) and renormalize at 1 kHz. At 48 kHz this gives A/C errors of
+0.700/+0.696 dB at 8 kHz, −3.035/−3.038 at 16 kHz and −11.748/−11.751
at 20 kHz. The bilinear response goes to zero at Nyquist. This comparison
uses the equations at those exact frequencies, not a class test. Their
Table 3 reports 35 kHz as the minimum filter rate for their IEC Class 1
tolerance analysis, above Field’s lowest input rate. The corrected
matched-z design tracks the analytical target more closely at the upper end
without resampling. Its cost is a short additional FIR per weighted sample.

For frequency f in Hz, define H(f,p) = f / hypot(f,p) and L(f,p) = p / hypot(f,p).
C magnitude is [H(f,20.598997) × L(f,12194.217)]². A multiplies this by
H(f,107.65265) × H(f,737.86223). Divide each by its value at 1 kHz.

At engine creation each real pole maps to r = exp(−2πp/fs). The first-order
sections use denominator 1 − r z⁻¹ with numerator 1 − z⁻¹ for high-pass or
1 − r for low-pass. Their magnitudes alone depart from the target near Nyquist.
Field samples the log target-to-cascade ratio at 128 equally spaced midpoints
from DC to Nyquist, takes 16 causal cosine coefficients and exponentiates that
series to obtain a 17-tap FIR correction. The combined response is normalized
at 1 kHz. Processing uses f64 state across packets. Recovery clears both the
pole and FIR histories without redesigning the filters. Z remains a bypass.

### Digital validation

The former [coefficient table](https://github.com/mixxorz/Field/blob/13fdbbe9538b8c27165b216d39f5fb0847884b8c/src/sections.json)
used OSM [weighting.h](https://github.com/psmokotnin/osm/blob/1e08de2322f5e8849e1ba39e1d3993187a7cc75c/src/math/weighting.h)
and [weighting.cpp](https://github.com/psmokotnin/osm/blob/1e08de2322f5e8849e1ba39e1d3993187a7cc75c/src/math/weighting.cpp).
For the comparison evaluate each former section as B(z)/A(z) at z = exp(j2πf/fs),
cascade the first two for C or all four for A, and normalize at 1 kHz.
The table shows worst absolute dB errors across both curves on 50,000 log
samples from 10 Hz through Nyquist plus the exact upper audio boundary and
99% of Nyquist. Audio ends at min(20 kHz, fs/2). Δ compares old and new directly.

| fs (kHz) | Old audio | New audio | Audio Δ | Old at 99% Nyquist | New at 99% Nyquist | New through Nyquist |
|---|---:|---:|---:|---:|---:|---:|
|32|2.6221|0.1261|2.4960|2.5132|0.0356|0.1261|
|44.1|2.9956|0.0223|2.9733|4.0156|0.0426|0.1519|
|48|2.4977|0.0099|2.5077|4.3874|0.0443|0.1576|
|88.2|0.6972|0.0042|0.6953|6.3800|0.0524|0.1845|
|96|0.5858|0.0038|0.5821|6.5572|0.0530|0.1866|
|176.4|0.1705|0.0043|0.1700|7.3112|0.0556|0.1950|
|192|0.1437|0.0044|0.1410|7.3656|0.0558|0.1956|

At exact one-third-octave frequencies 1000 × 10^(n/10) Hz for n = −20…13
below Nyquist, maximum error was 0.040 dB against the equations or 0.058 dB
against targets rounded to tenths. This is inside even a ±0.1 dB engineering
budget at those points. IEC Table 3 has frequency- and class-specific acceptance
limits for the complete instrument. These digital tests omit microphone,
converter, antialiasing, acoustic response and measurement uncertainty and
establish no class rating. At 32 kHz the 20 kHz band is unavailable. Nyquist
itself is a transfer-function endpoint, unsuitable for a sine-level test.

Run `cargo test --locked weighting -- --nocapture` for response sweeps and
streamed tones. The original [multitone fixture](fixtures/reference.json)
remains unchanged. [reference.py](fixtures/reference.py) also computes
[weighted.json](fixtures/weighted.json) independently using SciPy frequency
responses, a DCT, FFT exponentiation and whole-vector filtering. It supplies
A Slow, C Fast, A Leq, NIOSH and OSHA PEL for the same one-second 125 Hz and
4231 Hz tones with seeded noise. The maximum level change was 0.2332 dB at
32 kHz. The tests keep the original Z peak, RTA, peaks and history.
Existing calibration offsets remain valid for the same 1 kHz sensitivity.
Recheck broadband reference matches because A/C frequency response changed.

[upstream.sha256](upstream.sha256) covers the GPL text and both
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
