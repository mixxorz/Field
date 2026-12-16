# Field nightly builds

Open [Nightly](https://github.com/mixxorz/Field/actions/workflows/nightly.yml), choose a successful run and download the desired Actions artifact while signed into GitHub. Extract both the outer download and the Field ZIP. Keep the extracted contents together.

* Windows x64 — run Field.exe with 64-bit CPython 3.12 and the Python launcher (py) installed.
* macOS 14+ Apple silicon or Intel — open Field.app with matching-architecture Python 3.12 installed. The launcher searches PATH, the python.org 3.12 framework and Homebrew paths. From Terminal run Field.app/Contents/MacOS/Field --demo for startup diagnostics.

These are unsigned native launchers with the editable application source. Neither a bundled Python runtime nor a notarized installer is included. OS security checks may block launch. First launch needs internet and may take several minutes. It installs the seven hash-locked runtime wheels locally under LOCALAPPDATA/Field or ~/.cache/Field. Later launches reuse that environment. Grant microphone permission only when you intend to measure. Use --demo for synthetic input.

## Automation

* [CI](https://github.com/mixxorz/Field/actions/workflows/ci.yml) runs for pushes and pull requests. It runs the suite and demo entry point on Windows x64, macOS Apple silicon and Linux x64. Linux also verifies the pinned Open Sound Meter sources, compiles the comparison checks and exercises an isolated file-backed PortAudio input.
* Nightly builds run daily at 18:23 UTC, which is 02:23 the following day in Manila. GitHub may delay scheduled runs. Use **Run workflow** on main for an on-demand build. A change to the nightly workflow itself on main also verifies packaging.
* Each native job runs tests, builds from a clean checkout, extracts the ZIP and starts its actual executable with --smoke --spectrogram --require-driver using the native Windows Qt plugin on Windows and Qt offscreen on macOS. This exercises demo analysis, rendering and device enumeration. It cannot verify microphone permissions, physical calibration, interactive desktop behavior or OS trust dialogs.
* Artifacts named Field-windows-x64, Field-macos-arm64 and Field-macos-x64 include dist/Field-0.7-PLATFORM-SHORTSHA.zip and two smoke PNGs (the dist prefix is removed on upload). Retention is seven days. No tag or release is created. Workflow permissions are read-only for repository contents.

## Corresponding source

Each inner ZIP carries LICENSE, NOTICE.md and REVISION.txt. Find the matching complete source under source on Windows or Field.app/Contents/Resources/source on Mac, including the vendored OSM files, build scripts and workflow definitions. The same revision is freely available via the exact public GitHub tree URL in REVISION.txt. Check out that commit with Git and run python packaging_src/package.py using CPython 3.12 and the target compiler (Clang with Visual Studio SDK on Windows, Xcode command line tools on macOS). The script archives HEAD, not unstaged edits. Commit local modifications before rebuilding or run the modified Python source directly. No signing key is required. See BUILD.md for the separate local PyInstaller option.
