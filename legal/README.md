# Third-party software

Field 0.8 links Rust libraries listed in Cargo.lock. The compliance directory includes their license files and a crate inventory. The matching Field-Rust-source.zip includes the original .crate tarballs with inline notices, sources and license texts. Field-source.zip contains the application, build instructions and the PortAudio and ASIO inputs. The macOS PortAudio library uses the complete pinned PortAudio archive listed below. No Python, Qt or interpreter is part of the application. The editable icon sources and Kode Mono license accompany the source. See BUILD.md.

### Optional Windows ASIO host
The extra DLL is built from source using packaging_src/asio.py. Field selects the **GPL version 3** option for the Steinberg ASIO SDK interface files. The host helpers retain their embedded BSD notices. See Steinberg.txt, PortAudio.txt and LICENSE. The resulting ASIO-enabled combination is distributed under GPLv3. Field's own source and Open Sound Meter code retain their original terms. ASIO is a trademark of Steinberg Media Technologies GmbH. No ASIO driver is included.

Field-source.zip contains upstream/windows-audio.zip with the unmodified Windows build inputs, original headers and licenses. Rebuild from the source root with Python 3.12, CMake and Visual Studio C++ x64 using `python packaging_src/asio.py`. The script applies the documented Windows type compatibility, clock preservation and channel discovery changes (an unavailable channel name no longer hides the entire device, while capture still requires valid selected channel information) in a build directory only. Original downloads and SHA-256 values:

* https://codeload.github.com/PortAudio/portaudio/zip/628552cae0e9fefc3d035cc86ad93fa7574928cf — 86cff1747dcb37f62079d11550dbdffc9689f918258749719fd855a58d229f01
* https://www.steinberg.net/asiosdk — ef5c3d2d6ce0ee83adfd90dad9fc1c77a7e0e82e46218312ff610919503d8da6 (December 2026 download, Windows host subset only). https://www.steinberg.net/developers/asiosdk-open/
