# Field 0.7

A single-input desktop sound analyzer for macOS and Windows. This working build is for evaluation. It is not a certified instrument. Do not rely on it for hearing protection, legal limits, or compliance decisions. Demo uses synthetic data and never reads a microphone.

## Live response

For the quickest visual response choose **Graph settings → RTA window → Quick** and **Average → None**. At 48 kHz, Quick uses an 8,192-sample Hann window (171 ms) and Detailed, the default, uses 32,768 samples (683 ms). Detailed separates nearby bass tones better. Fast and Slow averaging smooth the RTA over 250 ms and 1.5 s. These controls do not change SPL response or spectrogram history.

**1-up**, **2-up** and **3-up** select how many meters to show. Fast and Slow show live estimates every 20 ms while retaining their 125 ms and 1 s detector constants. Fast and Slow Max hold the highest live reading until reset. Click Max to clear just that meter, starting again with its next reading. Leq, dose, calibration, saved readings and report statistics use complete 100 ms blocks, so a brief live high can exceed the maximum in a report. The spectrogram uses its original 16,384-sample window and 80 ms hop. Actual latency also depends on the interface and display. See [timing measurements](PERFORMANCE.md).

## Nightly builds

See [nightly downloads and setup](NIGHTLY.md) for the offline Windows x64 MSI and Universal 2 Mac app. Packaged builds offer **Updates** for release checks. In-app installation is disabled pending a trusted signing key. [CI](https://github.com/mixxorz/Field/actions/workflows/ci.yml) exercises the source on Windows, macOS and Linux.

## License

Field is free software under the [GNU GPL version 3 or later](LICENSE), without warranty. It incorporates and adapts [Open Sound Meter](https://github.com/psmokotnin/osm/tree/1e08de2322f5e8849e1ba39e1d3993187a7cc75c) by Pavel Smokotnin and contributors. See [notices](NOTICE.md) and [source mapping](PROVENANCE.md).

## Start

Extract the entire folder to a writable local directory. Install 64-bit CPython 3.12, including the Windows py launcher or macOS python3.12 on PATH. First launch needs internet for Python packages. Neither script requires admin access.

* Windows x64 — double-click **Launch Windows.cmd**. From Command Prompt run `"Launch Windows.cmd" --demo` for the demo.
* macOS 14+ on Intel or Apple silicon — from Terminal in the extracted folder run `bash "Launch macOS.command" --demo`. Omit --demo for normal input selection. Allow microphone access to the host running Python.
* Manual launch in an activated Python 3.12 virtual environment — run `python -m pip install -r requirements.txt`, then `python field.py` or `python field.py --demo`. On Linux also install the distribution's PortAudio runtime (libportaudio2 on Debian) and Qt platform dependencies. Without PortAudio only the demo is available.
* Optional portable archive — `python portable.py` builds Field.pyz one directory up. With the same dependencies installed, run `python ../Field.pyz --demo`. It contains editable Python sources, no bundled interpreter or wheels.

## Inspect the spectrogram

Launch with `--demo --spectrogram` to generate two steady tones (125 Hz and 1 kHz) and a repeating four-second logarithmic sweep from 250 Hz to 8 kHz, plus a very quiet synthetic noise floor. The two vertical lines remain fixed. The diagonal line moves to higher frequencies as time advances. To reproduce in a clean profile run `python field.py --smoke --spectrogram --require-driver` in a scratch copy. This writes Field-spectrogram.png and Field-live.png in the working directory.

## Measure

1. Pick the host/device and channel. Click Start. Without a saved offset, values are digital dBFS. The demo's +120 dB is simulated. Physical inputs never inherit that offset. Refresh closes the stream and reinitializes the PortAudio inventory. Channel selections are remembered per unambiguous input. A missing remembered source falls back to the clearly labeled demo. If your OS changed devices, restart the application if needed.
2. Keep the preamp gain fixed and disable OS processing and automatic gain. For a matching 1 kHz acoustic calibrator select 94 or 114 dB in Calibrate after at least five steady seconds. The measured Z block range must stay within 0.5 dB over those five seconds. For reference matching, place the mic by a known reference, select A Slow on the reference and enter its reading. Manual offset accepts a known dB difference. Clear calibration removes it. Overload latches until cleared and prevents measured calibration. Check agreement afterwards. No tone purity check is provided.
3. Settings are local to the user. Offsets and mic curves are keyed by host API, device name, channel and rate. Identically named devices present together have temporary settings. An interface with the same name can replace an earlier one without the OS exposing a unique ID. Recalibrate after changing mic, gain, routing or hardware.
4. Pick one to three slots and click a meter title. Choose A, C or Z and Fast, Slow, sample Peak or Leq (1–120 whole minutes). Defaults are A Slow, LAeq 15 min and LAeq 60 min. Click Max to clear that high-water mark. Dose modes always use A Slow and require calibration. Start, input changes, calibration, Reset and slot count changes restart measurement. Changing one title replaces just that detector's meter history. During recording these configuration changes are locked. Stop also closes the log.
5. Use the tabs at the top to select Split, RTA, Spectrogram or Meters. The spectrogram uses logarithmic Hz from left to right. The bottom is newest and older rows scroll up. Color is unweighted band energy in dBFS including any active spectrum correction. The SPL offset never changes this legend. Hover for historical frequency, level and age. Drag either left-pointing outline arrow on the left edge of the spectrogram. The upper arrow sets Ceiling and the lower arrow sets Floor. Hover or drag to see the dBFS value. Tab to an arrow and use Up/Down for 1 dB or Page Up/Page Down for 5 dB. Press Enter or double-click the arrow for precise numeric entry. The two bounds cannot cross. Fresh settings use −90 and −20 dBFS. Earlier saved Floor and Ceiling values carry over. Anything at or below Floor uses the darkest color and anything at or above Ceiling uses the brightest. All colors in between span the range evenly in dB. Dragging recolors history, even during pause, without changing measured values. In Graph settings, use Spectrogram → History duration (1 to 300 seconds, default 4). Click OK to apply it to both views. Drag History left to rewind. Pause holds the visible image while analysis and any measurement logging continue. Latest returns to the present. Save PNG exports the plot. Changing spectrogram points per octave or mic correction restarts its history. RTA banding, averaging and Live affect only the RTA.
6. Capture stores an RTA snapshot at click time. Traces toggles, renames, vertically offsets, deletes, imports and exports traces. Select rows for individual operations. Average shown combines visible equal-band traces in power or dB, ignoring display offsets. Curves accepts two ascending Hz/dB columns separated by tabs, spaces or commas (.crv or plain text). Mic correction adds the specified dB for spectrum only. Check the sign convention supplied with your mic. Target uses digital coordinates plus Target shift, with the same display calibration as RTA. For a calibrated 80 dB target with a 120 dB offset, use a 0 dB flat line and −40 dB shift.

## Record and report

Start measurement, click Record, enter event, venue, operator and optional shared alarm threshold, then choose a new .field path. No existing session is overwritten. Recording preserves the current rolling histories. Reset before recording for a fresh start. Add note inserts a timestamped marker. Reports during capture follows the session every two seconds. Changing the range or exporting pauses follow. Reload full updates to the latest complete data. Reopen after End log for the final session. Choose the start and end in seconds from the first entry, then Apply. Export a multipage PDF, chart PNG or underlying CSV. Record a demo session to explore the report without a microphone.

Each session is UTF-8 newline JSON. Line one contains the source, exact offset, channel, rate, units, metric names, application version and pre-roll. Later rows store epoch seconds, readings, warming flags, overload, alarm slots and notes. Line-buffered writes leave complete rows readable after an interruption. No raw or encoded audio is written. UTC times identify block ends. CSV includes the metadata, timestamps and flags. Graphs break at missing input. A stream gap restarts the filters, Leq, and dose. Overloaded blocks are flagged and excluded from summary statistics. The first clean block after overload restarts the measurement and adds a recovery marker. Recheck any session with overloads. Percentiles include valid warm-up readings. L10/L50/L90 are the 90th/50th/10th percentiles of displayed samples, not new Leq calculations over the selected interval. Relative alarm counts refer to 100 ms samples. Reports for long sessions load the selected file into memory.

## Build and check

In an activated environment as above, run `python -m unittest -v` and `python field.py --smoke`. Smoke opens the real window on demo, verifies FFT data and writes Field-live.png in the current directory. Run in a scratch folder if preserving earlier screenshots. For a private local build, run `python native_build.py` in a clean Python 3.12 virtual environment on each target host. No macOS or Windows binary, signature or notarization is supplied.

See BUILD.md for hash-locked native builds and PROVENANCE.md for the compiled OSM source adapter. See NOTICE.md, LICENSE and NIGHTLY.md. The complete source is provided under GNU GPL v3 or later.

## Spectrogram duration in 0.7

Open **Graph settings** in Split or Spectrogram. Under **Spectrogram**, enter **History duration** in whole seconds, then click **OK**. Try 12 s to compare three sweeps in the demo. The duration is saved locally, including existing valid 0.6 preferences. Cancel leaves it unchanged.

The display spans 1 to 300 seconds, ending at the newest frame or the selected point in History. A shorter span zooms in without deleting earlier frames. A longer span reveals available frames and leaves the rest blank. During Pause the same endpoint stays fixed and the axis refers to the paused timeline. Resume releases the snapshot. Latest returns to the live end. A reset, discontinuity, points-per-octave or correction change starts fresh. The duration survives a restart, the frames do not.

The 80 ms sample-timed hop is unchanged. At long spans a pixel can cover several frames. Each band shows the highest level in that pixel and hover reports its frame age. A 300 s buffer retains at most 3,751 spectral frames, plus at most one paused snapshot. No additional microphone recording occurs. SPL logging, Leq windows and the two level arrows are independent of the visible time span.
