# Building Field

Use stable Rust with edition 2024 support and the native platform toolchain.

```sh
cargo test --locked
cargo run --locked --release -- --demo
```

Omit `--demo` for normal startup. For hardware input, place the PortAudio library
beside the executable (`libportaudio.2.dylib` on macOS, `portaudio.dll` on Windows).
Windows ASIO also needs `FieldASIO.dll`. The package build supplies these libraries.
Run with `--smoke --spectrogram --require-driver` to test rendering and device
enumeration without opening a microphone.

Target Apple silicon on macOS 14+ and Windows 11 x64 with hardware graphics.
Universal 2 also supports Intel Macs. Linux is used for [CI](.github/workflows/ci.yml) only.
Validate performance on physical hardware with Core Audio or ASIO, including
SoundGrid channel 44 when available. Report the workload, hardware or VM, renderer
and any unknowns. Intel Mac performance and software rendering on VMs, Windows
Server or Remote Desktop are outside the performance targets.

## Native packages

Follow [the packaging workflow](.github/workflows/packages.yml) from a clean Git
checkout with Python 3.12 and CMake. Commit local modifications before packaging.
The source archive comes from HEAD.

1. Run `python packaging_src/sources.py` to collect both source archives and dependency notices in `out/`.
2. Set `GITHUB_SHA` to the full commit, `VERSION` to a three-part MSI version and `TAG` to a build identifier.
3. Run `python packaging_src/build.py` on the target platform.
   - **macOS** requires Xcode 26 and both targets installed with
     `rustup target add aarch64-apple-darwin x86_64-apple-darwin`. Output is `out/Field-universal.zip`.
   - **Windows** requires Visual Studio C++ x64. The build creates `dist/Field`.
     With the .NET 8 SDK, run `./packaging_src/windows.ps1` in PowerShell 7 to
     install the pinned Velopack CLI locally and build Setup, per-user MSI, feed
     and full package in `out/`. Use a fresh build directory for each version.
     Only run `test_windows.ps1` in the packaging workflow on disposable Windows
     runners. It installs and removes Field. The PR-only update test signs a local
     fixture with a test key in a separate test executable, never in the app.

Distribute the matching `Field-source.zip` and `Field-Rust-source.zip` alongside
the binaries. The first includes the build scripts and native audio sources.
The second contains the locked Rust crate archives. To rebuild from an extracted
Field source archive, initialize a Git repository and commit the complete tree
before step 1. Use `git add -f website/public` to include the PNG files ignored by default.
Run `python -m unittest test_plan` to check the release gates.
The [nightly workflow](.github/workflows/nightly.yml) builds without publishing
when run manually with an empty `publish_sha`.

## Reproducing assets and fixtures

- Regenerate the original app icons with `python icons/generate.py` and PySide6.
  Edit the macOS layers in `icons/Field.icon` with Icon Composer.
- Generate the meter font with fontTools 4.61.1 using
  `fonttools varLib.instancer fonts/KodeMono.ttf wght=600 wdth=100 ROND=0 --update-name-table --no-recalc-timestamp -o fonts/KodeMono-SemiBold.ttf`.
- To regenerate the frozen numerical fixtures, install the dependencies of the
  [reference checkout](https://github.com/mixxorz/Field/tree/78ceb1138e03ff9e1efd210bd57c6b6b5762cddf)
  separately on Linux and run `PYTHONPATH=/path/to/reference python fixtures/reference.py`.
