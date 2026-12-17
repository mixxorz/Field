# Offline runtime

Field is licensed under GPL-3.0-or-later. The complete Field source, including build scripts and the pinned OSM subset, accompanies the package in Field-source.zip. See revision.json for the build and module versions.

PySide6 Essentials, Shiboken6 and Qt 6.12.1 are provided under their open-source terms (LGPL v3 for the bindings and eligible Qt libraries, GPL v3 for any GPL-only modules). Copyright The Qt Company Ltd and contributors. No commercial license is required or granted by this package. See LGPL-3.txt and LICENSE. You may replace the shared libraries, modify and debug the application and rebuild from source. A modified macOS bundle may need local ad hoc signing with codesign. Matching sources and third-party attribution records are available from the Qt Project:

* https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.1-src/pyside-setup-everywhere-src-6.12.1.tar.xz
* https://download.qt.io/archive/qt/6.12/6.12.1/submodules/ (qtbase, qtsvg, qtimageformats, qtnetworkauth, qtshadertools and qtdeclarative, version 6.12.1)
* https://doc.qt.io/qt-6/licenses-used-in-qt.html

Python is distributed under the PSF license, PyInstaller under the GPL with its bootloader exception. Other notices accompany this directory under third-party, including NumPy, SciPy, their BLAS and compiler runtime notices, CFFI, pycparser, python-sounddevice and PyNaCl. PortAudio and libsodium notices are included here. Windows uses the standard PortAudio DLL without ASIO. Intel and ARM64 Mach-O slices of the locked scientific and CFFI wheels are combined with lipo without changing their source.
