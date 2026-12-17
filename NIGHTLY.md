# Field nightly builds

Open [Nightly](https://github.com/mixxorz/Field/actions/workflows/nightly.yml), choose a successful run and download an artifact while signed into GitHub. Extract the outer ZIP. Both packages include Python, Qt and the audio runtime. First launch requires no package download. Store recordings outside the installation folder.

* **Field-windows** — open Field-x64.msi on Windows x64. It installs for the current user in %LOCALAPPDATA%\Programs\Field and adds Field to Start. Exit Field before upgrading with a newer MSI. Remove through Installed apps.
* **Field-universal** — extract Field-universal.zip in Finder and move Field.app into Applications on macOS 14 or later. This single app runs natively on Intel and Apple silicon.

These are test builds. Windows has no Authenticode signature. The Mac app is ad hoc signed without Developer ID or notarization. OS security checks may block launch. Grant microphone access only for measurement. Use --demo for synthetic input.

## Updates

Open **Updates** in a packaged build. Choose Nightly (dated prereleases) or Stable (the latest v-number release). A check runs in the background. Automatic startup and six-hour checks are opt-in. The dot on Updates indicates an available build. Read What's New, choose Later or retry after an error. Development builds have no feed. Checks use public GitHub release metadata, never session data. Actions-only builds do not appear there.

**This build checks only.** No Field signing identity has been established. Download and installation stay disabled. Release notes, asset hashes supplied by a server and OS ad hoc signatures cannot authorize execution. Enabling install requires a reviewed build pinning a Field-specific Ed25519 public key in updates.TRUSTED_KEY and an independent signing process. Install that first trusted build manually. No private keys belong in this repository.

For a future signed release, include exactly one Field-version-X.Y.Z.txt marker and a raw 64-byte detached signature named after each asset with .sig appended. Sign the ASCII bytes returned by Offer.message using the lowercase SHA-256 digest. This binds the channel, tag, platform filename, increasing MSI version, size and content. Stable uses vN and nightly uses nightly-YYYY-MM-DD. The app rejects downgrades across channels. The current workflow does not sign anything for the updater.

With a trusted key, Download Update shows progress and verifies before staging. End logging, stop measurement and export anything needed from live history. Install & Restart requires confirmation and successful settings sync. The app repeats verification and the session checks, then a separate helper waits for exit and checks the hash before installation. Windows uses MSI with no OS restart. Mac requires a writable parent folder, checks the staged bundle and keeps the prior copy for rollback. This path needs signed end-to-end tests before deployment.

## Automation and reproduction

Adapted independently from [ASC at bad3e01](https://github.com/mixxorz/advanced-show-control/tree/bad3e01b4cc841eab2f4ea4cba97e4dc5f848d1c), including its Manila date, build numbering and update UX. Field uses WiX and its own checks, with no ASC feed or key.

* CI runs on pushes and PRs on Windows x64, macOS Apple silicon and Linux x64. Linux also checks the OSM sources, compiled comparisons and a file-backed PortAudio input.
* Nightly runs daily at **22:00 UTC, 06:00 the next day in Manila**. GitHub may delay execution. Run workflow on a branch to exercise packaging. Manual runs only upload seven-day artifacts. Versions split seconds since 2020 UTC into three MSI fields of 8, 8 and 16 bits.
* Manual runs always build. In artifact-only mode the scheduled main run checks the ten most recent matching Nightly runs for the exact SHA on main, ignoring manual runs and earlier scheduled skips. It reuses the last successful scheduled build only when both build jobs and both native Mac checks passed and both Field-windows and Field-universal are still present, nonempty, unexpired and have SHA-256 digests in Actions metadata. The planner does not download them again. A failed build, missing or expired package, inconclusive history or API error triggers a fresh build. Only the planning job needs Actions read access.
* Durable downloads are opt-in. In this mode the planner ignores Actions history and checks dated nightly tags. It skips unchanged commits and identical same-day tags and refuses to move a conflicting tag. Only a scheduled run on mixxorz/Field main with FIELD_PUBLISH_NIGHTLIES set to true as a repository variable can create a dated prerelease after native checks, source comparisons and a main SHA check. This is the only job with write permissions. It never sets Latest.
* See .github/workflows/nightly.yml for exact commands. Start with a clean Git checkout. Use the specified CPython and hash-locked wheels, set RELEASE_TAG and VERSION, then run python packaging_src/native.py build. Mac builds use a disposable universal Python environment on Apple silicon. The script combines Intel and ARM wheel slices in that environment. WiX 5 packaging and destructive installer tests in packaging_src/windows.ps1 are restricted to disposable hosted runners. See BUILD.md for simpler local builds.
* Mac runners check both architectures of every Mach-O, verify signatures and launch the same archive on each CPU with Qt offscreen. Windows tests install, launch the Start shortcut target, upgrade from a lower test version of the same payload, relaunch and uninstall. Both use --smoke --spectrogram --require-driver. These tests cover demo rendering and device enumeration. They do not verify microphone calibration, interactive trust prompts or a real signed update.

## Corresponding source

Field-source.zip contains every tracked file of the exact revision, including OSM sources, build scripts and workflows. Each package also embeds it under _internal/compliance on Windows or Field.app/Contents/Resources/compliance on Mac alongside revision.json, notices and licenses. Look up the commit at https://github.com/mixxorz/Field/tree/ followed by the SHA in the version marker. See legal/README.md for dependency sources and rebuilding rights.
