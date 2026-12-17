# Build with python -m PyInstaller --clean --noconfirm Field.spec
import sys, os
from pathlib import Path

extras = [("build/compliance", "compliance")] if os.environ.get("FIELD_BUNDLE") else []
arch = "universal2" if sys.platform == "darwin" and extras else None

a = Analysis(
    ["field.py"],
    datas=extras + [("LICENSE", "."), ("NOTICE.md", ".")],
    excludes=["scipy.datasets", "scipy.io.matlab.tests", "pytest", "tkinter"],
)
# The Windows wheel includes ASIO and foreign-architecture DLLs we do not use.
if sys.platform == "win32":
    a.binaries = [
        b
        for b in a.binaries
        if not Path(b[0])
        .name.lower()
        .startswith(("opengl32sw.dll", "api-ms-win-", "ucrtbase.dll"))
        and (
            "libportaudio" not in b[0].lower()
            or Path(b[0]).name == "libportaudio64bit.dll"
        )
    ]
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    target_arch=arch,
    exclude_binaries=True,
    name="Field",
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Field", upx=False)
if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="Field.app",
        bundle_identifier="audio.field.analyzer",
        target_arch=arch,
        info_plist={
            "NSMicrophoneUsageDescription": "Field uses the selected input to calculate sound levels and spectra. Session logs contain measurements only.",
            "CFBundleShortVersionString": "0.7.0",
        },
    )
