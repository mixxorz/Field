# Building Field 0.7 locally

The Python source and optional Field.pyz run with the dependencies in requirements.txt. These instructions build for one host architecture. For the Universal 2 and MSI workflow see NIGHTLY.md. Host builds need CPython 3.12 with pip and venv. Native checks need an interactive desktop, or an offscreen Qt plugin for headless smoke checks. Use a new working folder to avoid replacing prior build outputs.

## Windows 10/11 x64

Extract to a short path. In Command Prompt at the folder with field.py run

    py -3.12 -m venv .build
    .build\Scripts\python.exe native_build.py

Use dist\Field\Field.exe or extract the complete dist\Field-0.7-win_amd64.zip. Keep the _internal directory beside the executable.

## macOS 14 or newer

Use a native Python for the intended architecture (arm64 or x86_64). In Terminal run

    python3.12 -m venv .build
    .build/bin/python native_build.py

Open dist/Field.app. The local archive uses ditto to preserve the bundle layout. The microphone purpose string is included in Info.plist. No Developer ID signature or notarization is supplied. These scripts do not modify platform security settings.

## Verification procedure

The script installs a SHA-256-locked set of runtime and packaging dependencies on each target OS. Then it checks dependencies, runs tests, freezes Field with PyInstaller, verifies the actual packaged entry point using --smoke --require-driver in a fresh folder, and archives only on success. Smoke opens the demo, checks PortAudio can initialize and enumerate devices, verifies FFT output, and captures a screenshot in dist. The script makes no release, repository or CI changes. Any existing authorized private runner can execute the commands in its own checkout. The .build environment should be created outside a synced/shared location. No signing secrets are needed.

To check all three dependency sets from a separate machine, use Python 3.12 and run

    python native_build.py --stage

This downloads into wheelhouse, validates locked hashes, performs ZIP integrity checks and inspects the binary signatures of Qt's GUI plugin, PortAudio and PyInstaller's windowed bootloader. It cannot exercise native loading or microphone permissions. A fresh offline host can use a copied target wheelhouse by setting PIP_NO_INDEX=1 and PIP_FIND_LINKS to that directory before running the host script. The host's Python patch version, SDK and native linker can still affect binary output.

## Remaining target checks

On both operating systems test the packaged executable with an actual two-channel interface, microphone permission denial/recovery, safe disconnection and rescan, gain changes and a known SPL calibrator. Compare A Slow and both Leq windows with a reference instrument including the full 60-minute rollover, perform a sustained log and reopen it after restart. Check the PDF, CSV and PNG for clipping and time ranges. These physical and native-host checks remain open.

For local Linux verification only, install the distribution PortAudio library, Qt platform dependencies, Python 3.12, requirements.txt and PyInstaller 6.22.3 in a venv. The host script uses the active environment on Linux. Run python check_alsa.py for an isolated stereo file-backed ALSA test. It uses an unpaced virtual input, not microphone hardware. See NOTICE.md before distributing any frozen output.
