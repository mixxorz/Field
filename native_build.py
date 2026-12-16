"""Stage verified native wheels or build, exercise and archive on the target OS."""

from pathlib import Path
import os, sys, platform, subprocess, shutil, tempfile, zipfile, hashlib, plistlib

root = Path(__file__).resolve().parent
os.chdir(root)
targets = [p.stem for p in sorted((root / "locks").glob("*.txt"))]


def run(*args, cwd=root, env=None):
    subprocess.run([str(a) for a in args], check=True, cwd=cwd, env=env)


def inspect(target, directory):
    windows = target == "win_amd64"
    needed = (
        ["/qwindows.dll", "/libportaudio64bit.dll", "/runw.exe"]
        if windows
        else ["/libqcocoa.dylib", "/libportaudio.dylib", "/runw"]
    )
    for wheel in directory.glob("*.whl"):
        with zipfile.ZipFile(wheel) as z:
            if z.testzip():
                raise ValueError("Wheel CRC failure")
            for path in z.namelist():
                for suffix in needed.copy():
                    if path.endswith(suffix):
                        magic = z.read(path)[:4]
                        if windows and not magic.startswith(b"MZ"):
                            raise ValueError(path)
                        if not windows and magic.hex() not in (
                            "cafebabe",
                            "cafebabf",
                            "cffaedfe",
                        ):
                            raise ValueError(path)
                        needed.remove(suffix)
                        print(target, path, magic.hex())
    if needed:
        raise RuntimeError(needed)


if __name__ == "__main__":
    if sys.version_info[:2] != (3, 12):
        raise SystemExit("Use CPython 3.12")
    if "--stage" in sys.argv:
        # No native execution here. Select platform-specific wheels from any OS.
        for target in targets:
            d = Path(os.environ.get("FIELD_WHEELS", root / "wheelhouse")) / target
            run(
                sys.executable,
                "-m",
                "pip",
                "download",
                "--only-binary=:all:",
                "--no-deps",
                "--require-hashes",
                "--platform",
                target,
                "--python-version",
                "3.12",
                "-d",
                d,
                "-r",
                root / "locks" / (target + ".txt"),
            )
            inspect(target, d)
        raise SystemExit(0)
    machine = platform.machine().lower()
    target = {
        "win32": "win_amd64",
        "darwin": "macosx_14_0_" + machine,
        "linux": "linux",
    }.get(sys.platform)
    if target != "linux":
        if target not in targets or (
            sys.platform == "win32" and machine not in ("amd64", "x86_64")
        ):
            raise SystemExit("Unsupported platform")
        if sys.prefix == sys.base_prefix:
            raise SystemExit("Create and activate a Python 3.12 venv first")
        run(
            sys.executable,
            "-m",
            "pip",
            "install",
            "--only-binary=:all:",
            "--require-hashes",
            "-r",
            root / "locks" / (target + ".txt"),
        )
    run(sys.executable, "-m", "pip", "check")
    run(sys.executable, "-m", "unittest", "-v")
    run(sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm", "Field.spec")
    bundle = root / "dist" / ("Field.app" if sys.platform == "darwin" else "Field")
    exe = (
        bundle
        / {"darwin": "Contents/MacOS/Field", "win32": "Field.exe", "linux": "Field"}[
            sys.platform
        ]
    )
    if sys.platform == "darwin":
        with open(bundle / "Contents/Info.plist", "rb") as f:
            assert plistlib.load(f).get("NSMicrophoneUsageDescription")
    env = os.environ.copy()
    if sys.platform == "linux":
        env.pop("LD_LIBRARY_PATH", None)
        internal = bundle / "_internal"
        link = internal / "libportaudio.so"
        if not link.exists():
            link.symlink_to(next(internal.glob("libportaudio.so.*")).name)
    with tempfile.TemporaryDirectory() as temp:
        run(exe, "--smoke", "--require-driver", cwd=temp, env=env)
        if (Path(temp) / "Field-live.png").stat().st_size < 10000:
            raise RuntimeError("Smoke image missing")
        shutil.copyfile(
            Path(temp) / "Field-live.png", root / "dist" / (target + ".png")
        )
    archive = root / "dist" / ("Field-0.7-" + target)
    if sys.platform == "darwin":
        run("ditto", "-c", "-k", "--keepParent", bundle, str(archive) + ".zip")
    else:
        shutil.make_archive(
            str(archive),
            "zip" if sys.platform == "win32" else "gztar",
            bundle.parent,
            bundle.name,
        )
