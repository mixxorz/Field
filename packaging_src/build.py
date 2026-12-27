# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline build orchestration. No Python components in the runtime."""

from pathlib import Path
import os, sys, subprocess, shutil, zipfile, plistlib, json, tomllib

root = Path.cwd()
target = root / "target"
out = root / "out"
out.mkdir(exist_ok=True)
version = os.environ["FIELD_VERSION"] = os.environ["VERSION"]
tag = os.environ["FIELD_TAG"] = os.environ["TAG"]
sha = os.environ["GITHUB_SHA"]
(out / f"Field-version-{version}.txt").write_bytes(sha.encode() + b"\n")


def run(*args):
    subprocess.run(args, check=True)


def compliance(path):
    path.mkdir(parents=True, exist_ok=True)
    for file in [
        "LICENSE",
        "THIRD_PARTY_NOTICES.md",
        "out/Field-source.zip",
        "fonts/OFL.txt",
    ]:
        shutil.copy(file, path)
    shutil.copytree("legal", path / "legal", dirs_exist_ok=True)
    shutil.copytree("out/notices", path / "third-party", dirs_exist_ok=True)
    (path / "revision.json").write_text(
        json.dumps(dict(version=version, tag=tag, sha=sha, channel="stable" if tag.startswith("v") else "nightly"))
    )


def build(arch):
    run("cargo", "build", "--locked", "--release", "--target", arch)
    return target / arch / "release"


if sys.platform == "win32":
    import asio

    os.environ["CARGO_TARGET_X86_64_PC_WINDOWS_MSVC_RUSTFLAGS"] = (
        "-C target-feature=+crt-static"
    )
    payload = root / "dist/Field"
    compliance(payload / "compliance")
    asio.build()
    shutil.copy("build/libportaudio64bit-asio.dll", payload / "FieldASIO.dll")
    run(
        "cmake",
        "-S",
        "build/pa-win/portaudio",
        "-B",
        "build/regular",
        "-A",
        "x64",
        "-DPA_USE_ASIO=OFF",
        "-DPA_BUILD_SHARED_LIBS=ON",
    )
    run(
        "cmake",
        "--build",
        "build/regular",
        "--config",
        "Release",
        "--target",
        "portaudio",
    )
    shutil.copy(
        next(Path("build/regular").rglob("portaudio.dll")), payload / "portaudio.dll"
    )
    shutil.copy(build("x86_64-pc-windows-msvc") / "field.exe", payload / "Field.exe")
else:
    os.environ["MACOSX_DEPLOYMENT_TARGET"] = "14.0"
    bundle = root / "dist/Field.app"
    contents = bundle / "Contents"
    mac = contents / "MacOS"
    mac.mkdir(parents=True, exist_ok=True)
    res = contents / "Resources"
    compliance(res / "compliance")
    with zipfile.ZipFile("upstream/portaudio.zip") as z:
        z.extractall("build")
    pa = next(Path("build").glob("portaudio-*"))
    run(
        "cmake",
        "-S",
        pa,
        "-B",
        "build/pa-mac",
        "-DCMAKE_OSX_ARCHITECTURES=x86_64;arm64",
        "-DCMAKE_OSX_DEPLOYMENT_TARGET=14.0",
        "-DPA_BUILD_SHARED_LIBS=ON",
        "-DCMAKE_BUILD_TYPE=Release",
    )
    run("cmake", "--build", "build/pa-mac", "--target", "portaudio")
    dylib = mac / "libportaudio.2.dylib"
    shutil.copy(next(Path("build/pa-mac").rglob("libportaudio.dylib")), dylib)
    run("codesign", "--force", "--sign", "-", dylib)
    run(
        "xcrun",
        "actool",
        "--compile",
        res,
        "--platform",
        "macosx",
        "--minimum-deployment-target",
        "14.0",
        "--target-device",
        "mac",
        "--app-icon",
        "Field",
        "--output-partial-info-plist",
        "build/partial.plist",
        "--warnings",
        "--notices",
        root / "icons/Field.icon",
    )
    shutil.copy("icons/Field.icns", res)
    info = dict(
        CFBundleName="Field",
        CFBundleDisplayName="Field",
        CFBundlePackageType="APPL",
        CFBundleIdentifier="audio.field.analyzer",
        CFBundleExecutable="Field",
        CFBundleVersion=version,
        CFBundleShortVersionString=tomllib.loads(Path("Cargo.toml").read_text())["package"]["version"],
        CFBundleIconName="Field",
        CFBundleIconFile="Field.icns",
        LSMinimumSystemVersion="14.0",
        NSHighResolutionCapable=True,
        NSMicrophoneUsageDescription="Field uses the selected input to calculate sound levels and spectra. Session logs contain measurements only.",
    )
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    bins = [build(cpu + "-apple-darwin") / "field" for cpu in ["aarch64", "x86_64"]]
    run("lipo", "-create", *bins, "-output", mac / "Field")
    run("codesign", "--force", "--sign", "-", bundle)
    run("ditto", "-c", "-k", "--keepParent", bundle, out / "Field-universal.zip")
