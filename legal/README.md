# Offline runtime

Field is licensed under GPL-3.0-or-later. The complete Field source, including build scripts and the pinned OSM subset, accompanies the package in Field-source.zip. See revision.json for the build and module versions.

PySide6 Essentials, Shiboken6 and Qt 6.12.1 are provided under their open-source terms (LGPL v3 for the bindings and eligible Qt libraries, GPL v3 for any GPL-only modules). Copyright The Qt Company Ltd and contributors. No commercial license is required or granted by this package. See LGPL-3.txt and LICENSE. You may replace the shared libraries, modify and debug the application and rebuild from source. A modified macOS bundle may need local ad hoc signing with codesign. Matching sources and third-party attribution records are available from the Qt Project:

* https://download.qt.io/official_releases/qt/6.12/6.12.1/submodules/qtbase-everywhere-src-6.12.1.tar.xz
  SHA-256 `cd837bb9fd631e20439a04eaa0c2f252f19ad92fdf5adf10229d0fbc2fab2d53`
* https://download.qt.io/official_releases/qt/6.12/6.12.1/submodules/qtsvg-everywhere-src-6.12.1.tar.xz
  SHA-256 `6a7157a9a0556a129ae6582c7fbe57a0d6c0b83083cfcbd38d5d4a93b30c46e1`
* https://download.qt.io/official_releases/qt/6.12/6.12.1/submodules/qtimageformats-everywhere-src-6.12.1.tar.xz
  SHA-256 `20a40732228cf0734c5b2335d4a816c1cab97dcdcc6d13073c0b1065e1c6c608`
* https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.1-src/pyside-setup-everywhere-src-6.12.1.tar.xz
  SHA-256 `0aa1cc6fccad1a3d326c01a793597d2c7cc9c81a9da2c2dd37e5d0bab04f2300`
* https://doc.qt.io/qt-6/licenses-used-in-qt.html

Python is distributed under the PSF license, PyInstaller under the GPL with its bootloader exception. Other notices accompany this directory under third-party, including NumPy, SciPy, their BLAS and compiler runtime notices, CFFI, pycparser, python-sounddevice and PyNaCl. PortAudio and libsodium notices are included here. The main Windows process uses the original PortAudio DLL without ASIO. The isolated ASIO process uses the source build below. Intel and ARM64 Mach-O slices of the locked scientific and CFFI wheels are combined with lipo without changing their source.


## Using and replacing the runtime

Each GitHub nightly also mirrors these four unmodified source archives in Field-Qt-source.zip. They cover Qt Core, Gui, Widgets, Network, DBus, platform and image plugins, SVG, PySide and Shiboken. See Qt-notices.txt and LGPL-3.txt. Shiboken adapts Python 3.7 signature and buffer code, Copyright © 2001–2018 Python Software Foundation, all rights reserved (PSF-3.7.0.txt). The Qt wheel's alternative commercial terms do not govern this open-source distribution.

You can reverse engineer for debugging modifications. Close Field and work on a copy. Replace the ABI-compatible DLLs, plugins and bindings under _internal/PySide6 and _internal/shiboken6 on Windows, or the corresponding frameworks, dylibs, plugins and extension modules under Field.app/Contents/Frameworks on macOS, retaining symlinks and both architectures. For a modified Mac copy run `codesign --force --deep --sign - Field.app` locally. Alternatively extract Field-source.zip, install requirements.txt in a Python 3.12 environment, replace the installed bindings or libraries with your build, and run python field.py. No Field signing key is required. See BUILD.md for rebuilding.

## Other components

* OpenSSL 3, Copyright The OpenSSL Project Authors, and PyNaCl are distributed under Apache-2.0.txt. The unmodified certifi PEM certificate data is available in certifi/cacert.pem and at https://pypi.org/project/certifi/2026.11.20/#files under MPL-2.0.txt.
* Microsoft runtime components on Windows are Microsoft Distributable Code, Copyright Microsoft Corporation. By using or redistributing those components you agree to the Microsoft Distributable Code conditions in Python-LICENSE.txt. Keep notices intact, distribute only with the program for Microsoft platforms and do not imply endorsement. These conditions cover only Microsoft's components. Field remains GPL-3.0-or-later.
* The wheel licenses under third-party also cover bundled OpenBLAS and GCC runtime exceptions, and the PyInstaller bootloader exception. The runtime is dynamically loaded. Package versions are recorded in revision.json and wheel hashes in the corresponding source locks directory.

## From the CPython 3.12.10 Windows license

This program is linked with and uses Microsoft Distributable Code,
copyrighted by Microsoft Corporation. The Microsoft Distributable Code
is embedded in each .exe, .dll and .pyd file as a result of running
the code through a linker.

If you further distribute programs that include the Microsoft
Distributable Code, you must comply with the restrictions on
distribution specified by Microsoft. In particular, you must require
distributors and external end users to agree to terms that protect the
Microsoft Distributable Code at least as much as Microsoft's own
requirements for the Distributable Code. See Microsoft's documentation
(included in its developer tools and on its website at microsoft.com)
for specific details.

Redistribution of the Windows binary build of the Python interpreter
complies with this agreement, provided that you do not:

- alter any copyright, trademark or patent notice in Microsoft's
Distributable Code;

- use Microsoft's trademarks in your programs' names or in a way that
suggests your programs come from or are endorsed by Microsoft;

- distribute Microsoft's Distributable Code to run on a platform other
than Microsoft operating systems, run-time technologies or application
platforms; or

- include Microsoft Distributable Code in malicious, deceptive or
unlawful programs.

These restrictions apply only to the Microsoft Distributable Code as
defined above, not to Python itself or any programs running on the
Python interpreter. The redistribution of the Python interpreter and
libraries is governed by the Python Software License included with this
file, or by other licenses as marked.

### Optional Windows ASIO host
The extra DLL is built from source using packaging_src/asio.py. Field selects the **GPL version 3** option for the Steinberg ASIO SDK interface files. The host helpers retain their embedded BSD notices. See Steinberg.txt, PortAudio.txt and LICENSE. The resulting ASIO-enabled combination is distributed under GPLv3. Field's own source and Open Sound Meter code retain their original terms. ASIO is a trademark of Steinberg Media Technologies GmbH. No ASIO driver is included.

Field-source.zip contains upstream/windows-audio.zip with the unmodified Windows build inputs, original headers and licenses. Rebuild from the source root with Python 3.12, CMake and Visual Studio C++ x64 using `python packaging_src/asio.py`. The script applies the documented Windows type compatibility, clock preservation and channel discovery changes (an unavailable channel name no longer hides the entire device, while capture still requires valid selected channel information) in a build directory only. Original downloads and SHA-256 values:

* https://codeload.github.com/PortAudio/portaudio/zip/628552cae0e9fefc3d035cc86ad93fa7574928cf — 86cff1747dcb37f62079d11550dbdffc9689f918258749719fd855a58d229f01
* https://www.steinberg.net/asiosdk — ef5c3d2d6ce0ee83adfd90dad9fc1c77a7e0e82e46218312ff610919503d8da6 (December 2026 download, Windows host subset only). https://www.steinberg.net/developers/asiosdk-open/
