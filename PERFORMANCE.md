# Field live timing

This is a software timing test, not a microphone-to-screen latency measurement. Run `QT_QPA_PLATFORM=offscreen python profile_live.py` in a clean Python 3.12 environment with Field dependencies. Repeat with `--none` to disable temporal averaging. Field uses a fixed FFT 14 at every sample rate with 1/24-octave banding by default. At 48 kHz this is a 16,384-sample Hann window, about 341 ms, with 2.93 Hz bin spacing.

The harness clicks Start in a 1320 × 900 split view with three meters. A paced producer thread supplies 48 kHz mono data through the real callback, replacing the driver. It prefills the history ring with synthetic rows and runs five seconds of audio. It counts distinct RTA data painted during seconds 1–5, times the first numeric A Slow label paint after an impulse at 1.101 s and the first RTA paint at half the input tone power after a 1 kHz onset at 2.001 s. These onsets are deliberately just past a block boundary. One Linux offscreen run per case, rounded to milliseconds.

| History | Averaging | Fresh paints/s | p95 interval (ms) | Impulse to meter (ms) | Tone to half power (ms) |
|---|---|---:|---:|---:|---:|
| 4 s | Fast | 50 | 22 | 26 | 367 |
| 4 s | None | 50 | 23 | 21 | 184 |
| 300 s | Fast | 50 | 25 | 27 | 365 |
| 300 s | None | 49.5 | 25 | 26 | 187 |

## Where the time goes

* The callback requests 20 ms packets and the host’s low latency setting with a fallback to the host default. The bounded queue covers 3.2 s. The UI checks every 10 ms and skips empty ticks. All four runs completed all 50 measurement blocks.
* With Fast averaging, the p95 time from packet end to processing completion was 6.4 ms with 4 s history and 10.7 ms with 300 s. Per-packet analysis p95 was 1.57 and 1.49 ms respectively. Spectrogram paint p95 increased from 6.91 to 20.41 ms. These historical figures used a 16,384-sample spectrogram FFT and 80 ms hop. The weighted spectrogram now uses 40 ms.
* RTA averaging uses elapsed sample time. Fast and Slow meter previews start from the last committed filter state and never advance logging or Leq. The 100 ms overload recovery decision remains intact.
* The producer models no device buffering or output path. Host settings are requests, not guarantees. Verify with a physical loopback and high-speed camera on the target Mac and Windows systems. Check for input overflows under CPU load and at high sample rates, and compare the same audio with logging on and off.

### Compare CPU across views

Run `python profile_views.py` on an otherwise idle desktop, or set
`QT_QPA_PLATFORM=offscreen` for a separate headless comparison. Use the same
script, platform plugin and dependencies on both revisions. The harness runs
Field with synthetic input, including prefilled 300-second history, demo and
logging cases. Each sample measures process CPU time divided by wall time over
2.4 seconds after warm-up. As in Activity Monitor, 100% means one logical core.
This excludes WindowServer and cannot measure physical input latency. Compare
fresh paints per second and analysis ticks alongside CPU. Repeat short samples
before drawing conclusions about small differences.
