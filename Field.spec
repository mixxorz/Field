# Build with python -m PyInstaller --clean --noconfirm Field.spec
import sys, os
from pathlib import Path

extras = [("build/compliance", "compliance")] if os.environ.get("FIELD_BUNDLE") else []
arch = "universal2" if sys.platform == "darwin" and extras else None

mac_info = {"LSMinimumSystemVersion": "14.0"}
if sys.platform != "darwin":
    extras.append(("icons/Field.ico", "icons"))
elif arch or os.environ.get("FIELD_ICON_COMPOSER"):
    import subprocess

    output = Path("build/FieldIcon").resolve()
    output.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "xcrun", "actool", "--compile", str(output),
            "--platform", "macosx", "--minimum-deployment-target", "14.0",
            "--target-device", "mac", "--app-icon", "Field",
            "--output-partial-info-plist", str(output / "partial.plist"),
            "--warnings", "--notices", str(Path("icons/Field.icon").resolve()),
        ],
        check=True,
    )
    extras.append((str(output / "Assets.car"), "."))
    mac_info["CFBundleIconName"] = "Field"

a = Analysis(
    ["field.py"],
    datas=extras + [("fonts/KodeMono.ttf", "fonts"), ("fonts/OFL.txt", "fonts"), ("LICENSE", "."), ("NOTICE.md", ".")],
    excludes=["scipy.datasets", "scipy.io.matlab.tests", "pytest", "tkinter"],
)
# The Windows wheel includes ASIO and foreign DLLs. native.py installs our own ASIO build.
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
    icon="icons/Field.ico" if sys.platform == "win32" else None,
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
        icon="icons/Field.icns",
        info_plist={
            **mac_info,
            "NSMicrophoneUsageDescription": "Field uses the selected input to calculate sound levels and spectra. Session logs contain measurements only.",
            "CFBundleShortVersionString": "0.7.0",
        },
    )
