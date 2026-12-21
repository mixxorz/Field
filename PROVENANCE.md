# Source audit for Field 0.8

Upstream is [Open Sound Meter](https://github.com/psmokotnin/osm/tree/1e08de2322f5e8849e1ba39e1d3993187a7cc75c) at commit 1e08de2322f5e8849e1ba39e1d3993187a7cc75c, obtained by shallow Git clone. The original C++17 application uses Qt/QML. Field is a derivative DSP port with an independent Rust/GPUI interface. No upstream Qt executable or QML runs inside Field.

| Unchanged upstream path | Field path and role |
|---|---|
| LICENSE | LICENSE, GNU GPL v3 text. The source file notices specify v3 or later. |
| src/math/weighting.h and src/math/weighting.cpp | upstream/weighting.h and upstream/weighting.cpp. Direct build inputs for the OSM coefficient table. Original 2022 notice retained. |
| src/math/leq.cpp and src/math/leq.h | upstream/leq.cpp and upstream/leq.h. Source reference for the energy conversion, mean and minute presets. Field's rolling block implementation is Python. |
| src/math/meter.cpp and src/math/meter.h | upstream/meter.cpp and upstream/meter.h. Reference for time constants and squared-level conversion. Field uses exponential integration instead of the rectangular OSM meter buffer. |

The six upstream math files and license were compared byte-for-byte against the clean pinned checkout. SHA-256 digests are in upstream.sha256. No Qt-specific dependencies from adjacent headers are required to compile the extracted method. This subset is not intended to build the upstream application.

## Native source map

The Rust port is based on Field 78ceb1138e03ff9e1efd210bd57c6b6b5762cddf. src/dsp.rs implements the OSM filter cascade, Leq, squared-level integration and frequency grouping. generate_osm.py now produces src/sections.json, compiled into the binary. src/raster.rs implements the Field-native color scale and physical-pixel mapping. The history now retains 7,501 measured rows over 300 seconds. References below to Python files and the earlier 80 ms version describe historical changes, not runtime dependencies.

## Historical runtime connection

0.1 implemented the weighting equations in Python. In 0.2 generate_osm.py extracts the constants, nested WeghtingFilter declaration, constructor and complete calculate() method from the pinned files. It compiles them with a small C++17 adapter providing double-precision arrays in place of OSM's float BiQuad storage. The resulting 28 sections in osm_sections.py are the sole source of filter coefficients for the seven supported rates. engine.py uses OSM's section order for A and C, normalizes gain at 1 kHz, and executes the filters using SciPy. Z bypasses filtering. The maximum absolute change in normalized A coefficients versus the Python port was 8.89 × 10⁻¹⁶ or less. This comparison addresses coefficient generation, not acoustic certification.

The generated file is included so normal Python launches do not require a compiler. With Python 3.12 and a C++17 compiler providing c++ on PATH, run python generate_osm.py --check to verify hashes and recompute all sections. Omit --check to regenerate the file. The generator uses the target compiler's math library and tolerates small floating-point differences.

Field's own source, the unaltered upstream subset, generated output and build/install scripts accompany the archive. See NOTICE.md and LICENSE for corresponding-source and dependency obligations. No third-party platform wheel or frozen binary is redistributed in the source package.


## Spectrogram source map for 0.3

The same pinned [OSM chart sources](https://github.com/psmokotnin/osm/tree/1e08de2322f5e8849e1ba39e1d3993187a7cc75c/src/chart) are included unchanged under upstream/chart. Their hashes are appended to upstream.sha256.

* frequencybasedserieshelper.cpp, FrequencyBasedSeriesHelper::iterate → spectrogram.group_bins. Start at 24000/2048 Hz, advance by 2^(1/PPO), omit DC, sum bins through the inclusive upper bound and carry empty spans into the next nonempty band. The point is the arithmetic center of the collected interval. Run python compare_bands.py with a C++17 compiler to compare against the original function body. The check covers all 5,958 starts and center frequencies over seven rates and six resolutions.
* spectrogramplot.cpp and frequencybasedplot.cpp → 48 points per octave, 0–4 s, log 20–20,000 Hz (limited by Nyquist) and −90/−50/+10 dB defaults.
* metal/spectrogramseriesnode.mm and opengl/spectrogramseriesrenderer.cpp → sum squared modules, convert with 10 log10, apply a −140 dB lower bound, fade transparent to blue, interpolate to green and red, and place newest data at zero age. Field uses Qt CPU image rendering, log-frequency color interpolation, and smooth vertical scaling instead of linking Metal/OpenGL. History stores levels to permit recoloring and historical readings.
* The default Hann FFT14 and 80 ms measurement cadence were checked in src/meta/metameasurement.cpp and src/source/measurement.h. Field uses sample-clock hops, normalized one-sided FFT power and the existing Field additive correction convention. No OSM default module low-pass smoothing is applied. Field 0.3 kept 1,251 rows instead of 51/52 for longer history. At durations exceeding the vertical pixel count, the display retains peak level per column within each row group. The cursor reads the closest actual frame. Pause freezes the view while capture continues. The newest label represents the last completed FFT window, not zero acquisition latency.


## Color scale change in 0.4

The OSM grouping, timing, orientation and history described above remain. Field now defines its own two-bound transfer function instead of the 0.3 OSM-style thresholds. The fixed gradient runs from #0A0B11 to #FFFBDD. The dB position is clamp((sample − Floor) / (Ceiling − Floor), 0, 1). Only Floor and Ceiling are editable. Stored spectrum levels use a numerical silence guard at −160 dBFS, below the lowest selectable Floor of −150 dBFS. No audio or SPL metric is recalculated when adjusting the gradient.

Field 0.7 uses a bounded 3,751-frame history. For compressed rows the cursor returns the peak frame for the selected band. The upstream files remain byte-identical.

## Weighted spectrogram

Field retains OSM’s frequency centers and orientation. Each 16,384-sample Hann transform advances by 40 ms. For the spectrogram only, Field squares the FFT magnitudes divided by the Hann coefficient sum. Normalized Gaussian weights in log2 frequency combine those powers before conversion to dBFS. At 48 points per octave the standard deviation is 2.25/192 octave. This is an empirical fit to numerical REW Fourier exports, not a specification of REW. At other densities the width scales in proportion to the point spacing. Levels can differ substantially from summed band power, especially for isolated high tones.

The native-pixel renderer preserves measured maxima when points share a pixel, interpolates dB between anchors and applies the color scale last. The black-to-blue-to-red gradient uses rounded color stops based on a sampled Rainbow legend, with the lowest tenth fading to black. New profiles start at −66 and −30 dBFS. The five-minute ring stores up to 7,501 rows. No upstream files changed.
