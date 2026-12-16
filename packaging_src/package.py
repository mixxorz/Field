# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the native launcher with source, then test a freshly extracted copy."""

import os, platform, plistlib, shutil, subprocess, sys, tempfile, zipfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
os.chdir(root)
win = sys.platform == "win32"
mac = sys.platform == "darwin"
machine = platform.machine().lower()
target = "win_amd64" if win else "macosx_14_0_" + machine if mac else "linux"
dest = root / "dist"
dest.mkdir(exist_ok=True)
commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


with tempfile.TemporaryDirectory() as temp:
    work = Path(temp)
    package = work / "Field"
    base = package / ("Field.app/Contents/Resources" if mac else ".")
    base.mkdir(parents=True)
    source = base / "source"
    run("git", "archive", "--format=zip", "-o", work / "source.zip", commit)
    with zipfile.ZipFile(work / "source.zip") as archive:
        archive.extractall(source)
    for name in ("LICENSE", "NOTICE.md", "NIGHTLY.md"):
        shutil.copy2(source / name, package / name)
    (package / "REVISION.txt").write_text(
        "https://github.com/mixxorz/Field/tree/" + commit + "\n", encoding="utf8"
    )
    (base / "target.txt").write_text(machine)
    runtime = {
        "numpy",
        "scipy",
        "pyside6_essentials",
        "shiboken6",
        "sounddevice",
        "cffi",
        "pycparser",
    }
    lines = (
        (
            source
            / ("packaging_src" if target == "linux" else "locks")
            / (target + ".txt")
        )
        .read_text()
        .splitlines()
    )
    selected = [line for line in lines if line.split("==")[0] in runtime]
    assert len(selected) == len(runtime)
    (base / "runtime.txt").write_text("\n".join(selected) + "\n")
    exe = package / (
        "Field.exe" if win else "Field.app/Contents/MacOS/Field" if mac else "Field"
    )
    exe.parent.mkdir(parents=True, exist_ok=True)
    c = source / "packaging_src/launcher.c"
    if win:
        run(
            "clang-cl",
            "/O2",
            "/MD",
            "/D_CRT_SECURE_NO_WARNINGS",
            f"/Fe:{exe}",
            c,
            cwd=work,
        )
    else:
        run("cc", "-O2", c, "-o", exe, cwd=work)
    if mac:
        with (base.parent / "Info.plist").open("wb") as out:
            plistlib.dump(
                dict(
                    CFBundleIdentifier="audio.field.analyzer",
                    CFBundleName="Field",
                    CFBundleExecutable="Field",
                    CFBundlePackageType="APPL",
                    CFBundleShortVersionString="0.7.0",
                    CFBundleVersion="7",
                    NSMicrophoneUsageDescription="Field measures levels and spectra from the selected input.",
                ),
                out,
            )
    result = dest / ("Field-0.7-" + target + "-" + commit[:12] + ".zip")
    unpack = work / "clean checkout"
    unpack.mkdir()
    if mac:
        run("ditto", "-c", "-k", "--keepParent", package, result)
        run("ditto", "-x", "-k", result, unpack)
    else:
        shutil.make_archive(str(result.with_suffix("")), "zip", work, "Field")
        shutil.unpack_archive(result, unpack)
    # Verify the exact bytes in the extracted deliverable before smoke or upload.
    payload = unpack / base.relative_to(work)
    tracked = (
        subprocess.check_output(["git", "ls-files", "-z"]).decode().split("\0")[:-1]
    )
    for path in tracked:
        if (payload / "source" / path).read_bytes() != (source / path).read_bytes():
            raise RuntimeError(f"Source mismatch: {path}")
    for name in ("LICENSE", "NOTICE.md", "NIGHTLY.md"):
        if (unpack / "Field" / name).read_bytes() != (source / name).read_bytes():
            raise RuntimeError(f"Missing or changed notice: {name}")
    print(f"Verified {len(tracked)} source files and notices at {commit}")
    installed = unpack / exe.relative_to(work)
    if not win:
        installed.chmod(0o755)
    env = dict(
        os.environ,
        FIELD_SMOKE_DIR=str(work),
        QT_QPA_PLATFORM="windows" if win else "offscreen",
    )
    run(
        installed,
        "--smoke",
        "--spectrogram",
        "--require-driver",
        cwd=work,
        env=env,
        timeout=420,
    )
    for filename in ["Field-live.png", "Field-spectrogram.png"]:
        assert (work / filename).stat().st_size > 10000
        shutil.copy2(work / filename, dest / filename)
    print("Verified", result, commit)
