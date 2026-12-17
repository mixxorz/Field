# Field live timing

This is a software timing test, not a microphone-to-screen latency measurement. Run `QT_QPA_PLATFORM=offscreen python profile_live.py` in a clean Python 3.12 environment with Field dependencies. Repeat with `--quick`, then `--quick --none`. To compare with the first nightly, copy the same script into a checkout of 4d8c5ae and run without flags.

The harness clicks Start in a 1320 × 900 split view with three meters. A paced producer thread supplies 48 kHz mono data through the real callback, replacing the driver. It prefills the history ring with synthetic rows and runs five seconds of audio. It counts distinct RTA data painted during seconds 1–5, times the first numeric A Slow label paint after an impulse at 1.101 s and the first RTA paint at half the input tone power after a 1 kHz onset at 2.001 s. These onsets are deliberately just past a block boundary. One Linux offscreen run per case, rounded to milliseconds.

| History | Window / averaging | Fresh paints/s | p95 interval | Impulse to meter | Tone to half power |
|---|---|---:|---:|---:|---:|
| 4 s | Released / Fast | 10 | 122 | 105 | 527 |
| 4 s | Detailed / Fast | 50 | 22 | 27 | 546 |
| 4 s | Quick / Fast | 50 | 22 | 23 | 264 |
| 4 s | Quick / None | 49 | 22 | 21 | 103 |
| 300 s | Released / Fast | 10 | 122 | 122 | 505 |
| 300 s | Detailed / Fast | 50 | 21 | 22 | 543 |
| 300 s | Quick / Fast | 50 | 23 | 20 | 261 |
| 300 s | Quick / None | 50 | 21 | 20 | 103 |

## Where the time goes

* Released capture requested 100 ms at a time and polled every 40 ms. New capture requests 20 ms packets and the host's low latency setting, falling back to the host default if opening fails. The bounded queue still covers 3.2 s. The UI checks every 10 ms and skips empty ticks. With 300 s history the p95 packet-end to processing-complete time was 24 ms released and 4 ms Detailed. Per-packet analysis p95 was 1.89 and 1.14 ms respectively. All 50 measurement blocks completed in each case.
* More frequent FFTs cost CPU. With 4 s history the process used 0.73 CPU seconds released and 0.94 Detailed over the test. With 300 s both used about 1.17 CPU seconds. History redraws follow new spectrum frames. At 300 s the spectrogram paint p95 was 12.94 ms released and 11.95 ms Detailed. Paint distributions include cache hits and the number of redraws differs. Heavy drawing can still delay the UI thread.
* Detailed improves pacing but did not shorten the tone's half-power response. Window centering, phase relative to the update and averaging all matter. Quick trades 1.46 Hz FFT bins for 5.86 Hz bins at 48 kHz. Both options update the RTA average using elapsed sample time. Fast/Slow meter previews start from the last committed filter state and never advance logging or Leq. The 100 ms overload recovery decision remains intact.
* The producer models no device buffering or output path. Host settings are requests, not guarantees. Verify with a physical loopback and high-speed camera on the target Mac and Windows systems. Check for input overflows under CPU load and at high sample rates, and compare the same audio with logging on and off.
