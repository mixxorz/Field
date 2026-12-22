# Field nightly builds

Open [Releases](https://github.com/mixxorz/Field/releases) and choose the newest dated nightly prerelease for manual installation. See [runtime notices](legal/README.md). The Rust packages include the executable and native audio libraries. For PR testing download Field-windows or Field-universal from Actions and keep Field-sources with the build. First launch requires no package download. Store recordings outside the installation folder.

* **Field-windows** — open Field-x64.msi on Windows x64. It installs for the current user in %LOCALAPPDATA%\Programs\Field and adds Field to Start. On the “Field is installed” screen, optionally check **Create a desktop shortcut** before clicking Finish. The box starts unchecked. Open Start and search for Field. Silent installs and passive updates do not add a desktop shortcut. Upgrading keeps an existing shortcut. The installer does not start the app automatically. Older builds may close after “Configuring” without showing a completion screen. Exit Field before upgrading with a newer MSI. Remove through Installed apps.
* **Field-universal** — extract Field-universal.zip in Finder and move Field.app into Applications on macOS 14 or later. This single app runs natively on Intel and Apple silicon.

These are test builds. Windows has no Authenticode signature. The Mac app is ad hoc signed without Developer ID or notarization. OS security checks may block launch. Grant microphone access only for measurement. Use --demo for synthetic input.

## Updates

Open **••• → Check for Updates** in a packaged build. Choose Nightly (dated prereleases) or Stable (the latest v-number release). A check runs in the background. Automatic startup and six-hour checks are opt-in. Use the update dialog to read release notes or retry after an error. Development builds have no feed. Checks use public GitHub release metadata, never session data. Actions-only builds do not appear there.

**This build checks only.** No Field signing identity has been established. Download and installation stay disabled. Release notes, asset hashes supplied by a server and OS ad hoc signatures cannot authorize execution. Enabling install requires a reviewed build pinning a Field-specific Ed25519 public key in src/update.rs (KEY) and an independent signing process. Install that first trusted build manually. No private keys belong in this repository.

For a future signed release, include exactly one Field-version-X.Y.Z.txt marker and a raw 64-byte detached signature named after each asset with .sig appended. Sign the ASCII bytes constructed in Stage::verify using the lowercase SHA-256 digest. This binds the channel, tag, platform filename, increasing MSI version, size and content. Stable uses vN and nightly uses nightly-YYYY-MM-DD. The app rejects downgrades across channels. The current workflow does not sign anything for the updater.

With a trusted key, Download Update shows progress and verifies before staging. End logging, stop measurement and export anything needed from live history. Install & Restart requires confirmation and successful settings sync. The app repeats verification and the session checks, then a separate helper waits for exit and checks the hash before installation. Windows uses MSI with no OS restart. Mac requires a writable parent folder, checks the staged bundle and keeps the prior copy for rollback. This path needs signed end-to-end tests before deployment.

## Automation and reproduction

Adapted independently from [ASC at bad3e01](https://github.com/mixxorz/advanced-show-control/tree/bad3e01b4cc841eab2f4ea4cba97e4dc5f848d1c), including its Manila date, build numbering and update UX. Field uses WiX and its own checks, with no ASC feed or key.

* CI runs on pushes and PRs on Windows x64, macOS Apple silicon and Linux x64. Linux checks the reference measurements and a file-backed PortAudio input. Package jobs also verify the OSM coefficient sources and the upstream file manifest.
* Nightly runs daily at **22:00 UTC, 06:00 the next day in Manila**. GitHub may delay execution. Versions split seconds since 2020 UTC into three MSI fields of 8, 8 and 16 bits.
* Scheduled releases on mixxorz/Field main compare the current commit to the last Manila-dated nightly tag. Unchanged commits and duplicate tags for the same SHA are skipped. A conflicting same-day tag stops publication. No tag is moved. Existing Actions downloads never suppress a release. After native tests, source checks and a final main SHA check, only the publish job gets contents write access. It creates a prerelease with Latest disabled.
* For a test build, choose [Run workflow](https://github.com/mixxorz/Field/actions/workflows/nightly.yml) and leave publish_sha blank. These runs produce only seven-day Actions artifacts. For a manual prerelease, wait for CI on main, choose main and supply its full current commit SHA as publish_sha. This follows the same checks and date rules as the schedule. Other branches and stale pins cannot publish.
* To publish a separate test prerelease on the same day, select test_release alongside the full main publish_sha. It uses test-YYYY-MM-DD-<first 12 SHA characters>, requires the same package checks and never replaces a tag. Install manually from Releases. Test tags are excluded from nightly update discovery and scheduled change detection.
* See [BUILD.md](BUILD.md) for the native build, entry point, verification scope and dependencies. Run installer tests only on disposable hosted runners.

## Corresponding source

Field-source.zip includes the tracked source at the exact revision, the two OSM weighting inputs, the coefficient generator and generated table, PortAudio and Windows ASIO build inputs, notices, build scripts and workflows. Each package embeds that archive under compliance on Windows or Field.app/Contents/Resources/compliance on Mac alongside revision.json and licenses. Field-Rust-source.zip supplies locked third-party Rust sources. See [legal/README.md](legal/README.md).
