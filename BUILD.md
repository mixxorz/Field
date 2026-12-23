# Building Field 0.8

Use stable Rust with edition 2024 support, Cargo.lock and a platform compiler. Development used Rust 1.100.1. GPUI Kit is pinned to 0.6.1. As in Advanced Show Control, the package uses a static Windows CRT and joins two native builds on Mac. Field targets macOS 14.0 and has its own installer, updater and data paths.

## Local run

Use `cargo build --locked --release`, then run `target/release/field --demo`. Windows adds .exe. Linux development requires a graphical session, Vulkan, X11 or Wayland, fonts and PortAudio. See .github/workflows/ci.yml for Ubuntu packages. The native packages place libportaudio.2.dylib on Mac or portaudio.dll and FieldASIO.dll on Windows beside the executable. Without these, only synthetic input is available. No Python or Qt is needed to run the application.

* With no arguments, select an input and channel, then Start or Record. The developer flag `--demo` starts synthetic input for this launch only. On Mac use `open -n /Applications/Field.app --args --demo`. The input picker only lists hardware inputs. `--spectrogram` selects that tab.
* `--smoke` uses disposable settings, starts Demo and checks history, raster, RTA and meters. Run in a scratch folder. Native Mac and Windows builds save Field-live.png and optionally Field-spectrogram.png. Add `--require-driver` for PortAudio enumeration, `--require-asio` for the Windows ASIO host and `--require-updater` for packaged build metadata. None opens a real microphone. The internal `--audio-worker` protocol uses child pipes for enumeration and single-channel capture.
* `cargo test --locked` covers measurements, recovery, settings migration, reports, raster and update checks. Use `python3 -m unittest test_plan` for publishing gates, `cargo test --locked weighting -- --nocapture` for filter response and `python3 fixtures/alsa.py target/release/field` on a disposable Linux host with ALSA file support for actual PortAudio capture. Python is used for build and verification tools only. The engine computes its A and C filters once at initialization. See [PROVENANCE.md](PROVENANCE.md) for the filter equations and source checks.
* To rebuild the reference data, install the dependencies from a separate checkout of 78ceb1138e03ff9e1efd210bd57c6b6b5762cddf and run `PYTHONPATH=/path/to/that/checkout python fixtures/reference.py` from this checkout on Linux. It reads the former engine, QSettings and logger. Tests use stored data and need no interpreter. The old unit tests run against that old checkout only.

## Native packages

Follow .github/workflows/packages.yml on clean disposable runners. Use Python 3.12 for build orchestration, Rust stable, CMake, Git and an exact clean revision. Run `python packaging_src/sources.py` once from a Git checkout after fetching locked crates. Retain out including dependency notices for both platform builds. Set GITHUB_SHA to the full revision, VERSION to the three-component MSI version and TAG to the intended build identifier. For local checks use a private development tag. Run `python packaging_src/build.py`.

* On Apple silicon with Xcode 26, install both Apple targets with `rustup target add aarch64-apple-darwin x86_64-apple-darwin`. Verify the extracted out/Field-universal.zip, deployment target of both slices, icon, notices and ad hoc signature using the verify-mac steps. No Developer ID or notarization.
* On Windows x64 use Visual Studio C++ and install build-only PE inspection with `python -m pip install --require-hashes -r packaging_src/pefile.txt`. The payload is dist/Field. The WiX definition is packaging_src/installer.wxs. Use packaging_src/windows.ps1 only in disposable GitHub-hosted CI. It builds out/Field-x64.msi, installs and removes products and checks shortcuts. No Authenticode key.
* Distribute matching source archives alongside packages. See NIGHTLY.md and legal/README.md. To rebuild a modified copy, commit changes locally and repeat the build with the new revision. The scheduler and main-branch publication gates are separate from PR tests.

## Migration from the [former Qt application](https://github.com/mixxorz/Field/tree/78ceb1138e03ff9e1efd210bd57c6b6b5762cddf)

| Earlier behavior | Current implementation |
|---|---|
| field.py, controls, dialogs, input and recording locks | src/main.rs, src/ui.rs, src/ui/controls.rs, src/live.rs |
| QSettings, host/device/channel/rate keys | src/settings.rs reads Field.ini, atomically replaces only Field.json |
| Sounddevice, worker and Windows ASIO helper | src/audio.rs with PortAudio C ABI, per-stream child process, bounded queues and separate ASIO scan |
| engine, spectrogram, weighting | src/dsp.rs, src/dsp/weighting.rs |
| plots and interaction | src/raster.rs and src/ui.rs, native resolution, cached rows and GPUI texture presentation |
| .field, reports and exports | src/report.rs and src/chart.rs |
| Feed selection, signature checks and restart | src/update.rs, src/install.ps1 and src/install.sh |
| Icons, version metadata, sources and installers | build.rs, icons, packaging_src and .github/workflows |

GPUI selectors open anchored lists. The session report opens as a modal over the live view. The rendering path still calculates spectral colors on CPU and uploads a composed image when it changes. A graphics adapter is required for GPUI.
