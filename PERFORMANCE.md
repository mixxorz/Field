# Field 0.8 port measurements

## Interpreting results

Use physical machines to validate the [first-class platforms](README.md#platform-support). Every benchmark report should identify the hardware or VM, OS, active renderer and adapter, workload (input, view, history, window size and display scale), and anything unverified. Mark unknowns explicitly.

The [Windows CI trace](https://github.com/mixxorz/Field/actions/runs/50946183328/job/157274349259) ran in a Windows Server 2025 VM. GPUI used Direct3D 11 with the Microsoft Basic Render Driver (WARP), which renders on the CPU. The 48 kHz Demo ran in Split at 960 × 640 and 1× scale with 4 s and 300 s of visible history. These results show software-renderer compatibility and help diagnose drawing costs. They cannot predict Windows 11 GPU performance. We do not use these results to gate releases. Hosted Mac runs also leave physical hardware performance unverified. Demo does not exercise Core Audio, ASIO or SoundGrid capture.

## Controlled Linux replay

The software-rendered GPUI run is slower than Qt. On a subsequent 6 s live Split sample at four seconds, per-thread /proc CPU ticks for Mesa llvmpipe workers were 1,309 of 1,474 at 1× and 2,098 of 2,196 at 2×. Both programs ran under Xvfb. GPUI used Vulkan on the CPU (lavapipe). This host's CPU quota was four cores. This is a useful software-rendering stress case. It cannot predict Apple Silicon, Metal, Direct3D, or physical audio latency.

Field 78ceb1138e03ff9e1efd210bd57c6b6b5762cddf packaged with its PyInstaller spec vs Cargo release mode from the port, with temporary instrumentation in both. The measurements precede the independent A and C filters, final packaging, calibration preview and test-only changes. Both replayed identical 48 kHz mono f64 samples at 20 ms intervals with the 7,501-row history prefilled. 960 × 540 logical pixels, Split, three meters, RTA 1/24 Fast, FFT 14, spectrogram 48 points/octave, 40 ms hop, −66 to −30 dBFS. Idle is stopped with history. Logging adds the streaming .field writer. Each case ran once with two seconds of warmup and about six seconds sampled. Timings include lightweight trace I/O, with a line-buffered Qt trace and a reopened GPUI trace. Small differences may be noise.

CPU is process-tree CPU time divided by wall time (one core = 100%), RSS is maximum sampled MiB over that tree at 100 ms intervals. There is no persistent audio child in Demo. X server costs are outside these values. No separate GPU-memory counter was available. Fresh/s counts paint entries seeing new audio. Rows/s counts distinct latest spectral sequences painted, even when more were computed. Timing pairs are median and 95th percentile in ms. Age measures from the most recent processed packet deadline to paint entry. It excludes presentation, physical I/O, detector dynamics and FFT windowing. A low age can coexist with long intervals between paints. No GAP markers were recorded in any logging case. Simulated replay cannot measure driver overflows.

| App | Mode | DPR | History s | CPU % | RSS MiB | Fresh/s | Rows/s | Frame ms | Age ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Qt | idle | 1 | 4 | 0.0 | 193.2 | — | — | — | — |
| GPUI | idle | 1 | 4 | 1.3 | 165.1 | — | — | — | — |
| Qt | idle | 1 | 300 | 0.0 | 193.7 | — | — | — | — |
| GPUI | idle | 1 | 300 | 0.7 | 165.0 | — | — | — | — |
| Qt | live | 1 | 4 | 23.6 | 195.7 | 48.4 | 24.9 | 20.0 / 21.8 | 7.4 / 11.0 |
| GPUI | live | 1 | 4 | 236.8 | 167.1 | 45.0 | 24.6 | 16.0 / 32.0 | 11.6 / 19.6 |
| Qt | live | 1 | 300 | 37.4 | 216.6 | 48.8 | 25.1 | 20.0 / 21.7 | 11.9 / 20.6 |
| GPUI | live | 1 | 300 | 201.1 | 207.4 | 36.3 | 24.4 | 32.0 / 32.0 | 16.4 / 20.4 |
| Qt | logging | 1 | 4 | 20.2 | 196.0 | 46.8 | 24.9 | 20.0 / 39.9 | 2.0 / 4.4 |
| GPUI | logging | 1 | 4 | 228.2 | 166.1 | 43.4 | 24.3 | 16.0 / 33.0 | 13.6 / 21.6 |
| Qt | logging | 1 | 300 | 39.5 | 217.7 | 47.5 | 24.5 | 20.0 / 22.2 | 17.9 / 20.4 |
| GPUI | logging | 1 | 300 | 204.1 | 206.5 | 36.9 | 24.2 | 32.0 / 32.5 | 13.5 / 25.5 |
| Qt | idle | 2 | 4 | 0.0 | 202.4 | — | — | — | — |
| GPUI | idle | 2 | 4 | 0.7 | 208.0 | — | — | — | — |
| Qt | idle | 2 | 300 | 0.0 | 203.2 | — | — | — | — |
| GPUI | idle | 2 | 300 | 0.8 | 207.4 | — | — | — | — |
| Qt | live | 2 | 4 | 26.5 | 207.1 | 48.6 | 25.0 | 20.0 / 22.1 | 13.6 / 19.0 |
| GPUI | live | 2 | 4 | 354.5 | 226.7 | 15.7 | 15.7 | 64.0 / 93.8 | 16.1 / 24.1 |
| Qt | live | 2 | 300 | 46.7 | 219.2 | 47.8 | 24.7 | 20.1 / 23.2 | 16.8 / 18.6 |
| GPUI | live | 2 | 300 | 340.7 | 297.6 | 14.2 | 14.2 | 64.0 / 105.9 | 14.6 / 25.1 |
| Qt | logging | 2 | 4 | 27.1 | 207.2 | 47.3 | 24.2 | 20.0 / 21.8 | 9.5 / 20.0 |
| GPUI | logging | 2 | 4 | 369.3 | 225.3 | 17.2 | 17.2 | 62.6 / 64.1 | 15.0 / 23.0 |
| Qt | logging | 2 | 300 | 42.3 | 219.1 | 47.8 | 24.5 | 20.0 / 21.7 | 12.4 / 13.7 |
| GPUI | logging | 2 | 300 | 351.3 | 294.9 | 14.9 | 14.9 | 64.0 / 80.0 | 13.7 / 25.7 |

## Repeating the comparison

Use a disposable directory with base/ containing an archive of the reference commit and new/ containing the current tree. Install the old app's dependencies and PyInstaller into a scratch environment. With that interpreter run `python new/fixtures/bench.py prepare` from the parent. This rewrites only the scratch copies and creates loop and rows. In base/ run `pyinstaller --clean --noconfirm Field.spec`. In new/ run `cargo build --release --locked` and `cp target/release/field field`. Run `python new/fixtures/bench.py` from the parent under an isolated X11 display at least 1920 × 1080. Check the actual driver and CPU quota before comparing machines. The last output field for active runs is the count of GAP markers.

On hosted Macs and Windows, fixtures/packages.py separately samples the Dec 22 Manila Qt nightly 13.29.49567 (78ceb11) and candidate packages on the same host. Both use their built-in Demo, 48 kHz, Split, three meters, four seconds, and the same requested window size constrained to the available work area. Nine seconds of warmup precede twelve seconds of process-tree sampling. The tones and sweep match but the quiet noise generators differ. The packaged test does not prefill the ring or replay identical PCM. Neither unmodified package emits fresh paint timestamps. Use physical loopback, a presentation timestamp or high-speed camera, and the real driver at the target buffer size to measure input-to-screen latency and hardware dropouts.

## Numeric checks

The old checkout passed its 77 tests. The Rust tests replay seeded tone-plus-noise data from fixtures/reference.py across 32, 44.1, 48, 88.2, 96, 176.4 and 192 kHz. Maximum absolute differences here were 2.48e−11 for final meter values, 1.31e−17 for averaged and peak RTA powers, 1.14e−13 Hz for spectrogram frequencies and 1.43e−14 dB for the last row. The assertions allow 1e−6 for meter values, 1e−12 for linear power, 1e−10 Hz for centers and 2e−5 dB for stored f32 rows, allowing for platform math and float rounding well below display precision. These are digital comparisons only.

## Native performance follow-up

PR #14 compares the release build at c577f57 with the candidate in the same Windows x64 and Apple silicon build jobs, after producing the uninstrumented packages. The job runs fixtures/profile.py in disposable copies with the same Rust compiler, native PortAudio libraries and locked dependencies. It runs each pair in both orders, using a 960 × 640 requested window, idle or live Split, three meters, the same deterministic 48 kHz Demo, and 7,501 retained rows for both live spans. Each live case warms up for five seconds and samples for eight. Idle uses three seconds plus four measured. No microphone is opened.

Read PROFILE lines in the native build logs. CPU is process-tree user plus system time as a percentage of one logical core. Memory is peak sampled summed RSS (working set on Windows). The 250 ms samples include resident children, so very short-lived startup activity can be missed. Discovery normally finishes before sampling. No separate GPU allocation counter is available. Fresh frame intervals measure app render entries with different sample counts. Rows/s counts different latest spectral sequences observed, independent of the fixed 40 ms analysis hop. Raster time includes CPU history projection and color mapping. Draw includes GPUI image submission. The image column measures time in paint_image including atlas lookup or upload submission, not asynchronous GPU completion. Total measures the render through GPUI canvas paint. The instrumentation records timing to a local file once per paint outside the timed interval. These figures do not measure display scanout, audio interface latency, or physical GPU performance.

The uncompressed raster cache keeps only visible sample pairs and reuses the two possible integer row spacings as the graph scrolls. Exact anchors need one color row regardless of spacing. Compression still uses measured maxima. The renderer retains an existing GPUI atlas entry only when the bytes and dimensions match, even if the underlying cursor data changed. Changed images still use GPUI's normal texture path.

## DSP and Windows diagnostics

A local Linux x86-64 stage comparison replayed one identical 48 kHz f64 loop (fixtures/bench.py tones, sweep and seeded noise). Three A meters, FFT14 Hann, 24/48 points per octave. After 200 warm-up packets, each trial processed 1,500 × 960-sample packets. The table gives medians of six or more trials in microseconds per packet except the last column, which times one transform with window and power. These are stage timings, not end-to-end latency. Python wrappers include interpreter overhead. Rust sub-stages ran independently on a second engine, so columns need not add up.

| Engine | Entire packet | Weighting | RTA | Spectrogram | One FFT |
|---|---:|---:|---:|---:|---:|
| 78ceb11 Python, NumPy 2.3.5, SciPy 1.17.0 | 438 | 76 | 193 | 114 | 121 |
| Rust complex FFT | 166 | 15 | 84 | 69 | 67 |
| Rust real FFT | 120 | 16 | 50 | 52 | 39 |
| Rust real FFT and four partial sums | 103 | 18 | 51 | 33 | 39 |

* The Python weighting column measures SciPy SOS calls only. It refilters the pending prefix for A Slow previews before the 100 ms commit. Rust updates the two cascades, peaks, energy and Fast/Slow states once per sample. Both use persistent filter state.
* NumPy uses real-input FFTs, cumulative RTA power and a sparse matrix of spectrogram weights. Rust reuses one real FFT plan, input, output, scratch and power buffers. Each sparse band has a contiguous weight slice with four independent f64 accumulators and a scalar tail. The FFT column is included within the two plot times. At 48 kHz the first full spectrogram window ends at sample 16,384, then every 1,920 samples. RTA windows end on 960-sample boundaries. They cannot share one FFT without changing alignment.
* Qt concatenates packet and history arrays, wraps contiguous RGB data in a QImage and invalidates the water plot only for changed history. Rust keeps pending buffers, shifts their overlap, shares rows and reuses identical textures, but GPUI still composes the scene on a live UI refresh. A changed image is submitted in full.

On Windows the PR-only fixture instruments a temporary copy of the locked GPUI backend after packaging. It reads the actual window's DXGI adapter description and software flag. TRACE records elapsed time for polling including Demo generation, DSP and housekeeping, then render and Present wall times in Direct3D. These include waits but cannot account for asynchronous workers. The UI thread CPU counter is separate. Modes 0 through 3 are Split, RTA, Spectrogram and Meters. Omission cases keep acquisition running and skip only the named operation in disposable binaries. The notify case suppresses live invalidation, the scene case retains the GPUI window while omitting the canvas primitives. None of these switches is in the packaged app.

The Windows Basic Render Driver can be the primary display even when the DXGI software bit is clear, as [Microsoft documents](https://learn.microsoft.com/en-us/windows/win32/direct3ddxgi/d3d10-graphics-programming-guide-dxgi). On this fallback Field draws large solid backgrounds using three reusable GPUI atlas swatches and skips covered background areas. The Windows fixture draws the same frozen Split scene with both fill paths and prints channel differences. The trim control measures swatches without occlusion removal. This changes no shaders or dependencies in the shipped renderer. Test on a physical machine off-show by checking the active display adapter and GPU engine, matching window size and scaling, then sampling idle and the same 4 s Split Demo for at least 30 seconds each after warm-up. Compare process-tree CPU, GPU 3D use, working set and presentation intervals across both builds before trying a real input.
