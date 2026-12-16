# Build with python -m PyInstaller --clean --noconfirm Field.spec
import sys

a = Analysis(
    ["field.py"],
    datas=[("LICENSE", "."), ("NOTICE.md", ".")],
    excludes=["scipy.datasets", "scipy.io.matlab.tests", "pytest", "tkinter"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True, name="Field", console=False, upx=False
)
coll = COLLECT(exe, a.binaries, a.datas, name="Field", upx=False)
if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="Field.app",
        bundle_identifier="audio.field.analyzer",
        info_plist={
            "NSMicrophoneUsageDescription": "Field uses the selected input to calculate sound levels and spectra. Session logs contain measurements only.",
            "CFBundleShortVersionString": "0.7.0",
        },
    )
