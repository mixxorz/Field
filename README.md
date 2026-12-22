# Field 0.8 · Rust and GPUI

Field is an independent Rust/GPUI application for measuring a single audio input on macOS and Windows. Its DSP is derived in part from Open Sound Meter (OSM). Field runs without an OSM, Python or Qt runtime. This working build is for evaluation. It is not a certified instrument. Do not rely on it for hearing protection, legal limits, or compliance decisions. Demo uses synthetic data and never reads a microphone.

## Platform support

**First-class targets** are Apple silicon Macs running macOS 14 or later and Windows 11 x64 PCs with a working graphics driver and hardware acceleration. Integrated graphics are fine. Validate performance on physical machines with typical Core Audio inputs on Mac and ASIO inputs on Windows. Where available, check SoundGrid routing through channel 44.

**Intel Macs** remain in the Universal 2 app at the same macOS 14 minimum while compatibility is inexpensive to maintain. Intel performance alone does not block releases.

**Linux** is for CI only. We do not distribute or support a Linux desktop app. Windows on Arm, mobile and browser versions are deferred.

**VMs without a GPU, Windows Server and software-rendered Remote Desktop sessions** are outside our performance targets. Compatibility checks there are best effort. Their results do not gate releases. See [how to interpret benchmarks](PERFORMANCE.md#interpreting-results).

## Live response

Field uses FFT 14 for the RTA at every rate, a 16,384-sample Hann window (341 ms and 2.93 Hz per bin at 48 kHz). Fresh profiles use 1/24 octave and Fast averaging. Saved banding and averaging carry over. Change octave banding or choose **Average → None** for the quickest visual response. Fast and Slow use first-order exponential averaging of band power with time constants of 125 ms and 1 s respectively (Smaart v8.1 User Guide, Chapter 1, PDF p. 33). None displays the latest FFT without inter-frame averaging. These controls do not change SPL response or spectrogram history.

**1-up** through **6-up** select how many meters to show. Fast and Slow show live estimates every 20 ms while retaining their 125 ms and 1 s detector constants. Fast and Slow Max hold the highest live reading until reset. Click Max to clear just that meter, starting again with its next reading. Leq, dose, calibration, saved readings and report statistics use complete 100 ms blocks, so a brief live high can exceed the maximum in a report. The spectrogram uses a 16,384-sample window and a 40 ms hop. Actual latency also depends on the interface and display. See [timing measurements](PERFORMANCE.md).

## Nightly builds

See [nightly downloads and setup](NIGHTLY.md) for the offline Windows x64 MSI and Universal 2 Mac app. Packaged builds offer **••• → Check for Updates** for release checks. In-app installation is disabled pending a trusted signing key. [CI](https://github.com/mixxorz/Field/actions/workflows/ci.yml) exercises the source on Windows, macOS and Linux.

## License

Field is free software under the [GNU GPL version 3 or later](LICENSE), without warranty. The A and C filters, meter calculations and spectrogram frequency centers draw on [Open Sound Meter](https://github.com/psmokotnin/osm/tree/1e08de2322f5e8849e1ba39e1d3993187a7cc75c) by Pavel Smokotnin and contributors. See [notices](NOTICE.md) and [source mapping](PROVENANCE.md).

## Start

Use the [native packages](NIGHTLY.md). Open **Field** from Windows Start or macOS Applications. For this branch use the PR artifacts. Published 0.7 downloads still contain the previous app. Allow microphone access for real measurement. For synthetic input choose **Demo signal · synthetic** and **Start**, or pass `--demo` to the executable.

On first use Field reads the old Field.ini and saves preferences to Field.json alongside it. The old file stays intact. Later changes in one version do not sync to the other. Check input, channel and calibration before recording. Keep sessions outside the installation folder.

## Inspect the spectrogram

Launch with `--demo --spectrogram` to generate two steady tones (125 Hz and 1 kHz) and a repeating four-second logarithmic sweep from 250 Hz to 8 kHz, plus a very quiet synthetic noise floor. The two vertical lines remain fixed. The diagonal line moves to higher frequencies as time advances. To reproduce in a clean profile run the executable with `--smoke --spectrogram --require-driver` in a scratch directory. On macOS and Windows this writes Field-spectrogram.png and Field-live.png in the working directory.

## Measure

1. Pick the host/device and channel. Click Start. Switching inputs stops measurement. Picking a device never starts it. Start or Record opens the selected input, and LIVE appears when audio arrives. You can start Demo even while devices are being discovered or the old input is closing. “Waiting for driver…” means the driver has taken three seconds. Stop retires the isolated input worker. Give exclusive devices time to become available before restarting. Without a saved offset, values are digital dBFS. The demo's +120 dB is simulated. Physical inputs never inherit that offset. Refresh closes the stream and reinitializes the PortAudio inventory. Channel selections are remembered per unambiguous input. A missing remembered source falls back to the clearly labeled demo. If your OS changed devices, restart the application if needed.
2. Keep the preamp gain fixed and disable OS processing and automatic gain. For a matching 1 kHz acoustic calibrator select 94 or 114 dB in Calibrate after at least five steady seconds. The measured Z block range must stay within 0.5 dB over those five seconds. For reference matching, place the mic by a known reference, select A Slow on the reference and enter its reading. Manual offset accepts a known dB difference. Clear calibration removes it. Overload latches until cleared and prevents measured calibration. Check agreement afterwards. No tone purity check is provided.
3. Settings are local to the user. Calibration offsets are keyed by host API, device name, channel and rate. Identically named devices present together have temporary settings. An interface with the same name can replace an earlier one without the OS exposing a unique ID. Recalibrate after changing mic, gain, routing or hardware.
4. Pick one to six slots and click a meter title. Choose A, C or Z and Fast, Slow, sample Peak or Leq (1–120 whole minutes). The three default meters are A Slow, LAeq 15 min and LAeq 60 min. Additional slots start at C Fast, C Peak and Z Slow. Click Max to clear that high-water mark. Dose modes always use A Slow and require calibration. Start, input changes, calibration and Reset restart measurement. Changing the layout only shows or hides cards. All six meters keep accumulating, including hidden ones. Meter edits apply immediately. Done closes the panel. Changing a measurement resets only that slot, while changing colors keeps its history. During recording, meter definitions are locked. You can still change the layout. Logs and alarms keep the slots visible when you pressed Record. If the display differs, the recording indicator shows the logged layout. Stop also closes the log.
5. Use the tabs at the top to select Split, RTA, Spectrogram or Meters. The spectrogram uses logarithmic Hz from left to right. The bottom is newest and older rows scroll up. Color shows a local mean of FFT power in dBFS. The spectrogram starts at 48 points per octave, independent of the RTA. Narrow high tones can appear quieter than in the old band sum. Lower the floor if you need to see faint signals. The SPL offset never changes this legend. Hover for historical frequency, level and age. Drag either left-pointing outline arrow on the left edge of the spectrogram. The upper arrow sets Ceiling and the lower arrow sets Floor. Hover or drag to see the dBFS value. Tab to an arrow and use Up/Down for 1 dB or Page Up/Page Down for 5 dB. Press Enter or double-click the arrow for precise numeric entry. The two bounds cannot cross. Fresh settings use −66 and −30 dBFS, the example in [Smaart LE 9.1 Graph Settings, Figure 18](https://www.rationalacoustics.de/download/smaart_le_v9.1_user_guide.pdf#page=30). Earlier saved Floor and Ceiling values carry over. Anything at or below Floor is black and anything at or above Ceiling is red. Field interpolates dB in frequency and time before applying the colors. Dragging recolors history, even during pause, without changing measured values. In Graph settings, use History (s) (1 to 300 seconds, default 4). Graph changes take effect immediately in both views. Done closes the panel. Drag History left to rewind. Pause holds the visible image while analysis and any measurement logging continue. Latest returns to the present. Changing spectrogram points per octave restarts its history. RTA banding and temporal averaging affect only the RTA.
6. In each meter’s settings, **Level colors** defaults to **Off**. Turn it on and set Warning (amber) below High (red). Each color starts at its threshold. Settings are separate for dB SPL and digital dBFS. These are visual cues only. The shared recording alarm still takes priority and determines alarm events. Dose estimates have no level colors. Leq readings may change color while filling.
7. Earlier saved traces, targets and microphone curves stay in local settings. Field no longer loads these overlays or applies spectral corrections. SPL calibration offsets still apply.

## Record and report

Choose **••• → Recording alarm…** before recording to set the shared calibrated SPL limit (0 turns it off). **Record** starts measurement if needed and immediately creates a unique timestamped `.field` file in **Documents → Field Sessions**. No name is required. Field writes complete measurement rows as it runs. After an interruption, use **••• → Reports** to reopen the file. The reader ignores an incomplete last line. No microphone audio is stored.

**End** stops recording before asking for optional name, venue and operator. **Save** updates this file, while **Save as…** lets you choose a new filename or folder. **Keep original** or closing the dialog leaves the original timestamped recording intact. Existing sessions are never overwritten by Save as. Closing Field while recording asks for confirmation. The alarm and measurement metadata cannot be changed during finalization.

Recording preserves the current rolling histories. Reset before recording for a fresh start. Add note inserts a timestamped marker. **••• → Reports** during capture follows the session every two seconds. Changing the range or exporting pauses follow. Reload full updates to the latest complete data. Reopen after End for the final session. Choose the start and end in seconds from the first entry, then Apply. The chart shows UTC clock times. Export a multipage PDF with selectable text, a chart PNG or the underlying CSV. Record a demo session to explore the report without a microphone.

Each session is UTF-8 newline JSON. Line one contains the source, exact offset, channel, rate, units, metric names, application version and pre-roll. Later rows store epoch seconds, readings, warming flags, overload, alarm slots and notes. Line-buffered writes leave complete rows readable after an interruption. No raw or encoded audio is written. UTC times identify block ends. CSV includes the metadata, timestamps and flags. Graphs break at missing input. A stream gap restarts the filters, Leq, and dose. Overloaded blocks are flagged and excluded from summary statistics. The first clean block after overload restarts the meters and RTA and adds a GAP · Overload recovery marker for the break in valid measurements. The bottom-right stopwatch tracks elapsed session time, including clipping and detected gaps. A brief input gap keeps earlier history and shows a notice. Gray rows mark missing audio and FFT windows that cross it. No measurement is available there. Reset, restarting or changing inputs starts a fresh timeline. Recheck any session with overloads. Percentiles include valid warm-up readings. L10/L50/L90 are the 90th/50th/10th percentiles of displayed samples, not new Leq calculations over the selected interval. Relative alarm counts refer to 100 ms samples. Reports for long sessions load the selected file into memory.

## Build and check

See [BUILD.md](BUILD.md) for the locked Rust build, CLI and test contract. [PROVENANCE.md](PROVENANCE.md) documents the Rust port of OSM’s A and C method, response measurements and OSM lineage. See [PERFORMANCE.md](PERFORMANCE.md) for matched measurements.

## Spectrogram duration

**Graph settings → Peak Hold** starts Off with **1 s** selected. Turning it off remembers the duration. Choose 0.5, 1, 2, 3, 5 or 10 seconds for light blue marks above individual bands in Bars or Line. **Peak source** defaults to **Follow average**, which tracks the displayed RTA band power after Fast, Slow or None averaging. **Unaveraged** tracks raw band power, so brief peaks can exceed the live trace. Both sources agree with averaging set to None. Changing the source clears old marks, as does changing averaging while following it. An equal or higher level restarts that band's timer. After the selected duration it falls by 20 dB per second of audio until it meets the current band level. Changing hold time or banding, stopping, changing inputs or losing continuity clears the marks. This is a display feature only. The unaveraged option follows the [Smaart LE 9.1 desktop guide, p. 32](https://rationalacoustics.de/download/smaart_le_v9.1_user_guide.pdf#page=32). Field chooses its own durations and decay rate.

In **Graph settings**, **Top** and **Bottom** follow the RTA axis. Calibrated inputs show dB SPL unless **Scale** is set to **Digital**. Uncalibrated inputs show dBFS. The two ranges save independently. Older settings keep their eight-interval span, with the input offset applied to the calibrated view until you edit its bounds. Grid lines adapt to the visible range and plot height. Line traces use a fixed 2-pixel stroke.

Open **Graph settings** in Split or Spectrogram. Enter **History (s)** in whole seconds. Changes are saved immediately. Try 12 s to compare three sweeps in the demo. The duration is saved locally, including existing valid 0.6 preferences. Done dismisses the panel.

The display spans 1 to 300 seconds, ending at the newest frame or the selected point in History. A shorter span zooms in without deleting earlier frames. A longer span reveals available frames and leaves the rest blank. During Pause the same endpoint stays fixed and the axis refers to the paused timeline. Resume releases the snapshot. Latest returns to the live end. A reset, points-per-octave change starts fresh. The duration survives a restart, the frames do not.

The spectrogram adds 25 rows per second. At long spans a pixel can cover several frames. Each band shows the highest level in that pixel and hover reports its frame age. A 300 s buffer retains at most 7,501 spectral frames, plus at most one paused snapshot. No additional microphone recording occurs. SPL logging, Leq windows and the two level arrows are independent of the visible time span.

## Windows multichannel inputs

Open **Field**. The Input list shows ordinary Windows inputs and then adds available ASIO inputs. Field uses an isolated process for ASIO discovery and capture, so a stalled ASIO driver cannot block ordinary input selection. An older ASIO shortcut is removed on upgrade. The desktop shortcut remains optional. No driver is installed.

For [Waves SoundGrid](https://www.waves.com/support/how-to-set-up-reaper-for-soundgrid-playback-and-recording), choose **ASIO / Waves SoundGrid ASIO**, select the intended input (e.g. **Ch 44**), then **Start**. Verify **LIVE** and the expected reading. Check calibration on this path before logging. Field requests one selected input without setting the ASIO clock. When the clock changes, stop and refresh.

Disabled entries indicate missing channels, unavailable clocks or unsupported rates. If the ASIO host exposes no devices, Field checks both Windows ASIO registration views read-only. Registration alone cannot establish that a driver initialized. When safe, release exclusive use by another application and use **Refresh**. Test off show.

Input timestamps use captured frame counts. Driver overflows, skipped sequences and suspected duplicate packets break the measurement window and are marked as gaps in logs. Wait for at least five new clean seconds before calibrating.
